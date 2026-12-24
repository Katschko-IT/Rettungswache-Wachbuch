"""Passwort vergessen: Einmalpasswort per E-Mail oder persönlich vom Master-Admin.

Ablauf:

1. Die Seite „Passwort vergessen?“ legt nur einen Auftrag an (``AccountMail``).
   Ob es ein Konto gibt, prüft erst der ``notify-worker``: Antwort und
   Antwortzeit verraten nichts.
2. Der Dienst erzeugt das Einmalpasswort, speichert nur den Prüfwert und
   verschickt die E-Mail. Das bisherige Passwort gilt weiter, damit niemand
   andere durch Anfragen aussperren kann.
3. Anmeldung mit Benutzername und Einmalpasswort. Ein eingerichteter zweiter
   Faktor wird abgefragt. Erst nach vollständiger Anmeldung (``redeem``) verfällt
   das alte Passwort, und alle anderen Sitzungen, App-Tokens, offenen Kopplungen
   und Push-Anmeldungen enden.
4. Bis die Person ein eigenes Passwort gesetzt hat, erreicht sie nur diesen
   Schritt (``PasswordChangeDueMiddleware``).

Die App-Anmeldung (``/api/v1/token/``) nimmt keine Einmalpasswörter an: Nur
``PasswordLoginView`` schaltet sie je Anfrage frei. Chat-Schlüssel haben eine
eigene Passphrase; dieses Modul liest und ändert sie nicht.
"""

from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta
from typing import Any

from django.conf import settings
from django.contrib.auth.backends import BaseBackend
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.core.mail import EmailMessage, get_connection
from django.db import transaction
from django.db.models import Q
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from .integrations import email_enabled
from .mfa import mfa_enabled, mfa_required, user_has_confirmed_mfa
from .models import AuditEvent, Membership
from .password_reset_models import AccountMail, OneTimePassword
from .push import discard_push_for_user
from .qr_login import revoke_open_requests_for_user
from .rate_limit import consume
from .services import audit, revoke_api_tokens_for_user

logger = logging.getLogger(__name__)

# 31 Zeichen ohne i, l, o, 0, 1: 18 Stellen ergeben rund 89 Bit. Nur
# Kleinbuchstaben und Ziffern, damit am Handy keine Umschalttaste nötig ist.
CODE_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
CODE_GROUPS = 3
CODE_GROUP_LENGTH = 6
CODE_TTL = timedelta(minutes=30)

ACCOUNT_MAIL_LIMIT = 3
ACCOUNT_MAIL_WINDOW_SECONDS = 60 * 60
NOTICE_LIMIT = 5
NOTICE_WINDOW_SECONDS = 24 * 60 * 60

# Warteschlange: Ein Auftrag zum Zurücksetzen, der länger liegt, verfällt.
MAX_PENDING_REQUESTS = 200
RESET_MAIL_MAX_AGE = timedelta(minutes=20)
NOTICE_MAIL_MAX_AGE = timedelta(hours=24)
MAIL_MAX_ATTEMPTS = 4
MAIL_RETRY_AFTER = timedelta(minutes=2)
MAIL_BATCH = 5

SESSION_CHANGE_DUE = "password_change_due"
SESSION_PENDING_CODE = "mfa_one_time_password"
SESSION_PENDING_AUTH = "mfa_pending_auth_hash"
# Ohne Eingabe des Einmalpassworts lässt sich das eigene Passwort nur so lange
# nach der Anmeldung setzen; danach ist eine neue Anmeldung nötig.
CHANGE_MAX_AGE_SECONDS = 30 * 60

# Merker am Konto-Objekt zwischen ``pre_save`` und ``post_save``, nie gespeichert.
_END_ACCESS = "_end_access_after_save"
_ENDS_ACCESS_ITSELF = "_ends_access_itself"

RESET_KINDS = (AccountMail.Kind.RESET_REQUEST, AccountMail.Kind.RESET_BY_ADMIN)


# ---- Einmalpasswort ---------------------------------------------------------


def generate_code() -> str:
    return "-".join(
        "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_GROUP_LENGTH)) for _ in range(CODE_GROUPS)
    )


def hash_code(raw: str) -> str:
    """Prüfwert; Leerzeichen, Bindestriche und Großschreibung zählen nicht."""
    normalized = "".join((raw or "").split()).replace("-", "").lower()
    # Bei rund 89 Bit Zufall bringt ein langsames Verfahren wie Argon2 nichts;
    # es würde nur die Antwortzeit für Konten mit offenem Einmalpasswort ändern.
    return salted_hmac("core.password_reset.code", normalized, algorithm="sha256").hexdigest()


def issue_code(user: User) -> str:
    """Neues Einmalpasswort; ersetzt ein früheres. Gibt den Klartext genau einmal zurück."""
    raw = generate_code()
    now = timezone.now()
    OneTimePassword.objects.update_or_create(
        user=user,
        defaults={"code_hash": hash_code(raw), "created_at": now, "expires_at": now + CODE_TTL, "used_at": None},
    )
    return raw


def discard_code(user: User) -> None:
    """Ein offenes Einmalpasswort verfällt (neue Adresse, neues eigenes Passwort)."""
    OneTimePassword.objects.filter(user=user, change_due=False).delete()
    OneTimePassword.objects.filter(user=user).update(expires_at=timezone.now())


@receiver(pre_save, sender=User)
def discard_code_on_outside_change(
    sender: Any, instance: User, raw: bool = False, update_fields: Any = None, **kwargs: Any
) -> None:
    """Neues Passwort oder neue Adresse auf jedem Weg, auch Django-Admin und ``changepassword``.

    Sonst bliebe nach einem Eingriff wegen eines fremd gelesenen Postfachs das
    dorthin verschickte Einmalpasswort gültig.
    """
    if raw or not instance.pk or (update_fields is not None and not {"password", "email"} & set(update_fields)):
        return
    before = User.objects.filter(pk=instance.pk).values_list("password", "email").first()
    if before is None or before == (instance.password, instance.email):
        return
    discard_code(instance)
    # Bei der Anmeldung kann Django denselben Klartext neu verschlüsseln; das ist kein neues Passwort.
    replaced = getattr(instance, "_password", None) is not None or not instance.has_usable_password()
    saved = update_fields is None or "password" in update_fields
    if saved and replaced and before[0] != instance.password:
        setattr(instance, _END_ACCESS, not getattr(instance, _ENDS_ACCESS_ITSELF, False))


@receiver(post_save, sender=User)
def end_access_on_outside_change(sender: Any, instance: User, **kwargs: Any) -> None:
    """Django-Admin und ``changepassword``: App-Zugänge und Push enden wie beim eigenen Wechsel."""
    if instance.__dict__.pop(_END_ACCESS, False):
        end_other_access(instance)


def ends_access_itself(user: User) -> None:
    """Der Aufrufer ruft ``end_other_access`` selbst auf (etwa mit ``keep_token``)."""
    setattr(user, _ENDS_ACCESS_ITSELF, True)


def has_admin_rights(user: User) -> bool:
    """Verwaltungsrechte: Ohne zweiten Faktor gibt es für solche Konten kein Einmalpasswort."""
    return bool(
        user.is_superuser
        or user.is_staff
        or Membership.objects.filter(user=user, is_active=True, role=Membership.Role.ADMIN).exists()
    )


def account_problem(user: User) -> str:
    """Grund, warum dieses Konto kein Einmalpasswort bekommt; leer = möglich."""
    if not user.is_active:
        return "inactive"
    if hasattr(user, "terminal_station_code"):
        return "service"
    memberships = Membership.objects.filter(user=user)
    if memberships.filter(station__demo_sandbox__isnull=False).exists():
        return "demo"
    if getattr(settings, "DEMO_MODE", False) and user.get_username().startswith("demo-"):
        return "demo"
    if not user.has_usable_password() and not OneTimePassword.objects.filter(user=user).exists():
        # Nie aktiviert oder bewusst ohne Passwort.
        return "no_password"
    if has_admin_rights(user) and not (mfa_enabled() and user_has_confirmed_mfa(user)):
        # Sonst würde der Zugriff auf ein Postfach für die ganze Wache reichen.
        return "second_factor"
    return ""


def address_shared(user: User) -> bool:
    """Die Adresse steht bei mehreren aktiven Konten: Sie belegt nicht, wer die E-Mail liest."""
    return User.objects.filter(is_active=True, email__iexact=user.email).exclude(pk=user.pk).exists()


def mail_problem(user: User) -> str:
    """Grund, warum die E-Mail nicht möglich ist; leer = möglich."""
    if not email_enabled():
        return "mail_off"
    if not user.email:
        return "no_address"
    if address_shared(user):
        return "shared_address"
    return ""


# ---- Anmeldung ----------------------------------------------------------------


class OneTimePasswordBackend(BaseBackend):
    """Nimmt Einmalpasswörter nur an, wenn die Ansicht sie ausdrücklich erlaubt.

    Steht hinter ``AxesStandaloneBackend`` und ``ModelBackend``: Die Sperre nach
    Fehlversuchen gilt also auch hier, und jeder falsche Versuch zählt.
    """

    def authenticate(
        self, request: HttpRequest | None, username: str | None = None, password: str | None = None, **kwargs: Any
    ) -> User | None:
        if not getattr(request, "accept_one_time_password", False) or not username or not password:
            return None
        code_hash = hash_code(password)
        row = _valid_codes().select_related("user").filter(user__username=username).first()
        if row is None or not constant_time_compare(row.code_hash, code_hash) or account_problem(row.user):
            return None
        row.user._one_time_password_hash = code_hash
        return row.user


def _valid_codes():
    return OneTimePassword.objects.filter(used_at__isnull=True, expires_at__gt=timezone.now())


def used_code_hash(user: User) -> str:
    """Prüfwert, falls sich ``user`` gerade mit dem Einmalpasswort ausgewiesen hat."""
    return getattr(user, "_one_time_password_hash", "")


def remember_first_factor(request: HttpRequest, user: User) -> None:
    """Vor dem zweiten Faktor merken, womit sich die Person ausgewiesen hat."""
    request.session[SESSION_PENDING_AUTH] = user.get_session_auth_hash()
    code_hash = used_code_hash(user)
    if code_hash:
        request.session[SESSION_PENDING_CODE] = code_hash
    else:
        request.session.pop(SESSION_PENDING_CODE, None)


def finish_first_factor(request: HttpRequest, user: User) -> bool:
    """Nach dem zweiten Faktor, vor ``login()``: Einmalpasswort einlösen.

    False, wenn die erste Stufe inzwischen nicht mehr gilt (Einmalpasswort
    abgelaufen, ersetzt oder benutzt; Passwort geändert).
    """
    code_hash = request.session.pop(SESSION_PENDING_CODE, "")
    auth_hash = request.session.pop(SESSION_PENDING_AUTH, "")
    if auth_hash and not constant_time_compare(auth_hash, user.get_session_auth_hash()):
        return False
    return redeem(user, code_hash) if code_hash else True


def redeem(user: User, code_hash: str) -> bool:
    """Löst das Einmalpasswort genau einmal ein und beendet alle bisherigen Zugänge."""
    now = timezone.now()
    with transaction.atomic():
        if account_problem(user):
            return False
        if not (_valid_codes().filter(user=user, code_hash=code_hash).update(used_at=now, change_due=True)):
            return False
        # Der neue Prüfwert beendet jede Sitzung, die mit dem alten Passwort entstand.
        ends_access_itself(user)
        user.set_unusable_password()
        user.save(update_fields=["password"])
        end_other_access(user)
        audit(user, _station_of(user), "password_reset.completed", user, {"fields": ["password"]})
        queue_notice(user, AccountMail.Kind.PASSWORD_CHANGED, user.email)
    return True


def end_other_access(user: User, *, keep_token: Any = None) -> int:
    """App-Tokens (außer ``keep_token``), freigegebene QR-Anmeldungen, offene Kopplungen und Push beenden.

    Push endet auf allen Geräten: Ein verlorenes Handy zeigte sonst weiter
    Meldungen. Welches Gerät gerade ändert, weiß der Server nicht; App und
    Browser melden sich danach selbst wieder an (``push.browser_check``).
    """
    revoked = revoke_api_tokens_for_user(user, keep=keep_token)
    revoke_open_requests_for_user(user)
    for membership in Membership.objects.filter(user=user):
        membership.terminal_pairings.filter(used_at__isnull=True).update(used_at=timezone.now())
    discard_push_for_user(user, reason="password changed")
    return revoked


def _station_of(user: User):
    membership = Membership.objects.select_related("station").filter(user=user, is_active=True).first()
    return membership.station if membership else None


# ---- Eigenes Passwort setzen --------------------------------------------------


def change_due(user: User) -> bool:
    return not user.has_usable_password() and OneTimePassword.objects.filter(user=user, change_due=True).exists()


def mark_session(request: HttpRequest, user: User) -> None:
    """Bei jeder Anmeldung (Passwort, Passkey, QR): Steht das eigene Passwort noch aus?"""
    if change_due(user):
        request.session[SESSION_CHANGE_DUE] = user.pk
    else:
        request.session.pop(SESSION_CHANGE_DUE, None)


def session_change_due(request: HttpRequest) -> bool:
    user = request.user
    return bool(user.is_authenticated and request.session.get(SESSION_CHANGE_DUE) == user.pk)


def is_issued_code(user: User, password: str) -> bool:
    """Das neue eigene Passwort darf nicht das verschickte Einmalpasswort sein."""
    return OneTimePassword.objects.filter(user=user, code_hash=hash_code(password)).exists()


def own_password_set(user: User, request: HttpRequest | None = None) -> None:
    """Nach jedem gesetzten eigenen Passwort: Einmalpasswort und Pflicht entfallen."""
    OneTimePassword.objects.filter(user=user).delete()
    if request is not None:
        request.session.pop(SESSION_CHANGE_DUE, None)


def change_url() -> str:
    return f"{reverse('account_home')}#passwort"


class PasswordChangeDueMiddleware:
    """Nach dem Einmalpasswort geht es erst mit einem eigenen Passwort weiter."""

    ALLOWED_NAMES = frozenset(
        {
            "account_home",
            "avatar_image",
            "logout",
            "set_language",
            "privacy",
            "legal_notice",
            "healthz",
            "offline",
            "web_manifest",
            "service_worker",
        }
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated or not session_change_due(request):
            return None
        match = request.resolver_match
        if match is not None and match.url_name in self.ALLOWED_NAMES:
            return None
        # Fehlt der vorgeschriebene zweite Faktor, kommt er zuerst.
        setting_up_mfa = request.path_info.startswith("/konto/mfa/") and mfa_enabled() and mfa_required()
        if setting_up_mfa and not user_has_confirmed_mfa(user):
            return None
        if request.method in ("GET", "HEAD"):
            return redirect(change_url())
        raise PermissionDenied


# ---- Aufträge -------------------------------------------------------------------


def queue_reset_request(identifier: str) -> bool:
    """Auftrag aus der öffentlichen Seite; False, wenn die Warteschlange voll ist."""
    kind = AccountMail.Kind.RESET_REQUEST
    if AccountMail.objects.filter(kind=kind).count() >= MAX_PENDING_REQUESTS:
        logger.warning("Passwort vergessen: Warteschlange ist voll, Anfrage verworfen")
        return False
    AccountMail.objects.create(kind=kind, address=identifier[:254])
    return True


def queue_admin_reset(user: User) -> None:
    AccountMail.objects.filter(kind=AccountMail.Kind.RESET_BY_ADMIN, user=user).delete()
    AccountMail.objects.create(kind=AccountMail.Kind.RESET_BY_ADMIN, user=user)


def queue_notice(user: User, kind: str, address: str) -> None:
    """Hinweis einreihen; begrenzt, damit niemand über sein Konto fremde Postfächer füllt.

    Gezählt wird je Konto und Art: Sonst könnte ein anderes Konto mit derselben
    Adresse die Grenze ausschöpfen und so den Hinweis auf eine Übernahme verhindern.
    """
    key = f"{kind}:{user.pk}:{address.casefold()}"
    if (
        address
        and email_enabled()
        and consume("account_mail_notice", key, limit=NOTICE_LIMIT, window_seconds=NOTICE_WINDOW_SECONDS)
    ):
        AccountMail.objects.create(kind=kind, user=user, address=address)


def email_changed(user: User, previous: str) -> None:
    """Hinweis an die bisherige Adresse; offene Einmalpasswörter von dort verfallen."""
    discard_code(user)
    queue_notice(user, AccountMail.Kind.EMAIL_CHANGED, previous)


# ---- Versand (notify-worker) ----------------------------------------------------


def matching_accounts(identifier: str) -> tuple[list[User], list[User]]:
    """Aktive Konten zu Benutzername oder E-Mail: ``(alle, nur über die E-Mail)``."""
    value = identifier.strip()
    if not value:
        return [], []
    users = list(
        User.objects.filter(is_active=True)
        .filter(Q(username__iexact=value) | Q(email__iexact=value))
        .order_by("pk")[:50]
    )
    by_mail = [user for user in users if user.email and user.email.casefold() == value.casefold()]
    exact = [user for user in users if user.get_username() == value]
    if exact and not by_mail:
        return exact, by_mail
    return users, by_mail


def deliver_account_mail(now: datetime | None = None) -> bool:
    """Fällige Aufträge abarbeiten; False, wenn der Versand klemmt.

    Nach dem ersten Fehler ist Schluss: Ein Server, der nicht antwortet, kostet
    je E-Mail bis zu ``EMAIL_TIMEOUT`` und hielte sonst den ganzen Dienst auf.
    """
    now = now or timezone.now()
    _drop_expired(now)
    due = list(AccountMail.objects.filter(next_attempt_at__lte=now)[:MAIL_BATCH])
    if not due or not email_enabled():
        return True
    return all(_deliver(job, now) for job in due)


def _drop_expired(now: datetime) -> int:
    dropped, _details = AccountMail.objects.filter(
        Q(kind__in=RESET_KINDS, created_at__lt=now - RESET_MAIL_MAX_AGE) | Q(created_at__lt=now - NOTICE_MAIL_MAX_AGE)
    ).delete()
    if dropped:
        logger.warning("Konto-E-Mails: %s Aufträge nicht rechtzeitig verschickt und verworfen", dropped)
    return dropped


def _deliver(job: AccountMail, now: datetime) -> bool:
    claimed = AccountMail.objects.filter(pk=job.pk, attempts=job.attempts).update(
        attempts=job.attempts + 1, next_attempt_at=now + MAIL_RETRY_AFTER
    )
    if not claimed:
        return True
    try:
        _handle(job, first=job.attempts == 0)
    except Exception as exc:
        # Nur die Fehlerklasse: Der Text enthält oft die Empfängeradresse.
        logger.error("Konto-E-Mail (%s) fehlgeschlagen: %s", job.kind, exc.__class__.__name__)
        if job.attempts + 1 >= MAIL_MAX_ATTEMPTS:
            AccountMail.objects.filter(pk=job.pk).delete()
        return False
    AccountMail.objects.filter(pk=job.pk).delete()
    return True


def _handle(job: AccountMail, *, first: bool) -> int:
    if job.kind == AccountMail.Kind.PASSWORD_CHANGED:
        return _send(job.address, "Passwort geändert", CHANGED_NOTICE)
    if job.kind == AccountMail.Kind.EMAIL_CHANGED:
        return _send(job.address, "E-Mail-Adresse geändert", EMAIL_CHANGED_TEXT)
    if job.kind == AccountMail.Kind.CHAT_KEY_REPLACED:
        return _send(job.address, "Chat-Schlüssel ersetzt", CHAT_KEY_TEXT)
    if job.kind == AccountMail.Kind.RESET_BY_ADMIN:
        # Das Audit mit der auslösenden Person steht schon; Grenze in der Ansicht.
        if job.user is None or account_problem(job.user) or mail_problem(job.user):
            return 0
        return _send_code(job.user)
    return _handle_request(job.address, first=first)


def _handle_request(identifier: str, *, first: bool) -> int:
    accounts, by_mail = matching_accounts(identifier)
    if len(accounts) == 1 and accounts[0].email and not address_shared(accounts[0]):
        user = accounts[0]
        problem = account_problem(user)
        if problem not in ("", "second_factor") or (first and not _account_mail_allowed(user.email)):
            return 0
        if problem:
            return _send(user.email, "Passwort zurücksetzen", ADMIN_WITHOUT_FACTOR_TEXT)
        if first:
            audit(None, _station_of(user), "password_reset.requested", user, {"via": "web"})
        return _send_code(user)
    # Mehrere Konten mit derselben Adresse: kein Einmalpasswort, nur ein Hinweis
    # an die hinterlegte Adresse. Ein gemeinsames Postfach belegt nicht, dass
    # die richtige Person liest.
    shared = by_mail or [user for user in accounts if user.email and len(accounts) == 1]
    shared = [user for user in shared if account_problem(user) in ("", "second_factor")]
    if not shared or (first and not _account_mail_allowed(shared[0].email)):
        return 0
    return _send(shared[0].email, "Passwort zurücksetzen", SHARED_ADDRESS_TEXT)


def _account_mail_allowed(address: str) -> bool:
    return consume(
        "password_reset_account",
        address.casefold(),
        limit=ACCOUNT_MAIL_LIMIT,
        window_seconds=ACCOUNT_MAIL_WINDOW_SECONDS,
    )


def _send_code(user: User) -> int:
    raw = issue_code(user)
    try:
        return _send(
            user.email, "Einmalpasswort", CODE_TEXT.format(code=raw, minutes=int(CODE_TTL.total_seconds() // 60))
        )
    except Exception:
        # Nicht zugestellt: Der Prüfwert soll nicht ungenutzt gültig bleiben.
        OneTimePassword.objects.filter(user=user, code_hash=hash_code(raw)).update(expires_at=timezone.now())
        raise


def _send(address: str, subject: str, text: str) -> int:
    message = EmailMessage(
        f"{settings.APP_NAME}: {subject}",
        text.replace("{app}", settings.APP_NAME),
        to=[address],
        headers={"Auto-Submitted": "auto-generated"},
        connection=get_connection(fail_silently=False),
    )
    if message.send(fail_silently=False) != 1:
        raise RuntimeError("not sent")
    return 1


# E-Mails sind bewusst nur deutsch, ohne Link und ohne Namen oder Benutzernamen.
CODE_TEXT = """Für dein Konto in {{app}} wurde ein Einmalpasswort angefordert:

{code}

Melde dich damit und mit deinem Benutzernamen im Browser an, nicht in der App. Danach legst du ein eigenes Passwort fest.

Das Einmalpasswort gilt {minutes} Minuten und nur einmal. Dein bisheriges Passwort gilt weiter, bis du dich damit angemeldet hast. Der zweite Faktor wird wie gewohnt abgefragt.

Du hast das nicht angefordert? Dann ignoriere diese E-Mail. Gib das Einmalpasswort niemandem weiter.
"""

SHARED_ADDRESS_TEXT = """In {app} wurde ein neues Passwort für ein Konto mit dieser E-Mail-Adresse angefordert.

Die Adresse ist bei mehreren Konten hinterlegt. Zur Sicherheit verschicken wir deshalb kein Einmalpasswort. Bitte wende dich an den Master-Admin deiner Wache. Damit es künftig per E-Mail geht, braucht jedes Konto eine eigene Adresse (Mein Konto → Profil).

Du hast das nicht angefordert? Dann ignoriere diese E-Mail.
"""

ADMIN_WITHOUT_FACTOR_TEXT = """In {app} wurde ein neues Passwort für dein Konto angefordert.

Dein Konto hat Verwaltungsrechte, aber keinen zweiten Faktor. Zur Sicherheit verschicken wir deshalb kein Einmalpasswort. Bitte wende dich an die Person, die den Server betreibt.

Du hast das nicht angefordert? Dann ignoriere diese E-Mail.
"""

CHANGED_NOTICE = """Dein Passwort in {app} wurde mit einem Einmalpasswort zurückgesetzt. Alle anderen Anmeldungen, App-Tokens und Push-Benachrichtigungen deines Kontos wurden beendet.

Warst du das nicht? Dann wende dich sofort an den Master-Admin deiner Wache.
"""

EMAIL_CHANGED_TEXT = """Bei deinem Konto in {app} wurde eine andere E-Mail-Adresse eingetragen oder die bisherige entfernt. An diese Adresse kommen ab jetzt keine Nachrichten mehr zu diesem Konto.

Warst du das nicht? Dann wende dich sofort an den Master-Admin deiner Wache.
"""

CHAT_KEY_TEXT = """Für dein Konto in {app} wurde ein neuer Chat-Schlüssel hinterlegt. Ältere verschlüsselte Nachrichten sind damit nicht mehr lesbar.

Warst du das nicht? Dann ändere sofort dein Passwort, sage deinen Kollegen Bescheid und wende dich an den Master-Admin deiner Wache.
"""


# ---- Master-Admin -----------------------------------------------------------------


def admin_reset_problem(actor: User, membership: Membership) -> str:
    """Grund, warum ein Master-Admin dieses Konto nicht zurücksetzen darf; leer = möglich."""
    user = membership.user
    if user.pk == actor.pk:
        return "self"
    if not membership.is_active:
        return "inactive"
    if (user.is_superuser or user.is_staff) and not actor.is_superuser:
        return "higher_role"
    return account_problem(user)


def personal_code(actor: User, membership: Membership) -> str:
    """Einmalpasswort zur persönlichen Übergabe; der Klartext steht nur in der Antwort."""
    with transaction.atomic():
        raw = issue_code(membership.user)
        audit(actor, membership.station, "password_reset.personal_code", membership, {"fields": ["one_time_password"]})
    return raw


def mail_code(actor: User, membership: Membership) -> AuditEvent:
    with transaction.atomic():
        queue_admin_reset(membership.user)
        return audit(actor, membership.station, "password_reset.mail_by_admin", membership, {"via": "email"})


# ---- Aufräumen ----------------------------------------------------------------------


def purge_password_resets(now: datetime | None = None) -> int:
    """Abgelaufene Einmalpasswörter und liegen gebliebene Aufträge (``housekeeping``)."""
    now = now or timezone.now()
    removed = _drop_expired(now)
    expired = OneTimePassword.objects.filter(expires_at__lt=now).select_related("user")
    # Steht das eigene Passwort noch aus, bleibt die Zeile: Ohne sie könnte die
    # Person kein weiteres Einmalpasswort anfordern.
    done = [row.pk for row in expired if row.user.has_usable_password()]
    return removed + OneTimePassword.objects.filter(pk__in=done, expires_at__lt=now).delete()[0]
