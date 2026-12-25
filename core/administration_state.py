"""Zustände der Seite „Verwaltung“: Zahlen, offene Punkte, Einrichtungsliste.

Alles wird aus vorhandenen Daten der eigenen Wache gelesen; nichts wird
angelegt. Zahlen gelten immer für die ganze Wache, nie für eine Person. Alle
Zählungen einer Seite laufen in einer Abfrage (``Facts._numbers``) und nur für
das, was die Person sieht.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from django.db.models import Exists, F, Func, IntegerField, OuterRef, Q, QuerySet, Subquery
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from django.utils.functional import cached_property
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from .administration import LEADS, Entry, active_functions, mfa_fixed_on_server
from .models import (
    ApiToken,
    CalendarFeedToken,
    ChatReport,
    Checklist,
    ChecklistItem,
    EmployeeActivation,
    Membership,
    RegistrationRequest,
    Station,
    StationTask,
    TotpDevice,
    WebAuthnCredential,
)

Role = Membership.Role

REMINDERS_LATE_AFTER = timedelta(hours=48)
DIGEST_LATE_AFTER = timedelta(days=8)

MODULE_FLAGS = (
    "calendar_enabled",
    "birthdays_enabled",
    "coffee_enabled",
    "feeds_enabled",
    "tasks_enabled",
    "chat_enabled",
    "pinboard_enabled",
    "checklists_enabled",
    "mpg_enabled",
    "warehouse_enabled",
    "fleet_enabled",
    "display_enabled",
    "orga_enabled",
    "safety_enabled",
)
AGREEMENT_FLAGS = (
    "mpg_training_required",
    "chat_media_enabled",
    "safety_names_agreed",
    "sop_receipt_names_agreed",
)


# --- Zählungen -----------------------------------------------------------------


def _people(station) -> QuerySet:
    """Aktive persönliche Konten, ohne das Dienstkonto des Wachenterminals."""
    from .terminal_models import StationTerminalCode

    return Membership.objects.filter(station=station, is_active=True, user__is_active=True).exclude(
        Exists(StationTerminalCode.objects.filter(service_user=OuterRef("user")))
    )


def admins_without_mfa(station) -> QuerySet:
    from .webauthn_auth import webauthn_enabled

    missing = _people(station).filter(
        ~Exists(TotpDevice.objects.filter(user=OuterRef("user"), is_confirmed=True)), role=Role.ADMIN
    )
    if webauthn_enabled():
        missing = missing.filter(~Exists(WebAuthnCredential.objects.filter(user=OuterRef("user"))))
    return missing


def _vehicles(station):
    from .fleet_models import Vehicle

    return Vehicle.objects.filter(station=station, is_active=True)


def _devices(station):
    from .mpg_models import MedicalDevice

    return MedicalDevice.objects.filter(station=station).exclude(current_status=MedicalDevice.Status.DECOMMISSIONED)


def _items(station):
    from .warehouse_models import MedicalItem

    return MedicalItem.objects.filter(station=station)


def _locations(station):
    from .warehouse_models import StorageLocation

    return StorageLocation.objects.filter(station=station)


def _disinfectants(station):
    from .fleet_models import DisinfectantMaster

    return DisinfectantMaster.objects.filter(station=station, is_active=True)


def _levels(station):
    from .fleet_models import DisinfectionLevel

    return DisinfectionLevel.objects.filter(station=station, is_active=True)


def _schedules(station):
    from .wachalltag_models import ChecklistSchedule

    return ChecklistSchedule.objects.filter(station=station, checklist__is_active=True)


def _instructions(station):
    from .orga_models import SOPDocument

    return SOPDocument.objects.filter(station=station, status=SOPDocument.Status.ACTIVE)


def _contacts(station):
    from .orga_models import StationContact

    return StationContact.objects.filter(station=station)


def _trainings(station):
    from safety.models import SafetyForm

    return SafetyForm.objects.filter(station=station, status=SafetyForm.Status.ACTIVE)


def _equipment(station):
    from .wachalltag_models import StationAsset

    return StationAsset.objects.filter(station=station)


def _coffee_participants(station):
    from coffee.models import CoffeeParticipant

    month = timezone.localdate().replace(day=1)
    return CoffeeParticipant.objects.filter(station=station).filter(Q(until__isnull=True) | Q(until__gte=month))


def _terminals(station):
    from .terminal_models import StationTerminal

    return StationTerminal.objects.filter(station=station, revoked_at__isnull=True)


def _terminal_codes(station):
    from .terminal_models import StationTerminalCode

    return StationTerminalCode.objects.filter(station=station)


def _displays(station):
    from .display_models import DisplayToken

    return DisplayToken.objects.filter(station=station, revoked_at__isnull=True).filter(
        Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now())
    )


def _app_tokens(station):
    return ApiToken.objects.filter(
        Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now()),
        is_active=True,
        last_used_at__isnull=False,
        user__is_active=True,
        user__station_memberships__station=station,
        user__station_memberships__is_active=True,
    )


def _error_events(station):
    from django.conf import settings

    from .diagnostics_models import ErrorEvent

    days = int(getattr(settings, "ERROR_EVENT_RETENTION_DAYS", 30))
    return ErrorEvent.objects.filter(station=station, occurred_at__gte=timezone.now() - timedelta(days=days))


COUNTS: dict[str, Callable[[Any], QuerySet]] = {
    "people": _people,
    "admins": lambda station: _people(station).filter(role=Role.ADMIN),
    "admins_without_mfa": admins_without_mfa,
    "invites": lambda station: EmployeeActivation.objects.filter(
        station=station, used_at__isnull=True, revoked_at__isnull=True, expires_at__gt=timezone.now()
    ),
    # Wie pending_registrations_for_station (core/access.py).
    "registrations": lambda station: RegistrationRequest.objects.filter(
        status=RegistrationRequest.Status.PENDING, user__is_active=True, preferred_station=station
    ),
    "vehicles": _vehicles,
    "devices": _devices,
    "items": _items,
    "locations": _locations,
    "disinfectants": _disinfectants,
    "levels": _levels,
    "levels_open": lambda station: _levels(station).filter(rule_confirmed_at__isnull=True),
    "checklists": lambda station: Checklist.objects.filter(station=station, is_active=True),
    "checklists_filled": lambda station: Checklist.objects.filter(station=station, is_active=True).filter(
        Exists(ChecklistItem.objects.filter(checklist=OuterRef("pk")))
    ),
    "schedules": _schedules,
    "tasks": lambda station: StationTask.objects.filter(station=station, is_active=True),
    "instructions": _instructions,
    "contacts": _contacts,
    "trainings": _trainings,
    "equipment": _equipment,
    "coffee_participants": _coffee_participants,
    "terminals": _terminals,
    "terminals_used": lambda station: _terminals(station).filter(last_used_at__isnull=False),
    "terminals_locked": lambda station: _terminals(station).filter(locked_until__gt=timezone.now()),
    "terminal_codes": _terminal_codes,
    "displays": _displays,
    "displays_used": lambda station: _displays(station).filter(last_used_at__isnull=False),
    "app_tokens": _app_tokens,
    "calendar_feeds": lambda station: CalendarFeedToken.objects.filter(station=station, is_active=True),
    "errors": _error_events,
    "chat_reports": lambda station: ChatReport.objects.filter(station=station, handled_at__isnull=True),
}

# Zählungen, die ein Eintrag für seinen Zustand braucht.
ENTRY_COUNTS = {
    "team": ("people",),
    "invites": ("invites",),
    "vehicles": ("vehicles",),
    "disinfection_plan": ("levels", "levels_open"),
    "disinfectants": ("disinfectants",),
    "medical_devices": ("devices",),
    "items": ("items",),
    "locations": ("locations",),
    "checklists": ("checklists",),
    "schedules": ("schedules",),
    "tasks": ("tasks",),
    "instructions": ("instructions", "contacts"),
    "trainings": ("trainings",),
    "equipment": ("equipment",),
    "coffee_participants": ("coffee_participants",),
    "terminal": ("terminals",),
    "display_links": ("displays",),
    "calendar_feeds": ("calendar_feeds",),
    "errors": ("errors",),
}
LEAD_COUNTS = ("levels_open", "checklists")
ADMIN_COUNTS = (
    "people",
    "admins",
    "admins_without_mfa",
    "registrations",
    "vehicles",
    "devices",
    "items",
    "checklists_filled",
    "instructions",
    "contacts",
    "coffee_participants",
    "terminals_used",
    "terminals_locked",
    "terminal_codes",
    "displays_used",
    "app_tokens",
    "chat_reports",
)


def _count(queryset: QuerySet) -> Subquery:
    # Func statt Count: kein GROUP BY, dadurch 0 statt NULL ohne Treffer.
    counted = queryset.order_by().annotate(total=Func(F("pk"), function="COUNT", output_field=IntegerField()))
    return Subquery(counted.values("total"))


class Facts:
    """Tatsachen über die eigene Wache, erst bei Bedarf geladen."""

    def __init__(self, membership: Membership, entries: list[Entry]):
        self.membership = membership
        self.station = membership.station
        self.is_admin = membership.role == Role.ADMIN
        self.is_lead = membership.role in LEADS
        needed: set[str] = set()
        for entry in entries:
            needed.update(ENTRY_COUNTS.get(entry.key, ()))
        if self.is_lead:
            needed.update(LEAD_COUNTS)
        if self.is_admin:
            needed.update(ADMIN_COUNTS)
        self._needed = sorted(needed)

    @cached_property
    def _numbers(self) -> dict[str, int]:
        if not self._needed:
            return {}
        columns = {f"n_{name}": _count(COUNTS[name](OuterRef("pk"))) for name in self._needed}
        row = Station.objects.filter(pk=self.station.pk).order_by().annotate(**columns).values(*columns).get()
        return {name: row[f"n_{name}"] or 0 for name in self._needed}

    def count(self, name: str) -> int:
        return self._numbers[name]

    # --- nur Master-Admin: Angaben des Servers -------------------------------

    @cached_property
    def server_visible(self) -> bool:
        """Echte Wache, keine Demo: nur dort gibt es Serverzustand und Einrichtung."""
        from .host_health import host_health_visible

        return self.is_admin and host_health_visible(self.membership)

    @cached_property
    def health(self):
        from .host_health import UNAVAILABLE, read_host_health

        return read_host_health() if self.server_visible else UNAVAILABLE

    @cached_property
    def auth_problems(self) -> tuple:
        from .host_health import read_auth_health

        return read_auth_health() if self.server_visible else ()

    @cached_property
    def reminders_late(self) -> bool:
        """Ein Zeitplan-Schritt meldet Fehler oder lief zu lange nicht. Nie gelaufen: kein Alarm."""
        from .deadline_reminders import schedule_status

        if not self.server_visible:
            return False
        now = timezone.now()
        status = schedule_status()
        for name, limit in (("reminders", REMINDERS_LATE_AFTER), ("digest", DIGEST_LATE_AFTER)):
            job = status[name]
            if job.error_at or (job.last_success_at and now - job.last_success_at > limit):
                return True
        return False

    @cached_property
    def profile(self):
        from .site_profile import SiteProfile

        return SiteProfile.current()

    @cached_property
    def email_on(self) -> bool:
        from .integrations import email_enabled

        return email_enabled()

    @cached_property
    def own_mfa_missing(self) -> bool:
        from .mfa import user_has_confirmed_mfa

        return not user_has_confirmed_mfa(self.membership.user)


# --- Zustand je Eintrag ------------------------------------------------------------


@dataclass(frozen=True)
class State:
    text: str
    # Klasse des Stempels; leer: schlichter Text ohne Stempel.
    tone: str = ""


def _amount(name: str) -> Callable[[Facts], State]:
    def state(facts: Facts) -> State:
        total = facts.count(name)
        if not total:
            return State(_("Noch leer"), "neutral")
        return State(_("%(count)s aktiv") % {"count": total})

    return state


def _station_data(facts: Facts) -> State:
    if has_address(facts.station):
        return State(_("Vollständig"), "success")
    return State(_("Anschrift fehlt"), "warning")


def _modules(facts: Facts) -> State:
    return State(_("%(count)s an") % {"count": sum(bool(getattr(facts.station, flag)) for flag in MODULE_FLAGS)})


def _agreements(facts: Facts) -> State:
    active = sum(bool(getattr(facts.station, flag)) for flag in AGREEMENT_FLAGS)
    return State(_("%(count)s von %(total)s an") % {"count": active, "total": len(AGREEMENT_FLAGS)})


def _surroundings(facts: Facts) -> State:
    names = [
        label
        for flag, label in (
            ("weather_enabled", _("Wetter")),
            ("traffic_enabled", _("Verkehr")),
            ("waste_calendar_enabled", _("Müllkalender")),
        )
        if getattr(facts.station, flag)
    ]
    return State(_("An: %(names)s") % {"names": ", ".join(names)}) if names else State(_("Nicht genutzt"), "neutral")


def _invites(facts: Facts) -> State:
    total = facts.count("invites")
    return State(_("%(count)s offen") % {"count": total}) if total else State(_("Keine offen"))


def _mfa(facts: Facts) -> State:
    if mfa_fixed_on_server():
        return State(_("Auf dem Server festgelegt"), "neutral")
    return State(_("An")) if facts.profile and facts.profile.mfa_required else State(_("Aus"))


def _levels_state(facts: Facts) -> State:
    if facts.count("levels_open"):
        return State(_("%(count)s nicht bestätigt") % {"count": facts.count("levels_open")}, "warning")
    return _amount("levels")(facts)


def _instructions_state(facts: Facts) -> State:
    if not facts.count("instructions") and not facts.count("contacts"):
        return State(_("Noch leer"), "neutral")
    documents = ngettext("%(count)s Dienstanweisung", "%(count)s Dienstanweisungen", facts.count("instructions")) % {
        "count": facts.count("instructions")
    }
    contacts = ngettext("%(count)s Kontakt", "%(count)s Kontakte", facts.count("contacts")) % {
        "count": facts.count("contacts")
    }
    return State(f"{documents}, {contacts}")


def _used(name: str) -> Callable[[Facts], State]:
    def state(facts: Facts) -> State:
        total = facts.count(name)
        return State(_("%(count)s aktiv") % {"count": total}) if total else State(_("Nicht genutzt"), "neutral")

    return state


def _email(facts: Facts) -> State:
    return State(_("Eingerichtet"), "success") if facts.email_on else State(_("Fehlt"), "warning")


def _health_recipients(facts: Facts) -> State:
    from .integrations import health_alert_recipients

    total = len(health_alert_recipients())
    if not total:
        return State(_("Optional"), "neutral")
    return State(ngettext("%(count)s Adresse", "%(count)s Adressen", total) % {"count": total})


def _push(facts: Facts) -> State:
    from .crew_notifications import push_relay_enabled
    from .push import web_push_enabled

    on, off = _("an"), _("aus")
    return State(
        _("Browser %(browser)s, App %(app)s")
        % {"browser": on if web_push_enabled() else off, "app": on if push_relay_enabled() else off}
    )


def _legal(facts: Facts) -> State:
    return State(_("Vollständig"), "success") if legal_complete(facts) else State(_("Fehlt"), "warning")


def _backup(facts: Facts) -> State:
    if not facts.health.available or facts.health.is_stale():
        return State(_("Nicht überwacht"), "neutral")
    newest = facts.health.backup_newest_at
    if newest is None:
        return State(_("Fehlt"), "warning")
    text = _backup_age(newest)
    if any(problem.area == "backup" for problem in facts.health.problems):
        return State(text, "warning")
    return State(text)


def _backup_age(newest) -> str:
    hours = max(int((timezone.now() - newest).total_seconds() // 3600), 0)
    if hours < 1:
        return _("Letzte Sicherung vor weniger als einer Stunde")
    if hours < 48:
        return ngettext("Letzte Sicherung vor %(count)s Stunde", "Letzte Sicherung vor %(count)s Stunden", hours) % {
            "count": hours
        }
    days = hours // 24
    return ngettext("Letzte Sicherung vor %(count)s Tag", "Letzte Sicherung vor %(count)s Tagen", days) % {
        "count": days
    }


def _errors(facts: Facts) -> State:
    total = facts.count("errors")
    return State(_("%(count)s gespeichert") % {"count": total}) if total else State(_("Keine gespeichert"))


STATES: dict[str, Callable[[Facts], State]] = {
    "station_data": _station_data,
    "modules": _modules,
    "agreements": _agreements,
    "surroundings": _surroundings,
    "team": _amount("people"),
    "invites": _invites,
    "mfa": _mfa,
    "vehicles": _amount("vehicles"),
    "disinfection_plan": _levels_state,
    "disinfectants": _amount("disinfectants"),
    "medical_devices": _amount("devices"),
    "items": _amount("items"),
    "locations": _amount("locations"),
    "checklists": _amount("checklists"),
    "schedules": _amount("schedules"),
    "tasks": _amount("tasks"),
    "instructions": _instructions_state,
    "trainings": _amount("trainings"),
    "equipment": _amount("equipment"),
    "coffee_participants": _amount("coffee_participants"),
    "terminal": _used("terminals"),
    "display_links": _used("displays"),
    "calendar_feeds": _used("calendar_feeds"),
    "email": _email,
    "health_recipients": _health_recipients,
    "push": _push,
    "legal": _legal,
    "backup": _backup,
    "errors": _errors,
}


def entry_state(entry: Entry, facts: Facts) -> State | None:
    build = STATES.get(entry.key)
    return build(facts) if build else None


def has_address(station) -> bool:
    return bool(station.street and station.postal_code and station.city)


def legal_complete(facts: Facts) -> bool:
    return bool(facts.profile and facts.profile.is_configured and facts.profile.privacy_contact)


# --- „Jetzt wichtig“ -----------------------------------------------------------------


@dataclass(frozen=True)
class Attention:
    text: str
    url: str
    urgent: bool = False


# Bereiche mit Karten aus core/module_overview.py, je Funktion.
CARD_FUNCTIONS = {"is_mpg_lead": "mpg", "is_material_lead": "warehouse", "is_fleet_lead": "fleet"}


def _function_cards(membership: Membership) -> list[Attention]:
    from .module_overview import module_attention_cards

    areas = {CARD_FUNCTIONS[field] for field in active_functions(membership) if field in CARD_FUNCTIONS}
    if not areas or membership.role in LEADS:
        # Leitung: Dieselben Karten stehen schon auf der Übersicht.
        return []
    cards = module_attention_cards(membership.station, membership.user, membership=membership)
    return [
        Attention(f"{card['value']} {card['title']}: {card['subtitle']}", card["href"], card["tone"] == "danger")
        for card in cards
        if card["attention"] and card["key"] in areas
    ]


def _admin_attention(facts: Facts) -> list[Attention]:
    from .community_views import registration_enabled

    items = []
    system = f"{reverse('system_status')}#betrieb"
    problems = (len(facts.health.problems) if facts.health.alerting else 0) + len(facts.auth_problems)
    if problems:
        items.append(
            Attention(
                ngettext("Server: %(count)s Punkt prüfen", "Server: %(count)s Punkte prüfen", problems)
                % {"count": problems},
                system,
                urgent=True,
            )
        )
    waiting = facts.count("registrations") if registration_enabled() else 0
    if waiting:
        items.append(
            Attention(
                ngettext("%(count)s Person wartet auf Freigabe", "%(count)s Personen warten auf Freigabe", waiting)
                % {"count": waiting},
                reverse("team"),
            )
        )
    reports = facts.count("chat_reports") if facts.station.chat_enabled else 0
    if reports:
        items.append(
            Attention(
                ngettext("%(count)s gemeldete Chatnachricht", "%(count)s gemeldete Chatnachrichten", reports)
                % {"count": reports},
                reverse("administration_chat_reports"),
            )
        )
    if facts.health.is_stale():
        items.append(Attention(_("Die Server-Überwachung meldet sich nicht mehr"), system))
    if facts.reminders_late:
        items.append(Attention(_("Erinnerungen laufen nicht"), reverse("system_status")))
    if _terminal_enabled() and facts.count("terminals_locked"):
        items.append(Attention(_("Wachenterminal gesperrt: zu viele falsche Codes"), reverse("terminal_admin")))
    return items


def _terminal_enabled() -> bool:
    from .terminal import terminal_enabled

    return terminal_enabled()


def attention_items(facts: Facts) -> list[Attention]:
    """Nur Punkte, die nach dem Erledigen verschwinden. Dringendes zuerst."""
    membership, station = facts.membership, facts.station
    items = _admin_attention(facts) if facts.is_admin else []
    hygiene = "is_hygiene_lead" in active_functions(membership)
    if station.fleet_enabled and (facts.is_lead or hygiene) and facts.count("levels_open"):
        total = facts.count("levels_open")
        items.append(
            Attention(
                ngettext(
                    "%(count)s Desinfektionsstufe nicht bestätigt",
                    "%(count)s Desinfektionsstufen nicht bestätigt",
                    total,
                )
                % {"count": total},
                reverse("fleet_disinfection_levels_manage"),
            )
        )
    if membership.role == Role.SHIFT_LEAD and station.checklists_enabled and not facts.count("checklists"):
        items.append(
            Attention(
                _("Checklisten sind an, aber es gibt keine. Anlegen kann sie der Master-Admin."),
                reverse("checklists"),
            )
        )
    if membership.role == Role.CASHIER and station.coffee_enabled and not facts.count("coffee_participants"):
        items.append(Attention(_("Noch niemand nimmt an der Kaffeekasse teil"), reverse("coffee_participants")))
    items.extend(_function_cards(membership))
    return sorted(items, key=lambda item: not item.urgent)


# --- Einrichtung -----------------------------------------------------------------------


@dataclass(frozen=True)
class Step:
    key: str
    title: str
    text: str
    url: str
    done: bool
    required: bool = True
    # Freiwillig, aber mit Nachdruck: steht vor den übrigen freiwilligen Schritten.
    recommended: bool = False
    # Ohne Server-Überwachung ist die Sicherung unbekannt: weder fertig noch offen.
    unknown: bool = False
    links: tuple[tuple[str, str], ...] = ()

    @property
    def state(self) -> State:
        if self.done:
            return State(_("Eingerichtet"), "success")
        if self.unknown:
            return State(_("Nicht überwacht"), "neutral")
        if self.required:
            return State(_("Offen"), "warning")
        return State(_("Empfohlen"), "info") if self.recommended else State(_("Optional"), "neutral")


@dataclass
class Setup:
    steps: list[Step]
    open_steps: list[Step] = field(init=False)
    done_steps: list[Step] = field(init=False)
    required_total: int = field(init=False)
    required_done: int = field(init=False)

    def __post_init__(self):
        required = [step for step in self.steps if step.required]
        self.required_total = len(required)
        self.required_done = sum(step.done for step in required)
        # Offene Pflichtschritte, dann Unbekanntes, dann Empfohlenes, dann Freiwilliges.
        self.open_steps = sorted(
            (step for step in self.steps if not step.done),
            key=lambda step: (not step.required, not step.unknown, not step.recommended),
        )
        self.done_steps = [step for step in self.steps if step.done]

    @property
    def complete(self) -> bool:
        return self.required_done == self.required_total


def _first_url(*names: str) -> str:
    """Erste Seite, die es in dieser Version gibt."""
    for name in names:
        try:
            return reverse(name)
        except NoReverseMatch:
            continue
    raise NoReverseMatch(names)


def _content_step(facts: Facts) -> Step:
    station = facts.station
    modules = (
        ("fleet_enabled", _("Fahrzeuge"), ("vehicles",), ("fleet_dashboard",)),
        ("mpg_enabled", _("Medizingeräte"), ("devices",), ("mpg_dashboard",)),
        ("warehouse_enabled", _("Lager"), ("items",), ("warehouse_dashboard",)),
        ("checklists_enabled", _("Checklisten"), ("checklists_filled",), ("administration_checklists", "checklists")),
        ("orga_enabled", _("Dienstanweisungen & Telefonbuch"), ("instructions", "contacts"), ("orga_dashboard",)),
        ("coffee_enabled", _("Kaffeekasse"), ("coffee_participants",), ("coffee_participants",)),
    )
    empty = tuple(
        (label, _first_url(*urls))
        for flag, label, counts, urls in modules
        if getattr(station, flag) and not any(facts.count(name) for name in counts)
    )
    settings_url = f"{reverse('station_settings')}#module"
    if not empty:
        text = _("Jeder eingeschaltete Bereich hat Inhalt.")
    else:
        text = _("Noch leer: %(names)s. Inhalt anlegen oder Modul ausschalten.") % {
            "names": ", ".join(label for label, _url in empty)
        }
    return Step(
        "content",
        _("Module und Inhalte"),
        text,
        empty[0][1] if empty else settings_url,
        done=not empty,
        links=(*empty, (_("Module ein- oder ausschalten"), settings_url)) if empty else (),
    )


def setup_steps(facts: Facts) -> list[Step]:
    from .mfa import mfa_enabled, mfa_required

    station = facts.station
    steps = [
        Step(
            "station",
            _("Wachendaten"),
            _("Anschrift der Wache eintragen. Bundesland für Feiertage: %(state)s – stimmt das?")
            % {"state": station.get_holiday_state_display()},
            f"{reverse('station_settings')}#wache",
            done=has_address(station),
        ),
        _content_step(facts),
        Step(
            "people",
            _("Konten"),
            _("Mindestens zwei persönliche Konten, damit die Wache nicht an einer Person hängt."),
            reverse("team"),
            done=facts.count("people") >= 2,
        ),
    ]
    if mfa_enabled():
        missing = facts.count("admins_without_mfa")
        own_first = bool(missing) and facts.own_mfa_missing
        steps.append(
            Step(
                "mfa",
                _("Zweiter Faktor"),
                ngettext(
                    "%(count)s Master-Admin ohne zweiten Faktor.",
                    "%(count)s Master-Admins ohne zweiten Faktor.",
                    missing,
                )
                % {"count": missing}
                + " "
                + _("Jede Person richtet ihn selbst unter „Mein Konto“ ein.")
                if missing
                else _("Alle Master-Admins melden sich mit zweitem Faktor an."),
                reverse("mfa_setup") if own_first else reverse("team"),
                done=not missing,
                # Freiwillig, solange der Betreiber keine Pflicht festlegt.
                required=mfa_required(station),
                recommended=True,
            )
        )
    legal_text = _legal_text(facts)
    if not _has_dpo(facts):
        legal_text += " " + _("Hinweis: Es ist kein Datenschutzbeauftragter veröffentlicht.")
    health = facts.health
    monitored = health.available and not health.is_stale()
    steps += [
        Step(
            "email",
            _("E-Mail-Versand"),
            _("Nötig für das Zurücksetzen von Passwörtern."),
            f"{reverse('integrations')}#int-email",
            done=facts.email_on,
        ),
        Step(
            "legal",
            _("Impressum und Datenschutz"),
            legal_text,
            reverse("legal_settings"),
            done=legal_complete(facts),
        ),
        Step(
            "backup",
            _("Sicherung"),
            _("Der Server sichert die Daten.")
            if monitored
            else _("Prüfe auf dem Server mit staffeta status, ob Sicherungen laufen."),
            f"{reverse('system_status')}#betrieb",
            done=monitored and health.backup_newest_at is not None,
            required=monitored,
            unknown=not monitored,
        ),
        Step(
            "second_admin",
            _("Zweiter Master-Admin"),
            _("Damit jemand helfen kann, wenn du deinen Zugang verlierst."),
            reverse("team"),
            done=facts.count("admins") >= 2,
            required=False,
        ),
    ]
    if _terminal_enabled():
        steps += [
            Step(
                "terminal_code",
                _("Wachen-Code"),
                _("Vierstelliger Code, der das Wachenterminal entsperrt."),
                reverse("terminal_admin"),
                done=bool(facts.count("terminal_codes")),
                required=False,
            ),
            Step(
                "terminal",
                _("Wachenterminal"),
                _("Touch-Gerät der Wache registrieren und einmal öffnen."),
                reverse("terminal_admin"),
                done=bool(facts.count("terminals_used")),
                required=False,
            ),
        ]
    if station.display_enabled:
        steps.append(
            Step(
                "display",
                _("Wachen-Display"),
                _("Display-Link anlegen und auf dem Bildschirm öffnen."),
                reverse("display_tokens"),
                done=bool(facts.count("displays_used")),
                required=False,
            )
        )
    steps.append(
        Step(
            "app",
            _("App verbinden"),
            _("Mindestens ein Handy ist mit der App verbunden."),
            reverse("api_tokens_manage"),
            done=bool(facts.count("app_tokens")),
            required=False,
        )
    )
    return steps


def _legal_text(facts: Facts) -> str:
    """Nennt genau die fehlenden Angaben: Das Formular lässt sich auch lückenhaft speichern."""
    profile = facts.profile
    missing = [
        label
        for value, label in (
            (profile and profile.operator_name, _("Anbieter")),
            (profile and profile.city, _("Ort des Anbieters")),
            (profile and profile.privacy_contact, _("E-Mail für Datenschutzfragen")),
        )
        if not value
    ]
    if not missing:
        return _("Anbieter und Kontakt für Datenschutzfragen sind eingetragen.")
    return _("Noch einzutragen: %(names)s.") % {"names": ", ".join(missing)}


def _has_dpo(facts: Facts) -> bool:
    from .privacy_models import DataProtectionOfficer

    return DataProtectionOfficer.objects.filter(
        station=facts.station, is_active=True, publish_in_privacy_notice=True
    ).exists()
