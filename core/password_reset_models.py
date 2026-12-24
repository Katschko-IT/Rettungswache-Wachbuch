"""Einmalpasswort nach „Passwort vergessen?“ und Warteschlange der Konto-E-Mails.

Ablauf und Regeln: ``core/password_reset.py``.
"""

from __future__ import annotations

from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone


class OneTimePassword(models.Model):
    """Höchstens ein Einmalpasswort je Konto; ein neues ersetzt das vorige.

    Das bisherige Passwort (``User.password``) gilt weiter, bis das
    Einmalpasswort eingelöst ist. Die Zeile verschwindet, sobald die Person ein
    eigenes Passwort gesetzt hat.
    """

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="one_time_password")
    # HMAC-SHA-256, nie der Klartext.
    code_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    # Eingelöst, aber noch kein eigenes Passwort gesetzt. Bleibt auch dann
    # stehen, wenn inzwischen ein weiteres Einmalpasswort ausgestellt wurde.
    change_due = models.BooleanField(default=False)

    class Meta:
        indexes = [models.Index(fields=["expires_at"], name="one_time_password_exp_idx")]

    def __str__(self) -> str:
        return f"Einmalpasswort {self.user_id}"


class AccountMail(models.Model):
    """Auftrag an den ``notify-worker``: eine E-Mail rund um das eigene Konto.

    Die Webanfrage legt nur diesen Auftrag an und prüft nicht, ob es ein Konto
    gibt: Antwort und Antwortzeit sind immer gleich. Nie steht hier ein
    Einmalpasswort; es entsteht erst beim Versand.
    """

    class Kind(models.TextChoices):
        RESET_REQUEST = "reset_request", "Passwort vergessen"
        RESET_BY_ADMIN = "reset_by_admin", "Zurücksetzen durch Master-Admin"
        PASSWORD_CHANGED = "password_changed", "Hinweis: Passwort geändert"
        EMAIL_CHANGED = "email_changed", "Hinweis: E-Mail-Adresse geändert"
        CHAT_KEY_REPLACED = "chat_key_replaced", "Hinweis: Chat-Schlüssel ersetzt"

    kind = models.CharField(max_length=20, choices=Kind.choices)
    user = models.ForeignKey(User, on_delete=models.CASCADE, null=True, blank=True, related_name="account_mails")
    # Eingabe aus dem Formular bzw. die bisherige E-Mail-Adresse.
    address = models.CharField(max_length=254, blank=True, default="")
    created_at = models.DateTimeField(default=timezone.now)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["pk"]
        indexes = [models.Index(fields=["next_attempt_at"], name="account_mail_due_idx")]

    def __str__(self) -> str:
        return f"{self.get_kind_display()} ({self.pk})"
