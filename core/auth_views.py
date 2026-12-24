from django.contrib.auth.views import LoginView
from django.shortcuts import redirect

from core import password_reset
from core.demo_sandbox import DEMO_CREDENTIAL, is_demo_credentials, sandbox_enabled, start_demo
from core.i18n import apply_login_language
from core.mfa import mfa_enabled, mfa_required, user_has_confirmed_mfa
from core.qr_login import is_qr_login_enabled
from core.setup_wizard import setup_pending
from core.webauthn_auth import webauthn_enabled


class PasswordLoginView(LoginView):
    """Password login with optional TOTP/Passkey second step."""

    template_name = "registration/login.html"

    def dispatch(self, request, *args, **kwargs):
        # Nur hier gelten Einmalpasswörter (core/password_reset.py), nie für App-Tokens.
        request.accept_one_time_password = True
        return super().dispatch(request, *args, **kwargs)

    redirect_authenticated_user = True

    def post(self, request, *args, **kwargs):
        # Öffentliche Demo: „Demo“ / „Demo“ legt eine eigene Demo-Wache an.
        if is_demo_credentials(request.POST.get("username"), request.POST.get("password")):
            return start_demo(request)
        return super().post(request, *args, **kwargs)

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        if sandbox_enabled() and not form.is_bound:
            form.fields["username"].initial = DEMO_CREDENTIAL.capitalize()
            form.fields["password"].initial = DEMO_CREDENTIAL.capitalize()
            form.fields["password"].widget.render_value = True
        return form

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["webauthn_enabled"] = webauthn_enabled()
        context["qr_login_enabled"] = is_qr_login_enabled(self.request)
        context["setup_pending"] = setup_pending()
        context["password_reset_offered"] = not sandbox_enabled()
        return context

    def form_valid(self, form):
        user = form.get_user()
        if mfa_enabled() and user_has_confirmed_mfa(user):
            self.request.session["mfa_pending_user_id"] = user.pk
            self.request.session["mfa_next"] = self.get_redirect_url()
            self.request.session["mfa_failures"] = 0
            password_reset.remember_first_factor(self.request, user)
            return redirect("mfa_verify")
        code_hash = password_reset.used_code_hash(user)
        if code_hash and not password_reset.redeem(user, code_hash):
            form.add_error(None, form.get_invalid_login_error())
            return self.form_invalid(form)
        # Einmalpasswort: Die Sitzung läuft wie jede andere über das ModelBackend.
        user.backend = "django.contrib.auth.backends.ModelBackend"
        response = super().form_valid(form)
        if mfa_enabled() and mfa_required() and not user_has_confirmed_mfa(user):
            return apply_login_language(self.request, user, redirect("mfa_setup"))
        if password_reset.session_change_due(self.request):
            response = redirect(password_reset.change_url())
        return apply_login_language(self.request, user, response)
