"""„Passwort vergessen?“ auf der Anmeldeseite und Zurücksetzen im Teambereich."""

from __future__ import annotations

from django import forms
from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_http_methods, require_POST

from . import password_reset
from .access import membership_required
from .auth_session import stale_auth_redirect
from .integrations import email_enabled
from .middleware import rate_limit_ip
from .models import Membership
from .rate_limit import consume

REQUEST_LIMIT = 5
REQUEST_WINDOW_SECONDS = 15 * 60
ADMIN_LIMIT = 10
ADMIN_WINDOW_SECONDS = 60 * 60
MEMBER_LIMIT = 5


class PasswordResetRequestForm(forms.Form):
    identifier = forms.CharField(
        label=gettext_lazy("E-Mail-Adresse oder Benutzername"),
        max_length=254,
        widget=forms.TextInput(
            attrs={
                "autocomplete": "username",
                "autocapitalize": "none",
                "autocorrect": "off",
                "spellcheck": "false",
                "inputmode": "email",
            }
        ),
    )


def _no_store(response: HttpResponse) -> HttpResponse:
    response["Cache-Control"] = "no-store, max-age=0"
    return response


@require_http_methods(["GET", "POST"])
def password_reset_request(request: HttpRequest) -> HttpResponse:
    """Antwortet immer gleich; ob es ein Konto gibt, prüft erst der notify-worker."""
    if request.user.is_authenticated:
        return redirect("account_home")
    template = "registration/password_reset.html"
    if not email_enabled():
        return _no_store(render(request, template, {"mail_off": True}))
    if request.method == "GET":
        sent = "gesendet" in request.GET
        return _no_store(
            render(request, template, {"sent": sent, "form": None if sent else PasswordResetRequestForm()})
        )
    if not consume(
        "password_reset_ip", rate_limit_ip(request), limit=REQUEST_LIMIT, window_seconds=REQUEST_WINDOW_SECONDS
    ):
        return _no_store(render(request, template, {"rate_limited": True}, status=429))
    form = PasswordResetRequestForm(request.POST)
    if not form.is_valid():
        return _no_store(render(request, template, {"form": form}))
    if not password_reset.queue_reset_request(form.cleaned_data["identifier"]):
        return _no_store(render(request, template, {"rate_limited": True}, status=429))
    return redirect(f"{reverse('password_reset_request')}?gesendet=1")


def _problem_text(problem: str) -> str:
    return {
        "self": _("Dein eigenes Passwort änderst du unter Mein Konto."),
        "inactive": _("Das Konto ist nicht aktiv."),
        "higher_role": _(
            "Dieses Konto verwaltet den ganzen Server. Das Passwort setzt nur zurück, wer den Server betreibt."
        ),
        "second_factor": _(
            "Für Konten mit Verwaltungsrechten geht das nur, wenn ein zweiter Faktor eingerichtet ist. "
            "Sonst hilft die Person, die den Server betreibt."
        ),
        "no_password": _("Das Konto hat kein Passwort. Neue Personen bekommen eine Einladung."),
        "mail_off": _("Der E-Mail-Versand ist nicht eingerichtet."),
        "no_address": _("Für diese Person ist keine E-Mail-Adresse hinterlegt."),
        "shared_address": _(
            "Die E-Mail-Adresse steht bei mehreren Konten. Dorthin geht zur Sicherheit kein Einmalpasswort."
        ),
    }.get(problem, _("Für dieses Konto ist das nicht möglich."))


def reset_panel(actor, membership: Membership) -> dict:
    """Angaben für den Abschnitt „Passwort“ auf der Seite des Mitglieds."""
    problem = password_reset.admin_reset_problem(actor, membership)
    if problem:
        # Dienstkonto und Demo: kein Abschnitt, es gibt nichts zurückzusetzen.
        return {} if problem in ("service", "demo") else {"problem": _problem_text(problem)}
    mail_problem = password_reset.mail_problem(membership.user)
    if mail_problem:
        return {"way": "personal", "reason": _problem_text(mail_problem)}
    return {"way": "mail"}


@membership_required({Membership.Role.ADMIN})
@require_POST
def membership_password_reset(request, pk: int) -> HttpResponse:
    """Einmalpasswort per E-Mail auslösen oder – nur ohne E-Mail – einmal anzeigen."""
    membership = get_object_or_404(
        Membership.objects.select_related("user", "station"), pk=pk, station=request.membership.station
    )
    back = redirect("membership_update", pk=membership.pk)
    problem = password_reset.admin_reset_problem(request.user, membership)
    if problem:
        messages.error(request, _problem_text(problem))
        return back
    stale = stale_auth_redirect(
        request,
        reverse("membership_update", args=[membership.pk]),
        message=_("Zur Sicherheit bitte erneut anmelden, um das Passwort einer anderen Person zurückzusetzen."),
    )
    if stale:
        return stale
    way = "personal" if password_reset.mail_problem(membership.user) else "mail"
    if request.POST.get("way") != way:
        messages.error(request, _("Der Stand hat sich geändert. Bitte noch einmal prüfen."))
        return back
    if not (
        consume(
            "password_reset_admin", f"user:{request.user.pk}", limit=ADMIN_LIMIT, window_seconds=ADMIN_WINDOW_SECONDS
        )
        and consume(
            "password_reset_member",
            f"user:{membership.user_id}",
            limit=MEMBER_LIMIT,
            window_seconds=ADMIN_WINDOW_SECONDS,
        )
    ):
        messages.error(request, _("Zu viele Einmalpasswörter in kurzer Zeit. Bitte später erneut versuchen."))
        return back
    if way == "mail":
        password_reset.mail_code(request.user, membership)
        messages.success(
            request,
            _("Die E-Mail mit dem Einmalpasswort wird verschickt. Das bisherige Passwort gilt bis dahin weiter."),
        )
        return back
    code = password_reset.personal_code(request.user, membership)
    response = render(
        request,
        "core/password_reset_personal.html",
        {
            "edited_membership": membership,
            "code": code,
            "minutes": int(password_reset.CODE_TTL.total_seconds() // 60),
        },
    )
    return _no_store(response)
