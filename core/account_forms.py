"""Formulare für das eigene Konto (``core/community_views.py``, ``core/api/account.py``)."""

from __future__ import annotations

from django import forms
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.models import User
from django.utils.translation import gettext_lazy as _

from .account_service import password_attempt_allowed
from .password_reset import is_issued_code


class ProfileForm(forms.ModelForm):
    """Eigene Angaben; eine andere E-Mail-Adresse nur mit dem aktuellen Passwort."""

    current_password = forms.CharField(
        required=False,
        strip=False,
        label=_("Aktuelles Passwort"),
        help_text=_("Nur nötig, wenn du die E-Mail-Adresse änderst. Sie dient auch bei „Passwort vergessen?“."),
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )

    class Meta:
        model = User
        fields = ["first_name", "last_name", "email"]
        labels = {
            "first_name": "Vorname",
            "last_name": "Nachname",
            "email": "E-Mail",
        }

    def clean(self):
        cleaned = super().clean()
        if "email" not in self.changed_data or "email" in self.errors:
            return cleaned
        password = self.cleaned_data.get("current_password")
        if not password:
            self.add_error(
                "current_password", _("Für eine andere E-Mail-Adresse bitte das aktuelle Passwort eingeben.")
            )
        elif not password_attempt_allowed(self.instance):
            self.add_error(
                "current_password",
                forms.ValidationError(
                    _("Zu viele Versuche. Bitte in 15 Minuten erneut versuchen."), code="rate_limited"
                ),
            )
        elif not self.instance.check_password(password):
            self.add_error("current_password", _("Das aktuelle Passwort ist falsch."))
        return cleaned


class OwnPasswordForm(SetPasswordForm):
    """Eigenes Passwort nach der Anmeldung mit einem Einmalpasswort."""

    def clean(self):
        cleaned = super().clean()
        if is_issued_code(self.user, cleaned.get("new_password1") or ""):
            self.add_error("new_password2", _("Bitte ein eigenes Passwort wählen, nicht das Einmalpasswort."))
        return cleaned
