from django.conf import settings
from django.utils.functional import SimpleLazyObject

from .access import CONTENT_ROLES, get_membership
from .models import HandoverEntry


def current_membership(request):
    user = getattr(request, "user", None)
    # membership_required hat die Mitgliedschaft schon geladen.
    membership = getattr(request, "membership", None) or (
        get_membership(user) if user and getattr(user, "is_authenticated", False) else None
    )
    nav_urgent_count = 0
    if membership and membership.role in CONTENT_ROLES:
        nav_urgent_count = (
            HandoverEntry.objects.filter(
                station=membership.station,
                priority=HandoverEntry.Priority.URGENT,
            )
            .exclude(status=HandoverEntry.Status.DONE)
            .count()
        )
    from .administration import has_administration, is_administration_page
    from .host_health import banner_for
    from .navigation import more_config, nav_config
    from .push import browser_check

    station = membership.station if membership else None
    config = nav_config(station)
    nav_keys = [entry["key"] for entry in config["entries"]]
    current = _current_url_name(request)
    administration_nav = has_administration(membership)
    administration_active = administration_nav and is_administration_page(current)
    for entry in config["entries"]:
        # Auf Seiten der Verwaltung ist nur „Verwaltung“ markiert.
        entry["current"] = not administration_active and _matches_prefix(current, entry["active"])
    return {
        "current_membership": membership,
        "nav_urgent_count": nav_urgent_count,
        "nav_conf": config,
        "nav_keys": nav_keys,
        # „Mehr“ gilt als aktiv, wenn die aktuelle Seite zu einem Bereich
        # gehört, der nicht in der Leiste steht.
        "more_active": not administration_active and _more_tab_is_active(request, nav_keys),
        # „Verwaltung“ steht nicht im Katalog: Keine Wache kann den Eintrag entfernen.
        "administration_nav": administration_nav,
        "administration_active": administration_active,
        # Bereiche der eigenen Funktion stehen unter „Mehr“ vorn.
        "more_order": more_config(station, membership),
        "display_station": station,
        # Abgleich des Push-Abos in diesem Browser (app.js).
        "push_check": browser_check(request, membership),
        # Host-Überwachung: nur Master-Admins echter Wachen, ohne Abfrage
        # (base.html blendet es am Wachenterminal aus).
        "host_health_banner": banner_for(membership) if membership else None,
    }


def _current_url_name(request):
    match = getattr(request, "resolver_match", None)
    return getattr(match, "url_name", "") if match else ""


def _matches_prefix(url_name, prefixes):
    return any(url_name == prefix or url_name.startswith(prefix) for prefix in prefixes)


def _more_tab_is_active(request, nav_keys):
    from .navigation import CATALOG

    url_name = _current_url_name(request)
    if not url_name or url_name == "more":
        return False
    in_bar = any(key in nav_keys and _matches_prefix(url_name, CATALOG[key][3]) for key in CATALOG)
    in_more = any(key not in nav_keys and _matches_prefix(url_name, CATALOG[key][3]) for key in CATALOG)
    return in_more and not in_bar


def application_metadata(request):
    from .community_views import registration_enabled
    from .demo import demo_accounts_for_display, demo_mode_enabled, demo_password
    from .demo_sandbox import demo_banner, demo_tour, sandbox_enabled
    from .privacy_models import DataProtectionOfficer
    from .push import web_push_enabled
    from .webauthn_auth import webauthn_enabled

    demo = demo_mode_enabled()
    public_dpo_contacts = (
        DataProtectionOfficer.objects.filter(
            is_active=True,
            publish_in_privacy_notice=True,
            station__is_active=True,
            station__demo_sandbox__isnull=True,
        )
        .select_related("station")
        .order_by("station__name", "-is_primary", "display_name")
    )
    return {
        "app_name": settings.APP_NAME,
        "source_url": settings.SOURCE_URL,
        "app_version": settings.APP_VERSION,
        "mfa_enabled": bool(getattr(settings, "MFA_ENABLED", True)),
        "webauthn_enabled": webauthn_enabled(),
        "web_push_enabled": web_push_enabled(),
        "registration_enabled": registration_enabled(),
        "demo_mode": demo,
        "demo_password": demo_password() if demo else "",
        "demo_accounts": demo_accounts_for_display() if demo and not sandbox_enabled() else [],
        "demo_sandbox_enabled": sandbox_enabled(),
        "feedback_enabled": bool(getattr(settings, "FEEDBACK_ENABLED", False)),
        "feedback_retention_days": getattr(settings, "FEEDBACK_RETENTION_DAYS", 0),
        "demo_idle_minutes": getattr(settings, "DEMO_SANDBOX_IDLE_MINUTES", 30),
        "demo_max_minutes": getattr(settings, "DEMO_SANDBOX_MAX_MINUTES", 120),
        "demo_banner": demo_banner(request),
        "demo_tour": demo_tour(request),
        "public_data_protection_officers": public_dpo_contacts,
        "site_profile": SimpleLazyObject(_current_site_profile),
    }


def _current_site_profile():
    from .site_profile import SiteProfile

    return SiteProfile.current()
