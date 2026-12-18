"""SMTP-Versand mit den Verbindungsdaten aus ``core/integrations.py``.

Die Daten werden beim Erzeugen der Verbindung gelesen; eine Änderung unter
Einstellungen → Anbindungen wirkt ohne Neustart. Ohne Einrichtung wird nichts
gesendet und keine Verbindung geöffnet.
"""
from __future__ import annotations

from django.conf import settings
from django.core.mail.backends.smtp import EmailBackend

from .integrations import email_config


class IntegrationEmailBackend(EmailBackend):
    def __init__(self, **kwargs):
        self.integration = email_config()
        config = self.integration
        if config is not None:
            kwargs.update(
                host=config.host, port=config.port, username=config.username, password=config.password,
                use_tls=config.use_tls, use_ssl=config.use_ssl,
            )
        kwargs.setdefault("timeout", getattr(settings, "EMAIL_TIMEOUT", 20))
        super().__init__(**kwargs)

    def open(self):
        if self.integration is None:
            return False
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
