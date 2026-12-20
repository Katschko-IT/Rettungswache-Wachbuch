"""Auflösung der Anbindungen: ``.env`` vor Oberfläche.

Alle Versandwege fragen nur hier, ob und womit sie senden. Reihenfolge:

1. Öffentliche Demo (``DEMO_SANDBOX``): kein Versand.
2. Wert in der ``.env`` gesetzt: er gilt, die Oberfläche ist für diesen Dienst
   gesperrt.
3. Sonst der Wert aus ``IntegrationConfig`` (Einstellungen → Anbindungen).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from django.conf import settings
from django.db import OperationalError, ProgrammingError

logger = logging.getLogger(__name__)

MAX_HEALTH_RECIPIENTS = 5


@dataclass(frozen=True)
class EmailConfig:
    host: str
    port: int
    username: str
    password: str
    use_tls: bool
    use_ssl: bool
    from_email: str
    source: str  # "env" oder "db"


def _stored():
    from .integration_models import IntegrationConfig

    try:
        return IntegrationConfig.objects.filter(pk=1).first()
    except OperationalError, ProgrammingError:  # vor der Migration
        return None


def email_from_env() -> bool:
    return bool(getattr(settings, "EMAIL_HOST", ""))


def email_config() -> EmailConfig | None:
    if getattr(settings, "DEMO_SANDBOX", False):
        return None
    if email_from_env():
        return EmailConfig(
            host=settings.EMAIL_HOST,
            port=int(getattr(settings, "EMAIL_PORT", 587) or 587),
            username=getattr(settings, "EMAIL_HOST_USER", ""),
            password=getattr(settings, "EMAIL_HOST_PASSWORD", ""),
            use_tls=bool(getattr(settings, "EMAIL_USE_TLS", False)),
            use_ssl=bool(getattr(settings, "EMAIL_USE_SSL", False)),
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", ""),
            source="env",
        )
    stored = _stored()
    if stored is None or not stored.email_host:
        return None
    try:
        password = stored.get_email_password()
    except ValueError:
        # Schlüssel passt nicht (z. B. Dienst ohne CRYPTO_MASTER_KEY): nicht senden.
        logger.error("Anbindungen: gespeichertes SMTP-Passwort ist nicht lesbar")
        return None
    use_ssl = stored.email_security == stored.Security.SSL
    return EmailConfig(
        host=stored.email_host,
        port=stored.email_port,
        username=stored.email_user,
        password=password,
        use_tls=not use_ssl,
        use_ssl=use_ssl,
        from_email=stored.email_from or stored.email_user,
        source="db",
    )


def email_enabled() -> bool:
    return email_config() is not None


def parse_recipients(raw: str) -> list[str]:
    seen: list[str] = []
    for part in (raw or "").split(","):
        address = part.strip()
        if "@" in address and address not in seen:
            seen.append(address)
    return seen[:MAX_HEALTH_RECIPIENTS]


def health_from_env() -> bool:
    return bool(getattr(settings, "HEALTH_ALERT_EMAIL", None))


def health_alert_recipients() -> list[str]:
    if health_from_env():
        return list(settings.HEALTH_ALERT_EMAIL)
    stored = _stored()
    return parse_recipients(stored.health_alert_email) if stored else []


def signal_number_from_env() -> bool:
    return bool(getattr(settings, "SIGNAL_NUMBER", ""))


def signal_number() -> str:
    if signal_number_from_env():
        return settings.SIGNAL_NUMBER
    stored = _stored()
    return stored.signal_number if stored else ""
