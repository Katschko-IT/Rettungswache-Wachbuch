"""Registration and personal account area."""

from __future__ import annotations

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.models import User
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import account_service, password_reset
from .access import get_membership, membership_required
from .account_forms import OwnPasswordForm, ProfileForm
from .auth_session import stale_auth_redirect
from .avatars import initials_for
from .forms import AvatarForm, RegistrationForm
from .middleware import rate_limit_ip
from .models import Membership, RegistrationRequest, UserProfile
from .rate_limit import consume as rate_limit_consume
from .services import audit


def registration_enabled():
    return bool(getattr(settings, "REGISTRATION_ENABLED", False))


def _client_ip(request):
    return rate_limit_ip(request)


def _registration_rate_limited(request):
    ip = _client_ip(request)
    return not rate_limit_consume(
        "register",
        ip,
        limit=int(getattr(settings, "REGISTRATION_RATE_LIMIT", 5) or 5),
        window_seconds=3600,
    )


def _can_view_avatar(viewer, target_user):
    if viewer.id == target_user.id:
        return True
    viewer_membership = get_membership(viewer)
    target_membership = get_membership(target_user)
    return bool(
        viewer_membership and target_membership and viewer_membership.station_id == target_membership.station_id
    )


@require_http_methods(["GET", "POST"])
def register(request):
    if not registration_enabled():
        raise Http404
    if request.user.is_authenticated:
        return redirect("landing")
    form = RegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if _registration_rate_limited(request):
            messages.error(request, "Zu viele Registrierungen von dieser Adresse. Bitte später erneut versuchen.")
            return render(request, "registration/register.html", {"form": form})
        with transaction.atomic():
            user = User.objects.create_user(
                username=form.cleaned_data["username"],
                password=form.cleaned_data["password1"],
                first_name=form.cleaned_data.get("first_name") or "",
            )
            UserProfile.for_user(user)
            RegistrationRequest.objects.create(
                user=user,
                preferred_station=form.cleaned_data["preferred_station"],
                note=form.cleaned_data.get("note") or "",
            )
            audit(
                user,
                form.cleaned_data["preferred_station"],
                "registration.submitted",
                user,
                {
                    "fields": ["username", "preferred_station"],
                },
            )
        messages.success(
            request,
            "Konto angelegt. Nach der Anmeldung freigibt der Master-Admin den Wachenzugang.",
        )
        return redirect("login")
    return render(request, "registration/register.html", {"form": form})


def _own_password_after_reset(request):
    """Nach dem Einmalpasswort: nur dieser eine Schritt, ohne altes Passwort."""
    stale = stale_auth_redirect(
        request,
        password_reset.change_url(),
        password_reset.CHANGE_MAX_AGE_SECONDS,
        message=_("Das hat zu lange gedauert. Bitte mit einem neuen Einmalpasswort anmelden."),
    )
    if stale:
        return stale
    # Nur dieses Formular; Profil und Bild lassen sich erst danach ändern.
    submitted = request.method == "POST" and request.POST.get("action") == "password"
    form = OwnPasswordForm(request.user, request.POST if submitted else None, prefix="password")
    if submitted and form.is_valid():
        membership = get_membership(request.user)
        account_service.change_password(form, membership.station if membership else None)
        update_session_auth_hash(request, request.user)
        password_reset.own_password_set(request.user, request)
        messages.success(request, _("Dein eigenes Passwort gilt ab jetzt."))
        return redirect(settings.LOGIN_REDIRECT_URL)
    return render(request, "core/account_own_password.html", {"password_form": form})


@require_http_methods(["GET", "POST"])
def account_home(request):
    if not request.user.is_authenticated:
        return redirect(f"{reverse('login')}?next={reverse('account_home')}")
    if password_reset.session_change_due(request) and password_reset.change_due(request.user):
        return _own_password_after_reset(request)
    if request.method == "POST" and account_service.is_shared_account(request.user):
        messages.error(request, _("Dieses Konto wird gemeinsam genutzt und lässt sich hier nicht ändern."))
        return redirect("account_home")
    membership = get_membership(request.user)
    station = membership.station if membership else None
    registration = RegistrationRequest.objects.filter(user=request.user).first()
    profile = UserProfile.for_user(request.user)
    action = request.POST.get("action") if request.method == "POST" else None
    avatar_form = AvatarForm(prefix="avatar")
    if action == "profile":
        profile_form = ProfileForm(request.POST, instance=request.user, prefix="profile")
        password_form = PasswordChangeForm(request.user, prefix="password")
        if profile_form.is_valid():
            account_service.save_profile(request.user, profile_form, station)
            messages.success(request, "Profil wurde gespeichert.")
            return redirect("account_home")
    elif action == "password":
        profile_form = ProfileForm(instance=request.user, prefix="profile")
        if not account_service.password_attempt_allowed(request.user):
            messages.error(request, _("Zu viele Versuche. Bitte in 15 Minuten erneut versuchen."))
            return redirect("account_home")
        password_form = PasswordChangeForm(request.user, request.POST, prefix="password")
        if password_form.is_valid():
            revoked = account_service.change_password(password_form, station)
            update_session_auth_hash(request, request.user)
            if revoked:
                messages.success(
                    request,
                    "Passwort wurde geändert. Alle App-Tokens wurden widerrufen – bitte neu erzeugen.",
                )
            else:
                messages.success(request, "Passwort wurde geändert.")
            return redirect("account_home")
    elif action == "avatar":
        if not account_service.avatar_upload_allowed(request.user):
            messages.error(request, _("Zu viele Anfragen. Bitte später erneut versuchen."))
            return redirect("account_home")
        profile_form = ProfileForm(instance=request.user, prefix="profile")
        password_form = PasswordChangeForm(request.user, prefix="password")
        avatar_form = AvatarForm(request.POST, request.FILES, prefix="avatar")
        if avatar_form.is_valid():
            if avatar_form.cleaned_data.get("clear_avatar"):
                account_service.clear_avatar(request.user, station)
                messages.success(request, "Profilbild wurde entfernt.")
            else:
                account_service.save_avatar(
                    request.user,
                    avatar_form.cleaned_data["avatar_bytes"],
                    avatar_form.cleaned_data["avatar_content_type"],
                    station,
                )
                messages.success(request, "Profilbild wurde gespeichert.")
            return redirect("account_home")
    else:
        profile_form = ProfileForm(instance=request.user, prefix="profile")
        password_form = PasswordChangeForm(request.user, prefix="password")
    return render(
        request,
        "core/account.html",
        {
            "profile_form": profile_form,
            "password_form": password_form,
            "avatar_form": avatar_form,
            "profile": profile,
            "initials": initials_for(request.user),
            "membership": membership,
            "registration": registration,
            "shared_account": account_service.is_shared_account(request.user),
            "two_factor_hint": account_service.two_factor_hint(request, station),
        },
    )


@require_GET
def avatar_image(request, user_id):
    if not request.user.is_authenticated:
        raise Http404
    target = get_object_or_404(User, pk=user_id, is_active=True)
    if not _can_view_avatar(request.user, target):
        raise Http404
    profile = UserProfile.objects.filter(user=target).first()
    if not profile or not profile.avatar:
        raise Http404
    response = HttpResponse(bytes(profile.avatar), content_type=profile.avatar_content_type or "image/jpeg")
    response["Cache-Control"] = "private, max-age=300"
    return response


@membership_required({Membership.Role.ADMIN})
@require_POST
def registration_reject(request, pk):
    item = get_object_or_404(
        RegistrationRequest,
        pk=pk,
        status=RegistrationRequest.Status.PENDING,
        preferred_station=request.membership.station,
    )
    item.status = RegistrationRequest.Status.REJECTED
    item.reviewed_at = timezone.now()
    item.reviewed_by = request.user
    item.save(update_fields=["status", "reviewed_at", "reviewed_by"])
    item.user.is_active = False
    item.user.save(update_fields=["is_active"])
    audit(
        request.user,
        request.membership.station,
        "registration.rejected",
        item.user,
        {
            "fields": ["status"],
        },
    )
    messages.success(request, "Registrierung wurde abgelehnt.")
    return redirect("team")
