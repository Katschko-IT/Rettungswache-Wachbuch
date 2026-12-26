"""Eigenes Konto pflegen: Name, E-Mail, Profilbild und Passwort (Web und App).

Jede Funktion wirkt nur auf das übergebene, angemeldete Konto. Benutzername,
Rolle und Wache sind hier nicht änderbar.

Eine neue E-Mail-Adresse verlangt das aktuelle Passwort (``ProfileForm``): An
sie geht das Einmalpasswort bei „Passwort vergessen?“ (``core/password_reset.py``).
Sonst reichten eine offene Sitzung oder ein gestohlenes App-Token, um das Konto
zu übernehmen.
"""

from __future__ import annotations

from functools import wraps

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from . import password_reset
from .models import UserProfile, WebAuthnCredential
from .rate_limit import consume
from .services import audit

PASSWORD_ATTEMPTS = 10
PASSWORD_WINDOW_SECONDS = 15 * 60
# Bilder dekodieren kostet Rechenzeit. Gemeinsam mit der App: gleiche Grenze wie
# ``account_avatar`` in ``core/api/views.py``.
AVATAR_UPLOADS = 10
AVATAR_WINDOW_SECONDS = 60

AVATAR_FIELDS = ["avatar", "avatar_content_type", "avatar_updated_at", "updated_at"]


def is_shared_account(user) -> bool:
    """Dienstkonto des Wachenterminals oder Konto der gemeinsamen Vorführ-Demo.

    Solche Konten gehören keiner Person; niemand darf sie für alle ändern.
    """
    shared_demo = getattr(settings, "DEMO_MODE", False) and not getattr(settings, "DEMO_SANDBOX", False)
    return bool(shared_demo and user.get_username().startswith("demo-")) or hasattr(user, "terminal_station_code")


def personal_account_only(view):
    """Zweiter Faktor nur für eigene Konten: Bei einem gemeinsamen Konto sperrte er alle anderen aus."""

    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if request.user.is_authenticated and is_shared_account(request.user):
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return wrapped


def save_profile(user, form, station) -> list[str]:
    """Speichert die geprüfte ``ProfileForm``; Audit nur mit Feldnamen."""
    changed = [name for name in form.Meta.fields if name in form.changed_data]
    if changed:
        with transaction.atomic():
            # Nur die geänderten Spalten: Ein paralleler Passwortwechsel bleibt erhalten.
            user.save(update_fields=changed)
            audit(user, station, "profile.updated", user, {"fields": changed})
            if "email" in changed:
                password_reset.email_changed(user, form.initial.get("email") or "")
    return changed


@transaction.atomic
def save_avatar(user, data: bytes, content_type: str, station) -> UserProfile:
    profile = UserProfile.for_user(user)
    profile.avatar = data
    profile.avatar_content_type = content_type
    profile.avatar_updated_at = timezone.now()
    profile.save(update_fields=AVATAR_FIELDS)
    audit(user, station, "profile.avatar_updated", user, {"fields": ["avatar"]})
    return profile


@transaction.atomic
def clear_avatar(user, station) -> bool:
    """Entfernt das Profilbild; False, wenn keines da war."""
    profile = UserProfile.for_user(user)
    if not profile.has_avatar:
        return False
    profile.avatar = None
    profile.avatar_content_type = ""
    profile.avatar_updated_at = None
    profile.save(update_fields=AVATAR_FIELDS)
    audit(user, station, "profile.avatar_cleared", user, {"fields": ["avatar"]})
    return True


def avatar_upload_allowed(user) -> bool:
    """Zählt ein hochgeladenes Profilbild je Konto, gemeinsam für Web und App."""
    return consume("account_avatar", f"user:{user.pk}", limit=AVATAR_UPLOADS, window_seconds=AVATAR_WINDOW_SECONDS)


def password_attempt_allowed(user) -> bool:
    """Zählt eine Eingabe des aktuellen Passworts je Konto, gemeinsam für Web und App."""
    return consume(
        "password_change",
        f"user:{user.pk}",
        limit=PASSWORD_ATTEMPTS,
        window_seconds=PASSWORD_WINDOW_SECONDS,
    )


@transaction.atomic
def change_password(form, station, *, keep_token=None) -> int:
    """Speichert ``PasswordChangeForm`` oder ``OwnPasswordForm`` und beendet andere Zugänge.

    Web-Sitzungen enden mit dem neuen Passwort-Hash. App-Tokens werden
    widerrufen, außer ``keep_token`` (das Gerät, das gerade ändert), und Push endet
    auf allen Geräten. Gibt die Zahl der widerrufenen Tokens zurück.
    """
    password_reset.ends_access_itself(form.user)
    user = form.save()
    password_reset.own_password_set(user)
    # Auch bereits ausgestellte, noch nicht eingelöste Zugänge (QR, Kopplung) verfallen.
    revoked = password_reset.end_other_access(user, keep_token=keep_token)
    audit(user, station, "account.password_changed", user, {"fields": ["password"]})
    if revoked:
        audit(user, station, "api.tokens_revoked_password", user, {"fields": ["is_active"], "count": revoked})
    return revoked


# „Später“ beim Hinweis auf den zweiten Faktor: nur „1“, keine Angabe zur Person.
HINT_COOKIE = "wb_mfa_hint"
HINT_COOKIE_DAYS = 180


def two_factor_hint(request, station) -> str:
    """Empfehlung für den zweiten Faktor: ``admin``, ``person`` oder leer (kein Hinweis).

    Leer in der Demo, bei gemeinsamen Konten, bei bestehender Pflicht (dann führt
    schon die Anmeldung zur Einrichtung) und für alle, die einen zweiten Faktor
    haben. Am Wachenterminal blenden ihn die Vorlagen aus (``terminal_device``).
    """
    from .mfa import mfa_enabled, mfa_required, user_has_confirmed_mfa

    user = request.user
    if (
        not mfa_enabled()
        or getattr(request, "demo_sandbox", None) is not None
        or is_shared_account(user)
        or mfa_required(station)
        or user_has_confirmed_mfa(user)
    ):
        return ""
    return "admin" if password_reset.has_admin_rights(user) else "person"


def login_two_factor_hint(request, station) -> str:
    """Dieselbe Empfehlung nach der Anmeldung, bis jemand „Später“ wählt."""
    return "" if HINT_COOKIE in request.COOKIES else two_factor_hint(request, station)


def two_factor_state(user, station) -> dict:
    """Stand des zweiten Faktors ohne Geheimnisse; ändern lässt er sich nur im Web."""
    from .mfa import mfa_enabled, mfa_required, user_has_totp
    from .webauthn_auth import webauthn_enabled

    authenticator = user_has_totp(user)
    passkeys = WebAuthnCredential.objects.filter(user=user).count() if webauthn_enabled() else 0
    return {
        "available": mfa_enabled(),
        "enabled": mfa_enabled() and (authenticator or passkeys > 0),
        "authenticator": authenticator,
        "passkey_count": passkeys,
        "required": mfa_enabled() and mfa_required(station),
    }


def is_text(value: object) -> bool:
    """Text, der sich speichern lässt; JSON erlaubt auch halbe Unicode-Zeichen wie ``\\ud800``."""
    if not isinstance(value, str):
        return False
    try:
        value.encode()
    except UnicodeEncodeError:
        return False
    return True
