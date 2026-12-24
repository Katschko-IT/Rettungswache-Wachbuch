"""Verwaltung → Anbindungen: Zustand, Formulare und Tests je Dienst."""

from __future__ import annotations

import logging
import smtplib
import socket
import ssl

from django.conf import settings
from django.contrib import messages
from django.core.mail import EmailMessage, get_connection
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods

from . import integrations
from .access import membership_required
from .integration_forms import HealthAlertForm, IntegrationEmailForm
from .integration_models import IntegrationConfig
from .models import Membership
from .rate_limit import consume as rate_limit_consume
from .services import audit

logger = logging.getLogger(__name__)

TEST_MAIL_LIMIT = 5
TEST_MAIL_WINDOW = 10 * 60


def send_test_email(user) -> None:
    """Eine kurze Test-E-Mail an die eigene Adresse; Fehler gehen an den Aufrufer."""
    connection = get_connection(fail_silently=False)
    message = EmailMessage(
        _("%(app)s: Test der E-Mail-Anbindung") % {"app": settings.APP_NAME},
        _("Diese Nachricht bestätigt, dass der E-Mail-Versand eingerichtet ist."),
        to=[user.email],
        connection=connection,
    )
    if message.send(fail_silently=False) != 1:
        raise RuntimeError("not sent")


def _save_email(request, config):
    form = IntegrationEmailForm(request.POST, instance=config)
    if not form.is_valid():
        return form
    saved = form.save(commit=False)
    saved.updated_by = request.user
    saved.save()
    audit(
        request.user,
        request.membership.station,
        "integration.email_updated",
        saved,
        {"password_changed": bool(form.cleaned_data.get("email_password"))},
    )
    messages.success(request, _("E-Mail-Anbindung gespeichert. Jetzt am besten eine Test-E-Mail senden."))
    return None


def _remove_email(request, config):
    config.email_host = config.email_user = config.email_from = ""
    config.email_password = ""
    config.email_port = 587
    config.email_security = IntegrationConfig.Security.STARTTLS
    config.updated_by = request.user
    config.save()
    audit(request.user, request.membership.station, "integration.email_removed", config)
    messages.success(request, _("E-Mail-Anbindung entfernt. Das gespeicherte Passwort ist gelöscht."))


def _mail_problem(exc: Exception) -> str:
    """Was der Master-Admin prüfen kann, dahinter die Fehlerklasse für den Support. Nie die Serverantwort."""
    if isinstance(exc, socket.gaierror):
        text = _("Der SMTP-Server wurde nicht gefunden. Bitte den Namen prüfen.")
    elif isinstance(exc, smtplib.SMTPAuthenticationError):
        text = _("Benutzername oder Passwort wurde abgelehnt.")
    elif isinstance(exc, smtplib.SMTPSenderRefused | smtplib.SMTPRecipientsRefused):
        text = _("Absender oder Empfänger wurde abgelehnt. Bitte die Absenderadresse prüfen.")
    elif isinstance(exc, ssl.SSLError):
        text = _("Die verschlüsselte Verbindung kam nicht zustande. Bitte Port und Verschlüsselung prüfen.")
    elif isinstance(exc, OSError) and not isinstance(exc, smtplib.SMTPException):
        text = _("Der SMTP-Server ist nicht erreichbar. Bitte Name, Port und Verschlüsselung prüfen.")
    else:
        text = _("Der SMTP-Server hat die E-Mail nicht angenommen.")
    return f"{text} ({exc.__class__.__name__})"


def _test_email(request, config):
    if not integrations.email_enabled():
        messages.error(request, _("Der E-Mail-Versand ist noch nicht eingerichtet."))
        return
    if not request.user.email:
        messages.error(request, _("Für dein Konto ist keine E-Mail-Adresse hinterlegt."))
        return
    if not rate_limit_consume(
        "integration_test_mail", f"user:{request.user.pk}", limit=TEST_MAIL_LIMIT, window_seconds=TEST_MAIL_WINDOW
    ):
        messages.error(request, _("Zu viele Tests. Bitte in einigen Minuten erneut versuchen."))
        return
    ok = True
    try:
        send_test_email(request.user)
    except Exception as exc:  # Nur die Fehlerklasse: die Antwort des Servers bleibt im Log.
        ok = False
        logger.exception("Anbindungen: Test-E-Mail fehlgeschlagen")
        messages.error(request, _("Senden fehlgeschlagen: %(error)s") % {"error": _mail_problem(exc)})
    else:
        messages.success(request, _("Test-E-Mail an %(email)s gesendet.") % {"email": request.user.email})
    audit(request.user, request.membership.station, "integration.email_tested", config, {"ok": ok})


def _save_simple(request, config, form_class, field, action, message):
    form = form_class(request.POST)
    if not form.is_valid():
        return form
    setattr(config, field, form.cleaned_data[field])
    config.updated_by = request.user
    config.save()
    audit(request.user, request.membership.station, action, config)
    messages.success(request, message)
    return None


# Hinweis (ADR-0002): IntegrationConfig (pk=1) gilt serverweit für die gesamte
# Installation. Vor einem Mehrwachen-Betrieb auf einem Server muss diese Seite
# auf System-Admins beschränkt oder je Wache getrennt werden.
@membership_required({Membership.Role.ADMIN})
@require_http_methods(["GET", "POST"])
def integrations_page(request):
    station = request.membership.station
    config = IntegrationConfig.load()
    email_env = integrations.email_from_env()
    health_env = integrations.health_from_env()
    demo = bool(getattr(settings, "DEMO_SANDBOX", False))
    bound = {}

    if request.method == "POST":
        action = request.POST.get("action", "")
        failed = None
        if demo:
            messages.error(request, _("In der öffentlichen Demo lassen sich Anbindungen nicht ändern."))
        elif action == "email_test":
            _test_email(request, config)
        elif action in {"email", "email_remove"} and email_env:
            messages.error(request, _("Die E-Mail-Anbindung steht in der Datei .env und wird dort geändert."))
        elif action == "email":
            failed = _save_email(request, config)
        elif action == "email_remove":
            _remove_email(request, config)
        elif action == "health" and not health_env:
            failed = _save_simple(
                request,
                config,
                HealthAlertForm,
                "health_alert_email",
                "integration.health_updated",
                _("Empfänger gespeichert."),
            )
        if failed is None:
            return redirect("integrations")
        bound[action] = failed
        config = IntegrationConfig.load()

    active = integrations.email_config()
    from .push import web_push_enabled

    context = {
        "demo": demo,
        "email_form": bound.get("email") or IntegrationEmailForm(instance=config),
        "email_env": email_env,
        "email_active": active,
        "email_has_password": bool(config.email_password),
        "email_stored": bool(config.email_host),
        "health_form": bound.get("health")
        or HealthAlertForm(initial={"health_alert_email": config.health_alert_email}),
        "health_env": health_env,
        "health_recipients": integrations.health_alert_recipients(),
        "web_push": bool(web_push_enabled()),
        "push_relay": bool(getattr(settings, "PUSH_RELAY_URL", "")),
        "station": station,
        "feed_hosts": sorted(getattr(settings, "FEED_ALLOWED_HOSTS", []) or []),
    }
    return render(request, "core/integrations.html", context)
