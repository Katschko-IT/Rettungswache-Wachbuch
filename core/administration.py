"""Bereich „Verwaltung“: Register der Rechte und Einträge.

Zwei Begriffe: ``Right`` (wer darf etwas) und ``Entry`` (Zeile auf der Seite
Verwaltung). Beide beschreiben nur, was die Zielseiten heute schon prüfen; das
Register erteilt kein Recht. ``core/test_administration_rights.py`` ruft jede
Zielseite mit jeder Rolle und Funktion auf und vergleicht die Antwort.

Dieses Modul stellt keine Datenbankabfrage. Es wird für die Leiste auf jeder
Seite gebraucht (``has_administration``). Zustände: core/administration_state.py.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from django.conf import settings
from django.urls import NoReverseMatch, URLPattern, URLResolver, get_resolver, reverse
from django.utils.translation import gettext_lazy as _

from .models import Membership

Role = Membership.Role
Rule = Callable[[Membership], bool]

ADMIN = (Role.ADMIN,)
LEADS = (Role.SHIFT_LEAD, Role.ADMIN)
ROLE_ORDER = (Role.MEMBER, Role.SHIFT_LEAD, Role.CASHIER, Role.ADMIN, Role.AUDITOR)

# Funktion → Modul der Wache, in dem sie wirkt.
FUNCTION_MODULES = {
    "is_mpg_lead": "mpg_enabled",
    "is_hygiene_lead": "fleet_enabled",
    "is_material_lead": "warehouse_enabled",
    "is_fleet_lead": "fleet_enabled",
    "is_safety_lead": "safety_enabled",
}


# --- Wer darf ------------------------------------------------------------------


@lru_cache(maxsize=1)
def _views_by_name() -> dict[str, Any]:
    views: dict[str, Any] = {}

    def walk(patterns: Iterable[Any]) -> None:
        for pattern in patterns:
            if isinstance(pattern, URLResolver):
                # Namensräume (Django-Admin) gehören nicht ins Register.
                if not pattern.namespace:
                    walk(pattern.url_patterns)
            elif isinstance(pattern, URLPattern) and pattern.name:
                views.setdefault(pattern.name, pattern.callback)

    walk(get_resolver().url_patterns)
    return views


def from_view(url_name: str) -> Rule:
    """Rollen, die ``membership_required`` an der Zielseite zulässt."""

    def rule(membership: Membership) -> bool:
        roles = _views_by_name()[url_name].allowed_roles
        return roles is None or membership.role in roles

    return rule


def from_rule(func: Rule) -> Rule:
    """Dieselbe Prüffunktion, die auch die Zielseite aufruft."""
    return func


def declared(*roles: str) -> Rule:
    """Prüfung steht in der Ansicht selbst. Der Wahrheitstest muss sie nachstellen."""
    allowed = frozenset(roles)

    def rule(membership: Membership) -> bool:
        return membership.role in allowed

    return rule


def _confirm_disinfection(membership: Membership) -> bool:
    from .disinfection_plan import can_confirm_disinfection

    return membership.role != Role.AUDITOR and can_confirm_disinfection(membership)


def _manage_safety(membership: Membership) -> bool:
    from safety.services import can_manage

    return can_manage(membership)


@dataclass(frozen=True)
class Right:
    key: str
    area: str
    label: Any
    allows: Rule
    url_name: str
    module: str = ""
    # Nachweis im Wahrheitstest: "get" (Seite öffnet sich), "post" (kein 403)
    # oder "effect" (die Handlung wirkt in der Datenbank).
    probe: str = "get"
    # Objekt der eigenen Wache, das die Adresse braucht.
    target: str = ""


AREAS = (
    ("daily", _("Übergaben, Neuigkeiten und Kalender")),
    ("tasks", _("Aufgaben und Checklisten")),
    ("defects", _("Mängel, Geräte & Schlüssel")),
    ("fleet", _("Fahrzeuge")),
    ("mpg", _("Medizingeräte")),
    ("warehouse", _("Lager")),
    ("orga", _("Dienstanweisungen, Telefonbuch und Unterweisungen")),
    ("coffee", _("Kaffeekasse")),
    ("station", _("Wache, Konten und System")),
)


RIGHTS = (
    Right("handover_create", "daily", _("Übergaben schreiben"), from_view("handover_create"), "handover_create"),
    Right(
        "handover_edit",
        "daily",
        _("Übergaben anderer bearbeiten"),
        from_view("handover_edit"),
        "handover_edit",
        target="handover",
    ),
    Right(
        "handover_status",
        "daily",
        _("Status einer Übergabe ändern"),
        from_view("handover_status"),
        "handover_status",
        probe="post",
        target="handover",
    ),
    Right("news_create", "daily", _("Neuigkeiten schreiben"), declared(*LEADS), "news_create"),
    Right("wiki_create", "daily", _("Wiki-Seiten schreiben"), from_view("wiki_create"), "wiki_create"),
    Right(
        "pinboard_create",
        "daily",
        _("Aushänge an die Pinnwand hängen"),
        from_view("pinboard_create"),
        "pinboard_create",
        "pinboard_enabled",
    ),
    Right(
        "pinboard_pin",
        "daily",
        _("Aushänge oben anpinnen"),
        from_view("pinboard_pin"),
        "pinboard_pin",
        "pinboard_enabled",
        probe="post",
        target="note",
    ),
    Right(
        "chat_hide",
        "daily",
        _("Nachrichten im Wachenchat ausblenden"),
        from_view("chat_hide"),
        "chat_hide",
        "chat_enabled",
        probe="post",
        target="chat_message",
    ),
    Right(
        "chat_reports",
        "daily",
        _("Gemeldete Chatnachrichten lesen"),
        from_view("administration_chat_reports"),
        "administration_chat_reports",
        "chat_enabled",
    ),
    Right(
        "calendar_create",
        "daily",
        _("Termine eintragen"),
        from_view("calendar_create"),
        "calendar_create",
        "calendar_enabled",
    ),
    Right(
        "calendar_feed",
        "daily",
        _("Kalender-Abos anlegen und widerrufen"),
        from_view("calendar_feed_manage"),
        "calendar_feed_manage",
        "calendar_enabled",
    ),
    Right(
        "tasks_manage",
        "tasks",
        _("Tagesaufgaben einrichten"),
        from_view("tasks_manage"),
        "tasks_manage",
        "tasks_enabled",
    ),
    Right(
        "checklist_run",
        "tasks",
        _("Checklisten ausfüllen"),
        from_view("checklist_complete"),
        "checklist_complete",
        "checklists_enabled",
        probe="post",
        target="checklist",
    ),
    Right(
        "checklist_schedule",
        "tasks",
        _("Prüfintervalle festlegen"),
        declared(*LEADS),
        "checklist_schedules_web",
        "checklists_enabled",
        probe="effect",
    ),
    Right(
        "checklist_export",
        "tasks",
        _("Ausgefüllte Checklisten als Datei herunterladen"),
        declared(*LEADS),
        "checklist_runs_export",
        "checklists_enabled",
        target="checklist",
    ),
    Right(
        "checklist_edit",
        "tasks",
        _("Checklisten anlegen und ändern"),
        from_view("administration_checklists"),
        "administration_checklists",
        "checklists_enabled",
    ),
    Right("defect_create", "defects", _("Mangel melden"), from_view("defect_create_web"), "defect_create_web"),
    Right(
        "defect_close",
        "defects",
        _("Mangel schließen"),
        declared(*LEADS),
        "defect_detail_web",
        probe="effect",
        target="defect",
    ),
    Right(
        "equipment_create",
        "defects",
        _("Geräte & Schlüssel anlegen"),
        declared(*LEADS),
        "assets_inventory_web",
        probe="effect",
    ),
    Right(
        "vehicle_takeover",
        "fleet",
        _("Fahrzeug übernehmen"),
        from_view("fleet_vehicle_handover_create"),
        "fleet_vehicle_handover_create",
        "fleet_enabled",
        probe="post",
        target="vehicle",
    ),
    Right(
        "vehicle_condition",
        "fleet",
        _("Fahrzeugzustand ändern"),
        from_view("fleet_vehicle_status_change"),
        "fleet_vehicle_status_change",
        "fleet_enabled",
        probe="post",
        target="vehicle",
    ),
    Right(
        "vehicle_create",
        "fleet",
        _("Fahrzeuge anlegen und bearbeiten"),
        declared(*LEADS),
        "fleet_vehicle_create",
        "fleet_enabled",
    ),
    Right(
        "vehicle_retire",
        "fleet",
        _("Fahrzeuge außer Betrieb nehmen"),
        declared(*LEADS),
        "fleet_vehicle_retire",
        "fleet_enabled",
        probe="effect",
        target="vehicle",
    ),
    Right(
        "disinfection_plan",
        "fleet",
        _("Desinfektionsplan ändern und bestätigen"),
        from_rule(_confirm_disinfection),
        "fleet_disinfection_levels_manage",
        "fleet_enabled",
    ),
    Right(
        "disinfectant_edit",
        "fleet",
        _("Desinfektionsmittel anlegen und ändern"),
        from_view("administration_disinfectants"),
        "administration_disinfectants",
        "fleet_enabled",
    ),
    Right(
        "device_check",
        "mpg",
        _("Funktionskontrolle eintragen"),
        from_view("mpg_routine_check"),
        "mpg_routine_check",
        "mpg_enabled",
        probe="post",
        target="device",
    ),
    Right(
        "device_create",
        "mpg",
        _("Medizingeräte anlegen und bearbeiten"),
        declared(*LEADS),
        "mpg_device_create",
        "mpg_enabled",
    ),
    Right(
        "device_release",
        "mpg",
        _("Gesperrtes Medizingerät freigeben"),
        declared(*LEADS),
        "mpg_device_release",
        "mpg_enabled",
        probe="effect",
        target="device",
    ),
    Right(
        "device_retire",
        "mpg",
        _("Medizingeräte außer Betrieb nehmen"),
        declared(*LEADS),
        "mpg_device_retire",
        "mpg_enabled",
        probe="effect",
        target="device",
    ),
    Right(
        "stock_receive",
        "warehouse",
        _("Wareneingang buchen"),
        from_view("warehouse_batch_create"),
        "warehouse_batch_create",
        "warehouse_enabled",
        probe="post",
        target="item",
    ),
    Right(
        "batch_recall",
        "warehouse",
        _("Charge nach Rückruf sperren"),
        from_view("warehouse_batch_recall"),
        "warehouse_batch_recall",
        "warehouse_enabled",
    ),
    Right(
        "item_create",
        "warehouse",
        _("Artikel anlegen und bearbeiten"),
        declared(*LEADS),
        "warehouse_item_create",
        "warehouse_enabled",
    ),
    Right(
        "location_edit",
        "warehouse",
        _("Lagerorte anlegen und ändern"),
        from_view("administration_locations"),
        "administration_locations",
        "warehouse_enabled",
    ),
    Right(
        "instruction_create",
        "orga",
        _("Dienstanweisungen anlegen und ändern"),
        declared(*LEADS),
        "sop_create",
        "orga_enabled",
    ),
    Right(
        "contact_create",
        "orga",
        _("Telefonbuch pflegen"),
        declared(*LEADS),
        "contact_create",
        "orga_enabled",
        probe="effect",
    ),
    Right(
        "safety_manage",
        "orga",
        _("Unterweisungen anlegen und auswerten"),
        from_rule(_manage_safety),
        "safety_form_create",
        "safety_enabled",
    ),
    Right(
        "coffee_purchase",
        "coffee",
        _("Einkauf für die Kaffeekasse eintragen"),
        from_view("coffee_purchase"),
        "coffee_purchase",
        "coffee_enabled",
    ),
    Right(
        "coffee_book",
        "coffee",
        _("Kasse führen, buchen und zählen"),
        from_view("coffee_movement"),
        "coffee_movement",
        "coffee_enabled",
    ),
    Right(
        "coffee_settings",
        "coffee",
        _("Beitrag und Teilnehmende festlegen"),
        from_view("coffee_settings"),
        "coffee_settings",
        "coffee_enabled",
    ),
    Right("paper", "station", _("Papier-Rückfall drucken"), from_view("paper_hub"), "paper_hub"),
    Right("team", "station", _("Konten, Rollen und Funktionen vergeben"), from_view("team"), "team"),
    Right(
        "member_edit",
        "station",
        _("Zugang sperren und zweiten Faktor zurücksetzen"),
        from_view("membership_update"),
        "membership_update",
        target="membership",
    ),
    Right(
        "station_settings",
        "station",
        _("Wachendaten und Module ändern"),
        from_view("station_settings"),
        "station_settings",
    ),
    Right(
        "terminal",
        "station",
        _("Wachenterminal und Wachen-Code einrichten"),
        from_view("terminal_admin"),
        "terminal_admin",
    ),
    Right(
        "display_links",
        "station",
        _("Display-Links anlegen und widerrufen"),
        from_view("display_tokens"),
        "display_tokens",
    ),
    Right(
        "import",
        "station",
        _("Stammdaten importieren"),
        from_view("masterdata_import"),
        "masterdata_import",
    ),
    Right(
        "server_settings",
        "station",
        _("Impressum und E-Mail-Versand für den ganzen Server ändern"),
        from_view("integrations"),
        "integrations",
    ),
    Right("audit", "station", _("Audit und Prüfbericht lesen"), from_view("audit_log"), "audit_log"),
    Right(
        "system",
        "station",
        _("Systemstatus und Fehlerereignisse ansehen"),
        from_view("error_events"),
        "error_events",
    ),
)
RIGHT_BY_KEY = {right.key: right for right in RIGHTS}


def person(role: str, function: str = "") -> Membership:
    """Ungespeicherte Mitgliedschaft, mit der das Register Regeln befragt."""
    membership = Membership(role=role, is_active=True)
    if function:
        setattr(membership, function, True)
    return membership


def rights_of(role: str, function: str = "") -> list[Right]:
    subject = person(role, function)
    return [right for right in RIGHTS if right.allows(subject)]


def gained_by_role(role: str) -> list[Right]:
    """Was die Rolle über „Mitglied“ hinaus darf."""
    base = person(Role.MEMBER)
    subject = person(role)
    return [right for right in RIGHTS if right.allows(subject) and not right.allows(base)]


def gained_by_function(function: str) -> list[Right]:
    base = person(Role.MEMBER)
    subject = person(Role.MEMBER, function)
    return [right for right in RIGHTS if right.allows(subject) and not right.allows(base)]


def holders(right: Right) -> list[Any]:
    """Wer das Recht hat, in Worten: Rollen, dann Funktionen."""
    roles = [role for role in ROLE_ORDER if right.allows(person(role))]
    if set(roles) == set(ROLE_ORDER) - {Role.AUDITOR}:
        return [_("Alle Rollen außer Auditor")]
    names: list[Any] = [role.label for role in roles]
    for _code, field, label in Membership.FUNCTIONS:
        if not right.allows(person(Role.MEMBER)) and right.allows(person(Role.MEMBER, field)):
            names.append(_("Funktion %(name)s") % {"name": label})
    return names


# --- Einträge der Seite ----------------------------------------------------------


def _terminal_on() -> bool:
    from .terminal import terminal_enabled

    return terminal_enabled()


def _mfa_on() -> bool:
    from .mfa import mfa_enabled

    return mfa_enabled()


def _push_on() -> bool:
    from .crew_notifications import push_relay_enabled
    from .push import web_push_enabled

    return web_push_enabled() or push_relay_enabled()


def _reads_feedback(request) -> bool:
    from .feedback import can_read_feedback

    return can_read_feedback(request)


def _is_staff(request) -> bool:
    return bool(request.user.is_staff)


@dataclass(frozen=True)
class Entry:
    key: str
    group: str
    title: Any
    text: Any
    url_name: str
    roles: tuple[str, ...] = ()
    # Funktionen, die den Eintrag zusätzlich sehen (nur bei eingeschaltetem Modul).
    functions: tuple[str, ...] = ()
    modules: tuple[str, ...] = ()
    fragment: str = ""
    server_wide: bool = False
    # False: In der öffentlichen Demo gesperrt (core/demo_sandbox.py, BLOCKED_URL_NAMES)
    # oder nur eine Auskunft über den Server.
    demo: bool = True
    # Schalter in der .env; aus heißt: Zeile ohne Link.
    switch: Callable[[], bool] | None = None
    # Weitere Bedingung der Zielseite, die nur mit der Anfrage prüfbar ist.
    condition: Callable[[Any], bool] | None = None
    # Nur Anzeige: Eingestellt wird das auf dem Server.
    status_only: bool = False

    def visible_to(self, membership: Membership) -> bool:
        station = membership.station
        if not all(getattr(station, module, False) for module in self.modules):
            return False
        if membership.role == Role.AUDITOR:
            return False
        return membership.role in self.roles or any(field in self.functions for field in active_functions(membership))

    @property
    def url(self) -> str:
        """Adresse oder leer, wenn es die Seite in dieser Version nicht gibt."""
        try:
            address = reverse(self.url_name)
        except NoReverseMatch:
            return ""
        return f"{address}#{self.fragment}" if self.fragment else address


GROUPS = (
    ("station", _("Wache und Module")),
    ("people", _("Personen und Rollen")),
    ("content", _("Stammdaten und Inhalte")),
    ("devices", _("Wachenterminal, Display und App")),
    ("messages", _("Benachrichtigungen und E-Mail")),
    ("legal", _("Datenschutz und Rechtliches")),
    ("backup", _("Daten und Sicherung")),
    ("system", _("System")),
)

ENTRIES = (
    # 1 Wache und Module
    Entry(
        "station_data",
        "station",
        _("Wachendaten"),
        _("Name, Anschrift, Bundesland und Zeitzone der Wache."),
        "station_settings",
        ADMIN,
        fragment="wache",
    ),
    Entry(
        "modules",
        "station",
        _("Module"),
        _("Welche Bereiche die Wache nutzt."),
        "station_settings",
        ADMIN,
        fragment="module",
    ),
    Entry(
        "agreements",
        "station",
        _("Pflichten und Vereinbarungen"),
        _(
            "Einweisungspflicht, Bilder im Chat und Anzeige von Namen; teils nur nach Vereinbarung mit der "
            "Beschäftigtenvertretung."
        ),
        "station_settings",
        ADMIN,
        fragment="regeln",
    ),
    Entry(
        "surroundings",
        "station",
        _("Wetter, Verkehr und Müllkalender"),
        _("Zusatzdaten für Kalender und Wachen-Display."),
        "station_settings",
        ADMIN,
        fragment="umgebung",
    ),
    Entry(
        "presentation",
        "station",
        _("Darstellung & Leiste"),
        _("Welche Bereiche in der Leiste stehen und in welcher Reihenfolge."),
        "presentation_settings",
        ADMIN,
    ),
    # 2 Personen und Rollen
    Entry(
        "team",
        "people",
        _("Team & Rollen"),
        _("Konten freigeben, Rolle und Funktionen vergeben, Zugang sperren."),
        "team",
        ADMIN,
    ),
    Entry(
        "user_create",
        "people",
        _("Benutzer anlegen"),
        _("Ein Konto mit Startpasswort anlegen."),
        "team_user_create",
        ADMIN,
    ),
    Entry(
        "invites",
        "people",
        _("Einladungen"),
        _("Einmal-Links, mit denen neue Personen ihr Passwort selbst setzen."),
        "team_invites",
        ADMIN,
    ),
    Entry(
        "mfa",
        "people",
        _("Zwei-Faktor-Pflicht"),
        _("Legt fest, ob alle Konten einen zweiten Faktor brauchen."),
        "legal_settings",
        ADMIN,
        fragment="id_mfa_required",
        server_wide=True,
        demo=False,
        switch=_mfa_on,
    ),
    Entry(
        "roles",
        "people",
        _("Wer darf was"),
        _("Rechte der Rollen und Funktionen im Überblick."),
        "administration_roles",
        ADMIN,
    ),
    # 3 Stammdaten und Inhalte
    Entry(
        "vehicles",
        "content",
        _("Fahrzeuge"),
        _("Fahrzeuge der Wache mit Fristen und Zustand."),
        "fleet_dashboard",
        LEADS,
        ("is_fleet_lead",),
        ("fleet_enabled",),
    ),
    Entry(
        "disinfection_plan",
        "content",
        _("Desinfektionsplan"),
        _("Stufen, Einwirkzeit und Freigabe nach einer Desinfektion."),
        "fleet_disinfection_levels_manage",
        LEADS,
        ("is_hygiene_lead",),
        ("fleet_enabled",),
    ),
    Entry(
        "disinfectants",
        "content",
        _("Desinfektionsmittel"),
        _("Mittel der Wache mit Wirkspektrum und Einwirkzeit."),
        "administration_disinfectants",
        ADMIN,
        modules=("fleet_enabled",),
    ),
    Entry(
        "medical_devices",
        "content",
        _("Medizingeräte"),
        _("Gerätebuch, Prüffristen und Einweisungen."),
        "mpg_dashboard",
        LEADS,
        ("is_mpg_lead",),
        ("mpg_enabled",),
    ),
    Entry(
        "items",
        "content",
        _("Artikel"),
        _("Artikel im Lager mit Mindestbestand und Chargen."),
        "warehouse_dashboard",
        LEADS,
        ("is_material_lead",),
        ("warehouse_enabled",),
    ),
    Entry(
        "locations",
        "content",
        _("Lagerorte"),
        _("Räume, Schränke und Fahrzeuge, in denen Material liegt."),
        "administration_locations",
        ADMIN,
        modules=("warehouse_enabled",),
    ),
    Entry(
        "checklists",
        "content",
        _("Checklisten"),
        _("Vorlagen mit Prüfpunkten, Messwerten und Grenzen."),
        "administration_checklists",
        ADMIN,
        modules=("checklists_enabled",),
    ),
    Entry(
        "schedules",
        "content",
        _("Prüfintervalle"),
        _("Wie oft eine Checkliste fällig ist."),
        "checklist_schedules_web",
        LEADS,
        modules=("checklists_enabled",),
    ),
    Entry(
        "tasks",
        "content",
        _("Tagesaufgaben"),
        _("Tägliche Routine, Wochentage und zusätzliche Aufgaben."),
        "tasks_manage",
        LEADS,
        modules=("tasks_enabled",),
    ),
    Entry(
        "instructions",
        "content",
        _("Dienstanweisungen & Telefonbuch"),
        _("Dokumente mit Lesebestätigung und wichtige Rufnummern."),
        "orga_dashboard",
        LEADS,
        modules=("orga_enabled",),
    ),
    Entry(
        "trainings",
        "content",
        _("Unterweisungen"),
        _("Unterweisungen anlegen, Termine festhalten und den Stand sehen."),
        "safety_trainings",
        LEADS,
        ("is_safety_lead",),
        ("safety_enabled", "safety_trainings_enabled"),
    ),
    Entry(
        "equipment",
        "content",
        _("Geräte & Schlüssel"),
        _("Geräte, Schlüssel und Poolmaterial mit Ausgabe und Rückgabe."),
        "assets_inventory_web",
        LEADS,
    ),
    Entry(
        "news",
        "content",
        _("Neuigkeit schreiben"),
        _("Eine Mitteilung für alle, auf Wunsch mit Lesebestätigung."),
        "news_create",
        LEADS,
    ),
    Entry(
        "wiki",
        "content",
        _("Wiki-Seite anlegen"),
        _("Anleitungen und Wissen der Wache."),
        "wiki_create",
        ADMIN,
    ),
    Entry(
        "coffee_settings",
        "content",
        _("Kaffeekasse: Einstellungen"),
        _("Monatsbeitrag, Zahlungswege und Erinnerungen."),
        "coffee_settings",
        (Role.CASHIER, Role.ADMIN),
        modules=("coffee_enabled",),
    ),
    Entry(
        "coffee_participants",
        "content",
        _("Kaffeekasse: Teilnehmende"),
        _("Wer den Monatsbeitrag zahlt und ab wann."),
        "coffee_participants",
        (Role.CASHIER, Role.ADMIN),
        modules=("coffee_enabled",),
    ),
    Entry(
        "coffee_book",
        "content",
        _("Kaffeekasse: Mappe"),
        _("Offene Beiträge ansehen und Zahlungen eintragen."),
        "coffee_book",
        (Role.CASHIER,),
        modules=("coffee_enabled",),
    ),
    Entry(
        "coffee_count",
        "content",
        _("Kaffeekasse: Kassensturz"),
        _("Bargeld zählen und mit dem Kassenbestand vergleichen."),
        "coffee_count",
        (Role.CASHIER,),
        modules=("coffee_enabled",),
    ),
    Entry(
        "import",
        "content",
        _("Stammdaten importieren"),
        _("Lagerorte, Artikel, Bestand, Medizingeräte und Fahrzeuge aus einer CSV-Datei übernehmen."),
        "masterdata_import",
        ADMIN,
    ),
    Entry(
        "chat_reports",
        "content",
        _("Gemeldete Chatnachrichten"),
        _("Nachrichten, die jemand aus dem Chat an euch gemeldet hat."),
        "administration_chat_reports",
        ADMIN,
        modules=("chat_enabled",),
    ),
    # 4 Wachenterminal, Display und App
    Entry(
        "terminal",
        "devices",
        _("Wachenterminal"),
        _("Touch-Gerät der Wache registrieren und den Wachen-Code festlegen."),
        "terminal_admin",
        ADMIN,
        demo=False,
        switch=_terminal_on,
    ),
    Entry(
        "display_links",
        "devices",
        _("Display-Links"),
        _("Zugang und Inhalt der Wachen-Displays."),
        "display_tokens",
        ADMIN,
        modules=("display_enabled",),
    ),
    Entry(
        "app",
        "devices",
        _("App verbinden"),
        _("Das eigene Handy mit der App verbinden. Jede Person macht das im eigenen Konto."),
        "api_tokens_manage",
        ADMIN,
        demo=False,
    ),
    Entry(
        "calendar_feeds",
        "devices",
        _("Kalender-Abo"),
        _("Den Wachenkalender in einem anderen Kalender anzeigen."),
        "calendar_feed_manage",
        LEADS,
        modules=("calendar_enabled",),
        demo=False,
    ),
    # 5 Benachrichtigungen und E-Mail
    Entry(
        "email",
        "messages",
        _("E-Mail-Versand"),
        _("Nötig für das Zurücksetzen von Passwörtern und für Erinnerungen per E-Mail."),
        "integrations",
        ADMIN,
        fragment="int-email",
        server_wide=True,
    ),
    Entry(
        "health_recipients",
        "messages",
        _("Empfänger für Störungsmeldungen"),
        _("Wer eine E-Mail bekommt, wenn der Server eine Störung meldet."),
        "integrations",
        ADMIN,
        fragment="int-health",
        server_wide=True,
    ),
    Entry(
        "push",
        "messages",
        _("Push-Benachrichtigungen"),
        _("Ob Handy und PC Hinweise bekommen können. Jede Person schaltet sie im eigenen Konto ein."),
        "push_settings",
        ADMIN,
        server_wide=True,
        demo=False,
        switch=_push_on,
        status_only=True,
    ),
    Entry(
        "reminders",
        "messages",
        _("Eigene Erinnerungen"),
        _("An welche Fristen du selbst erinnert wirst."),
        "reminder_settings",
        LEADS,
        ("is_mpg_lead", "is_material_lead", "is_fleet_lead", "is_safety_lead"),
    ),
    # 6 Datenschutz und Rechtliches
    Entry(
        "legal",
        "legal",
        _("Impressum & Datenschutz"),
        _("Anbieter, Kontakt für Datenschutzfragen und Serverstandort."),
        "legal_settings",
        ADMIN,
        server_wide=True,
        demo=False,
    ),
    Entry("audit", "legal", _("Audit"), _("Wer wann was geändert hat."), "audit_log", ADMIN),
    Entry(
        "audit_report",
        "legal",
        _("Prüfbericht"),
        _("Nachweise eines Zeitraums zum Ausdrucken."),
        "audit_report",
        ADMIN,
    ),
    # 7 Daten und Sicherung
    Entry(
        "backup",
        "backup",
        _("Sicherung"),
        _("Wann der Server zuletzt gesichert hat."),
        "system_status",
        ADMIN,
        fragment="betrieb",
        server_wide=True,
        demo=False,
    ),
    Entry(
        "paper",
        "backup",
        _("Papier-Rückfall"),
        _("Leere Vordrucke und Listen für den Ausfall drucken."),
        "paper_hub",
        LEADS,
    ),
    # 8 System
    Entry(
        "system",
        "system",
        _("Systemstatus"),
        _("Version, Datenbank und Betrieb des Servers."),
        "system_status",
        ADMIN,
        server_wide=True,
    ),
    Entry(
        "errors",
        "system",
        _("Fehlerereignisse"),
        _("Technische Fehler dieser Wache, ohne Inhalte."),
        "error_events",
        ADMIN,
    ),
    Entry(
        "support",
        "system",
        _("Supportbericht"),
        _("Technische Angaben als Textdatei für die Fehlersuche herunterladen."),
        "support_export",
        ADMIN,
    ),
    Entry(
        "feedback",
        "system",
        _("Rückmeldungen"),
        _("Was über das Formular „Feedback“ eingegangen ist."),
        "feedback_inbox",
        ADMIN,
        server_wide=True,
        demo=False,
        condition=_reads_feedback,
    ),
    Entry(
        "django_admin",
        "system",
        _("Technische Verwaltung"),
        _("Nur für Serveradministratoren: direkter Zugriff auf die Datenbank."),
        "admin:index",
        ADMIN,
        server_wide=True,
        condition=_is_staff,
    ),
)
ENTRY_BY_KEY = {entry.key: entry for entry in ENTRIES}


def active_functions(membership: Membership) -> list[str]:
    """Funktionen der Person, deren Modul die Wache nutzt."""
    return [
        field
        for field, module in FUNCTION_MODULES.items()
        if getattr(membership, field, False) and getattr(membership.station, module, False)
    ]


def visible_entries(request) -> list[Entry]:
    """Einträge der angemeldeten Person, in der Reihenfolge des Registers."""
    membership = request.membership
    demo = getattr(request, "demo_sandbox", None) is not None
    return [
        entry
        for entry in ENTRIES
        if entry.visible_to(membership)
        and (entry.demo or not demo)
        and entry.url
        and (entry.condition is None or entry.condition(request))
    ]


def has_administration(membership: Membership | None) -> bool:
    """Zeigt die Leiste „Verwaltung“? Ohne Datenbankabfrage."""
    return membership is not None and any(entry.visible_to(membership) for entry in ENTRIES)


# Seiten, die nur zur Verwaltung gehören: Dort ist in der Leiste „Verwaltung“ markiert.
ADMINISTRATION_PAGES = frozenset(
    {
        "team",
        "team_user_create",
        "team_create",
        "team_invites",
        "team_invite_create",
        "membership_update",
        "membership_password_reset",
        "station_settings",
        "presentation_settings",
        "legal_settings",
        "integrations",
        "masterdata_import",
        "masterdata_import_run",
        "display_tokens",
        "display_token_configure",
        "display_token_create",
        "terminal_admin",
        "feedback_inbox",
        "system_status",
        "error_events",
        "audit_log",
        "audit_report",
    }
)


def is_administration_page(url_name: str) -> bool:
    return url_name.startswith("administration") or url_name in ADMINISTRATION_PAGES


def mfa_fixed_on_server() -> bool:
    return bool(getattr(settings, "MFA_REQUIRED", False))
