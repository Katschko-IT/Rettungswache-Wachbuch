"""Formulare der Seite Einstellungen → Anbindungen."""

from __future__ import annotations

import re

from django import forms
from django.core.validators import validate_email
from django.utils.translation import gettext_lazy as _

from .integration_models import EMAIL_PORTS, IntegrationConfig
from .integrations import MAX_HEALTH_RECIPIENTS

# Nur ein Hostname: kein Schema, kein Pfad, kein Port, keine IP-Adresse.
_HOSTNAME = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$", re.IGNORECASE)


class IntegrationEmailForm(forms.ModelForm):
    email_port = forms.TypedChoiceField(
        label=_("SMTP-Port"),
        coerce=int,
        choices=[(port, str(port)) for port in EMAIL_PORTS],
        initial=587,
    )
    email_password = forms.CharField(
        label=_("Passwort"),
        required=False,
        strip=False,
        max_length=300,
        widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "new-password"}),
        help_text=_("Wird verschlüsselt gespeichert und nie wieder angezeigt. Leer lassen = unverändert."),
    )

    class Meta:
        model = IntegrationConfig
        fields = ["email_host", "email_port", "email_security", "email_user", "email_from"]
        help_texts = {
            "email_host": _("Name des Servers, z. B. smtp.example.org – ohne https:// und ohne Port."),
            "email_from": _("Leer = der Benutzername, falls er eine E-Mail-Adresse ist."),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email_host"].required = True

    def clean_email_host(self):
        host = (self.cleaned_data.get("email_host") or "").strip().lower()
        if not _HOSTNAME.match(host):
            raise forms.ValidationError(_("Bitte nur den Namen des Servers eintragen, z. B. smtp.example.org."))
        return host

    def save(self, commit=True):
        config = super().save(commit=False)
        password = self.cleaned_data.get("email_password") or ""
        if password:
            config.set_email_password(password)
        if commit:
            config.save()
        return config


class HealthAlertForm(forms.Form):
    health_alert_email = forms.CharField(
        label=_("Weitere Empfänger für Störungsmeldungen"),
        required=False,
        max_length=600,
        help_text=_("Bis zu fünf E-Mail-Adressen, durch Komma getrennt. Master-Admins erhalten die Meldungen ohnehin."),
    )

    def clean_health_alert_email(self):
        addresses = [part.strip() for part in (self.cleaned_data.get("health_alert_email") or "").split(",")]
        addresses = [address for address in addresses if address]
        if len(addresses) > MAX_HEALTH_RECIPIENTS:
            raise forms.ValidationError(_("Höchstens fünf Adressen."))
        for address in addresses:
            try:
                validate_email(address)
            except forms.ValidationError:
                raise forms.ValidationError(
                    _("„%(address)s“ ist keine gültige E-Mail-Adresse.") % {"address": address[:80]}
                ) from None
        return ", ".join(dict.fromkeys(addresses))


class SignalNumberForm(forms.Form):
    signal_number = forms.CharField(
        label=_("Signal-Absendernummer"),
        required=False,
        max_length=30,
        help_text=_("Nummer des Wachen-Handys, z. B. +49 151 1234567. Leer = Signal aus."),
    )

    def clean_signal_number(self):
        from .signal_messenger import normalize_number

        raw = (self.cleaned_data.get("signal_number") or "").strip()
        if not raw:
            return ""
        try:
            return normalize_number(raw)
        except ValueError:
            raise forms.ValidationError(_("Bitte eine gültige Telefonnummer eintragen.")) from None
