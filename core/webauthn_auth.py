"""WebAuthn / Passkey helpers (registration and authentication).

Die Bibliothek ``webauthn`` (mit OpenSSL und CBOR) wird erst in den Funktionen
geladen, die sie brauchen. Sie belegt sonst in jedem Web-Worker und jedem
Hintergrunddienst dauerhaft Arbeitsspeicher, obwohl nur die Passkey-Seiten sie
nutzen (geprüft durch ``core/test_lean_startup.py``).
"""

from __future__ import annotations

import json

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import WebAuthnCredential


class PasskeyAlreadyRegistered(ValueError):
    """Die Kennung des Passkeys ist schon einem Konto zugeordnet."""


class PasskeyUserNotVerified(ValueError):
    """Der Passkey hat weder PIN noch Biometrie geprüft."""


def bytes_to_base64url(value):
    from webauthn.helpers import bytes_to_base64url as encode

    return encode(value)


def base64url_to_bytes(value):
    from webauthn.helpers import base64url_to_bytes as decode

    return decode(value)


def webauthn_enabled():
    return bool(getattr(settings, "WEBAUTHN_ENABLED", True)) and bool(rp_id()) and bool(rp_origin())


def rp_id():
    return (getattr(settings, "WEBAUTHN_RP_ID", "") or "").strip()


def rp_origin():
    return (getattr(settings, "WEBAUTHN_ORIGIN", "") or "").strip()


def rp_name():
    return getattr(settings, "APP_NAME", "Wachbuch")


def user_has_passkey(user):
    return WebAuthnCredential.objects.filter(user=user).exists()


def _exclude_credentials(user):
    from webauthn.helpers.structs import PublicKeyCredentialDescriptor

    return [
        PublicKeyCredentialDescriptor(id=base64url_to_bytes(item.credential_id))
        for item in WebAuthnCredential.objects.filter(user=user)
    ]


def registration_options_for(user):
    from webauthn import generate_registration_options, options_to_json
    from webauthn.helpers.structs import (
        AuthenticatorSelectionCriteria,
        ResidentKeyRequirement,
        UserVerificationRequirement,
    )

    options = generate_registration_options(
        rp_id=rp_id(),
        rp_name=rp_name(),
        user_id=str(user.pk).encode("utf-8"),
        user_name=user.get_username(),
        user_display_name=user.get_full_name() or user.get_username(),
        exclude_credentials=_exclude_credentials(user),
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.PREFERRED,
            user_verification=UserVerificationRequirement.PREFERRED,
        ),
    )
    return options, options_to_json(options)


def verify_and_store_registration(user, credential_json, expected_challenge, device_name=""):
    from webauthn import verify_registration_response

    verification = verify_registration_response(
        credential=json.loads(credential_json),
        expected_challenge=base64url_to_bytes(expected_challenge),
        expected_rp_id=rp_id(),
        expected_origin=rp_origin(),
        require_user_verification=False,
    )
    credential_id = bytes_to_base64url(verification.credential_id)
    public_key = bytes_to_base64url(verification.credential_public_key)
    # Nie eine bestehende Zeile überschreiben: Die Kennung wählt der Client.
    # Sonst nähme ein fremdes Konto der Person ihren zweiten Faktor weg.
    try:
        with transaction.atomic():
            return WebAuthnCredential.objects.create(
                user=user,
                credential_id=credential_id,
                public_key=public_key,
                sign_count=verification.sign_count,
                device_name=(device_name or "")[:120],
            )
    except IntegrityError as exc:
        raise PasskeyAlreadyRegistered("Passkey ist bereits registriert.") from exc


def authentication_options(user=None):
    """Ohne ``user`` für die Anmeldung ohne Passwort: PIN oder Biometrie ist dann Pflicht."""
    from webauthn import generate_authentication_options, options_to_json
    from webauthn.helpers.structs import UserVerificationRequirement

    allow = []
    if user is not None:
        allow = _exclude_credentials(user)
    options = generate_authentication_options(
        rp_id=rp_id(),
        allow_credentials=allow or None,
        user_verification=(
            UserVerificationRequirement.REQUIRED if user is None else UserVerificationRequirement.PREFERRED
        ),
    )
    return options, options_to_json(options)


def verify_authentication(credential_json, expected_challenge, expected_user=None):
    """Prüft die Passkey-Antwort und gibt das Konto zurück.

    Ohne ``expected_user`` (Anmeldung ohne Passwort) ist der Passkey der einzige
    Nachweis und muss PIN oder Biometrie geprüft haben. Als zweiter Faktor
    genügt der Besitz.
    """
    from webauthn import verify_authentication_response

    payload = json.loads(credential_json)
    raw_id = payload.get("rawId") or payload.get("id")
    if not raw_id:
        raise ValueError("Passkey-Antwort ohne Credential-ID.")
    credential_id = raw_id if isinstance(raw_id, str) else bytes_to_base64url(raw_id)
    stored = WebAuthnCredential.objects.select_related("user").filter(credential_id=credential_id).first()
    if stored is None:
        raise ValueError("Unbekannter Passkey.")
    if expected_user is not None and stored.user_id != expected_user.pk:
        raise ValueError("Passkey gehört zu einem anderen Konto.")
    verification = verify_authentication_response(
        credential=payload,
        expected_challenge=base64url_to_bytes(expected_challenge),
        expected_rp_id=rp_id(),
        expected_origin=rp_origin(),
        credential_public_key=base64url_to_bytes(stored.public_key),
        credential_current_sign_count=stored.sign_count,
        require_user_verification=False,
    )
    if expected_user is None and not verification.user_verified:
        raise PasskeyUserNotVerified("Passkey ohne PIN oder Biometrie.")
    stored.sign_count = verification.new_sign_count
    stored.last_used_at = timezone.now()
    stored.save(update_fields=["sign_count", "last_used_at"])
    return stored.user
