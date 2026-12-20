"""Anbindungen dieser Installation, die Admins in der Oberfläche pflegen.

Eine Installation ist genau eine Wache; die Werte gelten für alle Dienste
(Web, Benachrichtigungsdienst). Steht derselbe Wert in der ``.env``, gilt die
``.env`` (``core/integrations.py``). Das SMTP-Passwort liegt nur verschlüsselt
in der Datenbank (``core/crypto_at_rest.py``) und wird nie wieder angezeigt.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from .crypto_at_rest import decrypt_secret, encrypt_secret

EMAIL_PORTS = (587, 465, 25, 2525)


class IntegrationConfig(models.Model):
    class Security(models.TextChoices):
        STARTTLS = "starttls", _("STARTTLS (üblich bei Port 587)")
        SSL = "ssl", _("TLS von Beginn an (üblich bei Port 465)")

    singleton = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)

    email_host = models.CharField(_("SMTP-Server"), max_length=253, blank=True, default="")
    email_port = models.PositiveIntegerField(_("SMTP-Port"), default=587)
    email_security = models.CharField(
        _("Verschlüsselung"),
        max_length=10,
        choices=Security.choices,
        default=Security.STARTTLS,
    )
    email_user = models.CharField(_("Benutzername"), max_length=254, blank=True, default="")
    email_password = models.TextField(blank=True, default="", editable=False)
    email_from = models.EmailField(_("Absenderadresse"), blank=True, default="")

    health_alert_email = models.CharField(
        _("Weitere Empfänger für Störungsmeldungen"),
        max_length=600,
        blank=True,
        default="",
    )
    signal_number = models.CharField(_("Signal-Absendernummer"), max_length=20, blank=True, default="")

    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )

    class Meta:
        verbose_name = _("Anbindungen")
        verbose_name_plural = _("Anbindungen")

    def __str__(self) -> str:
        return "Anbindungen"

    @classmethod
    def load(cls) -> IntegrationConfig:
        return cls.objects.filter(pk=1).first() or cls(pk=1)

    def save(self, *args, **kwargs):
        self.singleton = 1
        super().save(*args, **kwargs)

    def set_email_password(self, plaintext: str) -> None:
        self.email_password = encrypt_secret(plaintext) if plaintext else ""

    def get_email_password(self) -> str:
        return decrypt_secret(self.email_password) if self.email_password else ""
