"""SMTP-Versand mit den Verbindungsdaten aus ``core/integrations.py``.

Die Daten werden beim Erzeugen der Verbindung gelesen; eine Änderung unter
Einstellungen → Anbindungen wirkt ohne Neustart. Ohne Einrichtung wird nichts
gesendet und keine Verbindung geöffnet.
"""

from __future__ import annotations

import ipaddress
import socket

from django.conf import settings
from django.core.mail.backends.smtp import EmailBackend

from .integrations import email_config


def _assert_global_smtp_host(host: str, port: int) -> None:
    """Weist DB-konfigurierte SMTP-Hosts ab, die nicht auf globale Adressen zeigen."""
    resolved = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addresses = list(dict.fromkeys(item[4][0] for item in resolved))
    if not addresses or any(not ipaddress.ip_address(str(value).split("%", 1)[0]).is_global for value in addresses):
        raise ValueError("SMTP-Host löst auf keine globale Adresse auf.")


class IntegrationEmailBackend(EmailBackend):
    def __init__(self, **kwargs):
        self.integration = email_config()
        config = self.integration
        if config is not None:
            kwargs.update(
                host=config.host,
                port=config.port,
                username=config.username,
                password=config.password,
                use_tls=config.use_tls,
                use_ssl=config.use_ssl,
            )
        kwargs.setdefault("timeout", getattr(settings, "EMAIL_TIMEOUT", 20))
        super().__init__(**kwargs)

    def open(self):
        if self.integration is None:
            return False
        if self.integration.source == "db":
            _assert_global_smtp_host(self.host, self.port)
        return super().open()

    def send_messages(self, email_messages):
        config = self.integration
        if config is None or not email_messages:
            return 0
        if config.source == "db" and config.from_email:
            for message in email_messages:
                if message.from_email == settings.DEFAULT_FROM_EMAIL:
                    message.from_email = config.from_email
        return super().send_messages(email_messages)
