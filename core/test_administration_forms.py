"""Verwaltung: Formulare für Checklisten, Lagerorte, Desinfektionsmittel und die Einstellungen der Wache."""

from __future__ import annotations

import json

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from core.checklists_service import finalize_run, save_draft, validate_results
from core.display_models import DisplayToken
from core.fleet_models import DisinfectantMaster
from core.forms import StationSettingsForm
from core.models import (
    AuditEvent,
    CalendarFeedToken,
    Checklist,
    ChecklistCompletion,
    ChecklistDraft,
    ChecklistItem,
    Membership,
    RegistrationRequest,
    Station,
)
from core.navigation import CATALOG
from core.test_administration_rights import FUNCTIONS, MODULES_ON
from core.warehouse_models import StorageLocation

Role = Membership.Role
LISTS = {
    "administration_checklists": "checklists_enabled",
    "administration_locations": "warehouse_enabled",
    "administration_disinfectants": "fleet_enabled",
}
CREATE = {
    "administration_checklist_create": "checklists_enabled",
    "administration_location_create": "warehouse_enabled",
    "administration_disinfectant_create": "fleet_enabled",
}
SECRET = "Freitext-geheim-4711"


class FormsTestCase(TestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.station = Station.objects.create(name="RW Nord", slug="rw-nord", **MODULES_ON)
        self.other = Station.objects.create(name="RW Süd", slug="rw-sued", **MODULES_ON)
        self.admin = User.objects.create_user("leitung", password="x-test-pass-123")
        self.membership = Membership.objects.create(user=self.admin, station=self.station, role=Role.ADMIN)
        self.client.force_login(self.admin)

    def last_audit(self, action):
        event = AuditEvent.objects.filter(action=action).order_by("-pk").first()
        self.assertIsNotNone(event, f"Kein Audit-Eintrag {action}")
        self.assertEqual(event.station, self.station)
        self.assertNotIn(SECRET, json.dumps(event.metadata, ensure_ascii=False))
        return event

    def item(self, index, text="", pk="", **values):
        row = {"id": pk, "text": text, "position": "", "measurement_unit": "", "min_value": "", "max_value": ""}
        row |= values
        row.setdefault("is_required", "on")
        return {f"items-{index}-{name}": value for name, value in row.items() if value is not None}

    def payload(self, *items, initial=0, **values):
        data = {"title": "Tagescheck", "description": "", "is_active": "on"} | values
        data |= {"items-TOTAL_FORMS": str(len(items)), "items-INITIAL_FORMS": str(initial)}
        for item in items:
            data |= item
        return data


class AccessTests(FormsTestCase):
    def urls(self):
        checklist = Checklist.objects.create(station=self.station, title="A")
        location = StorageLocation.objects.create(station=self.station, name="Lager", slug="lager")
        agent = DisinfectantMaster.objects.create(station=self.station, name="Mittel")
        return [
            *(reverse(name) for name in (*LISTS, *CREATE)),
            reverse("administration_checklist_edit", args=[checklist.pk]),
            reverse("administration_location_edit", args=[location.pk]),
            reverse("administration_disinfectant_edit", args=[agent.pk]),
        ]

    def test_only_the_master_admin_opens_the_forms(self):
        urls = self.urls()
        for role in Role.values:
            for function in ("", *FUNCTIONS) if role in (Role.MEMBER, Role.AUDITOR) else ("",):
                Membership.objects.filter(pk=self.membership.pk).update(
                    role=role, **{field: field == function for field in FUNCTIONS}
                )
                expected = 200 if role == Role.ADMIN else 403
                for url in urls:
                    with self.subTest(role=role, function=function, url=url):
                        self.assertEqual(self.client.get(url).status_code, expected)
                        if role != Role.ADMIN and url not in urls[:3]:
                            self.assertEqual(self.client.post(url, {"name": "X", "title": "X"}).status_code, 403)
        self.client.logout()
        for url in urls:
            self.assertIn(reverse("login"), self.client.get(url)["Location"])

    def test_module_off_means_not_found_and_reading_changes_nothing(self):
        urls = self.urls()
        before = AuditEvent.objects.count()
        for url in urls:
            self.client.get(url)
        self.assertEqual(AuditEvent.objects.count(), before)
        self.assertEqual(StorageLocation.objects.count(), 1)
        self.assertEqual(DisinfectantMaster.objects.count(), 1)
        Station.objects.filter(pk=self.station.pk).update(**dict.fromkeys(set(LISTS.values()), False))
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_nothing_can_be_deleted_by_address(self):
        for name in ("checklist", "location", "disinfectant"):
            with self.assertRaises(NoReverseMatch):
                reverse(f"administration_{name}_delete", args=[1])

    def test_objects_of_another_station(self):
        checklist = Checklist.objects.create(station=self.other, title=SECRET)
        location = StorageLocation.objects.create(station=self.other, name=SECRET, slug="fremd")
        agent = DisinfectantMaster.objects.create(station=self.other, name=SECRET)
        for name, obj in (("checklist", checklist), ("location", location), ("disinfectant", agent)):
            url = reverse(f"administration_{name}_edit", args=[obj.pk])
            self.assertEqual(self.client.get(url).status_code, 404)
            self.assertEqual(self.client.post(url, {"name": "X", "title": "X"}).status_code, 404)
        for name in (*LISTS, "administration_location_create"):
            self.assertNotContains(self.client.get(reverse(name)), SECRET)
        response = self.client.post(
            reverse("administration_location_create"), {"name": "Fach", "kind": "other", "parent": location.pk}
        )
        self.assertIn("parent", response.context["form"].errors)
        self.assertFalse(StorageLocation.objects.filter(station=self.station).exists())


class ChecklistTests(FormsTestCase):
    def create(self):
        checklist = Checklist.objects.create(station=self.station, title="Tagescheck")
        first = ChecklistItem.objects.create(checklist=checklist, text="Licht", position=10)
        second = ChecklistItem.objects.create(
            checklist=checklist, text="Kühlschrank", position=20, measurement_unit="°C", min_value=2, max_value=8
        )
        return checklist, first, second

    def edit(self, checklist, data):
        return self.client.post(reverse("administration_checklist_edit", args=[checklist.pk]), data)

    def test_create_with_items_in_the_given_order(self):
        response = self.client.post(
            reverse("administration_checklist_create"),
            self.payload(
                self.item(0, "Ohne Zahl"),
                self.item(1, "Temperatur", position="5", measurement_unit="°C", min_value="2,5", max_value="8"),
                self.item(2, "Freiwillig", position="3", is_required=None),
                self.item(3),
                description=SECRET,
            ),
            follow=True,
        )
        self.assertContains(response, "Checkliste gespeichert.")
        checklist = Checklist.objects.get()
        self.assertEqual(checklist.station, self.station)
        items = list(checklist.items.all())
        self.assertEqual([item.text for item in items], ["Freiwillig", "Temperatur", "Ohne Zahl"])
        self.assertEqual([item.position for item in items], [10, 20, 30])
        self.assertEqual((str(items[1].min_value), items[0].is_required), ("2.50", False))
        event = self.last_audit("checklist.template_created")
        self.assertEqual(event.metadata["items_added"], 3)
        self.assertContains(self.client.get(reverse("audit_log")), "Checklisten-Vorlage angelegt")

    def test_limits_are_checked_and_nothing_is_saved(self):
        for low, high, ok in (("8", "2", False), ("0", "0", True), ("abc", "", False), ("1000000", "", False)):
            with self.subTest(low=low, high=high):
                Checklist.objects.all().delete()
                response = self.client.post(
                    reverse("administration_checklist_create"),
                    self.payload(self.item(0, "Druck", min_value=low, max_value=high)),
                )
                self.assertEqual(Checklist.objects.count(), int(ok))
                self.assertEqual(response.status_code, 302 if ok else 200)
                if not ok:
                    self.assertContains(response, "error-summary")

    def test_more_rows_keep_the_input_and_save_nothing(self):
        data = self.payload(self.item(0, "Licht"), title="", action="more")
        response = self.client.post(reverse("administration_checklist_create"), data)
        self.assertEqual(len(response.context["formset"].forms), 4)
        self.assertContains(response, 'value="Licht"')
        self.assertNotContains(response, "field-error")
        self.assertFalse(Checklist.objects.exists())
        self.assertTrue(all(row["is_required"].value() for row in response.context["formset"]))
        data["items-TOTAL_FORMS"] = "kaputt"
        self.assertEqual(self.client.post(reverse("administration_checklist_create"), data).status_code, 200)

    def test_empty_rows_are_ignored_whatever_the_checkbox_says(self):
        rows = self.item(0, "Licht"), self.item(1, is_required=None), self.item(2)
        self.client.post(reverse("administration_checklist_create"), self.payload(*rows))
        self.assertEqual([item.text for item in ChecklistItem.objects.all()], ["Licht"])

    def test_editing_keeps_the_item_id_and_shows_decimals_in_german(self):
        checklist, first, second = self.create()
        page = self.client.get(reverse("administration_checklist_edit", args=[checklist.pk]))
        self.assertContains(page, 'value="8"')
        self.edit(
            checklist,
            self.payload(
                self.item(0, "Beleuchtung", pk=first.pk, position="10"),
                self.item(
                    1, "Kühlschrank", pk=second.pk, position="20", measurement_unit="°C", min_value="2", max_value="8,5"
                ),
                initial=2,
            ),
        )
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual((first.text, str(second.max_value)), ("Beleuchtung", "8.50"))
        self.assertEqual(checklist.items.count(), 2)
        self.assertEqual(self.last_audit("checklist.template_updated").metadata["items_changed"], 2)
        page = self.client.get(reverse("administration_checklist_edit", args=[checklist.pk]))
        self.assertContains(page, 'value="8,5"')

    def test_saving_without_a_change_is_not_audited(self):
        checklist, first, second = self.create()
        self.edit(
            checklist,
            self.payload(
                self.item(0, "Licht", pk=first.pk, position="10"),
                self.item(
                    1, "Kühlschrank", pk=second.pk, position="20", measurement_unit="°C", min_value="2", max_value="8"
                ),
                initial=2,
            ),
        )
        self.assertFalse(AuditEvent.objects.filter(action__startswith="checklist.template").exists())

    def test_removing_an_item_needs_confirmation_and_keeps_old_runs(self):
        checklist, first, second = self.create()
        raw = {str(first.pk): {"status": "ok"}, str(second.pk): {"status": "ok", "value": "5"}}
        results, errors = validate_results([first, second], raw, final=True)
        self.assertEqual(errors, [])
        finalize_run(
            station=self.station, checklist=checklist, user=self.admin, item_results=results, note="", via="web"
        )
        before = ChecklistCompletion.objects.get().item_results
        save_draft(station=self.station, checklist=checklist, user=self.admin, item_results=results, note="", via="web")
        draft_time = ChecklistDraft.objects.get().updated_at
        data = self.payload(
            self.item(0, "Licht", pk=first.pk, position="10"),
            self.item(1, "Kühlschrank", pk=second.pk, position="20", DELETE="on"),
            initial=2,
        )
        response = self.edit(checklist, data)
        self.assertContains(response, "Prüfpunkte wirklich entfernen?")
        self.assertEqual(checklist.items.count(), 2)
        self.assertRedirects(self.edit(checklist, data | {"confirm_remove": "1"}), reverse("administration_checklists"))
        self.assertEqual(list(checklist.items.all()), [first])
        self.assertEqual(ChecklistCompletion.objects.get().item_results, before)
        draft = ChecklistDraft.objects.get()
        self.assertEqual((set(draft.item_results), draft.updated_at), ({str(first.pk)}, draft_time))
        self.assertEqual(self.client.get(reverse("checklists")).status_code, 200)
        self.assertEqual(self.last_audit("checklist.template_updated").metadata["items_removed"], 1)

    def test_items_of_another_list_are_refused(self):
        checklist, first, _second = self.create()
        foreign = ChecklistItem.objects.create(
            checklist=Checklist.objects.create(station=self.other, title="Fremd"), text="Fremd"
        )
        for extra in ({}, {"DELETE": "on"}):
            with self.subTest(extra=extra):
                self.edit(
                    checklist,
                    self.payload(self.item(0, "Übernommen", pk=foreign.pk, **extra), initial=1, confirm_remove="1"),
                )
                foreign.refresh_from_db()
                self.assertEqual((foreign.text, foreign.checklist.station), ("Fremd", self.other))
                self.assertEqual(checklist.items.count(), 2)

    def test_taking_a_list_out_of_use(self):
        checklist, first, second = self.create()
        data = self.payload(self.item(0, "Licht", pk=first.pk, position="10"), initial=1)
        del data["is_active"]
        self.edit(checklist, data)
        checklist.refresh_from_db()
        self.assertFalse(checklist.is_active)
        self.assertEqual(
            self.last_audit("checklist.template_updated").metadata["changes"]["is_active"],
            {"from": True, "to": False},
        )
        self.assertContains(self.client.get(reverse("administration_checklists")), "Nicht in Gebrauch")
        self.assertContains(self.client.get(reverse("checklists")), reverse("administration_checklists"))


class LocationTests(FormsTestCase):
    def place(self, name, parent=None):
        return StorageLocation.objects.create(station=self.station, name=name, slug=name.lower(), parent=parent)

    def test_create_and_edit_keep_the_slug(self):
        url = reverse("administration_location_create")
        self.client.post(url, {"name": "Schrank A", "kind": "other", "description": SECRET})
        location = StorageLocation.objects.get()
        self.assertEqual((location.slug, location.station), ("schrank-a", self.station))
        self.last_audit("warehouse.location_created")
        self.client.post(
            reverse("administration_location_edit", args=[location.pk]),
            {"name": "Schrank B", "kind": "fridge", "is_cold_storage": "on", "description": SECRET},
        )
        location.refresh_from_db()
        self.assertEqual((location.slug, location.name, location.is_cold_storage), ("schrank-a", "Schrank B", True))
        changes = self.last_audit("warehouse.location_updated").metadata["changes"]
        self.assertEqual(set(changes), {"kind", "is_cold_storage"})

    def test_no_circles_and_no_twins(self):
        room = self.place("Raum")
        cupboard = self.place("Schrank", room)
        shelf = self.place("Fach", cupboard)
        for parent in (room, cupboard, shelf):
            response = self.client.post(
                reverse("administration_location_edit", args=[room.pk]),
                {"name": "Raum", "kind": "other", "parent": parent.pk},
            )
            self.assertIn("parent", response.context["form"].errors)
        room.refresh_from_db()
        self.assertIsNone(room.parent)
        response = self.client.post(
            reverse("administration_location_create"), {"name": "schrank", "kind": "other", "parent": room.pk}
        )
        self.assertContains(response, "schon einen Lagerort mit diesem Namen")

    def test_list_shows_the_tree_even_with_a_circle_in_old_data(self):
        room = self.place("Raum")
        self.place("Fach", self.place("Schrank", room))
        self.assertContains(self.client.get(reverse("administration_locations")), "Raum → Schrank")
        one = self.place("Eins")
        two = self.place("Zwei", one)
        StorageLocation.objects.filter(pk=one.pk).update(parent=two)
        rows = self.client.get(reverse("administration_locations")).context["rows"]
        self.assertEqual(len(rows), 5)


class DisinfectantTests(FormsTestCase):
    def data(self, **values):
        return {"name": "Mittel", "spectrum": "begrenzt viruzid", "default_exposure_minutes": "15"} | values

    def test_new_agent_claims_nothing_in_advance(self):
        form = self.client.get(reverse("administration_disinfectant_create")).context["form"]
        self.assertFalse(form["is_vah_listed"].value())
        self.assertFalse(form["spectrum"].value())

    def test_create_and_edit(self):
        url = reverse("administration_disinfectant_create")
        self.client.post(url, self.data(name=SECRET, is_active="on"))
        agent = DisinfectantMaster.objects.get()
        self.assertEqual((agent.station, agent.is_vah_listed), (self.station, False))
        self.last_audit("fleet.disinfectant_created")
        self.client.post(
            reverse("administration_disinfectant_edit", args=[agent.pk]),
            self.data(name=SECRET, is_active="on", default_exposure_minutes="30"),
        )
        self.assertEqual(
            self.last_audit("fleet.disinfectant_updated").metadata["changes"],
            {"default_exposure_minutes": {"from": 15, "to": 30}},
        )

    def test_rules(self):
        agent = DisinfectantMaster.objects.create(station=self.station, name="Mittel")
        DisinfectantMaster.objects.create(station=self.other, name="Fremd")
        edit = reverse("administration_disinfectant_edit", args=[agent.pk])
        create = reverse("administration_disinfectant_create")
        cases = (
            (edit, self.data(), "is_active"),
            (create, self.data(name="mittel", is_active="on"), "name"),
            (create, self.data(name="Neu", default_exposure_minutes="0", is_active="on"), "default_exposure_minutes"),
            (create, self.data(name="Neu", default_exposure_minutes="121", is_active="on"), "default_exposure_minutes"),
        )
        for url, data, field in cases:
            with self.subTest(field=field, data=data):
                self.assertEqual(list(self.client.post(url, data).context["form"].errors), [field])
        # Mit einem zweiten Mittel in Gebrauch darf das erste gehen.
        DisinfectantMaster.objects.create(station=self.station, name="Zweites")
        self.assertEqual(self.client.post(edit, self.data()).status_code, 302)
        agent.refresh_from_db()
        self.assertFalse(agent.is_active)


class StationSettingsTests(FormsTestCase):
    url = "station_settings"

    def values(self, **changes):
        """Der gespeicherte Stand, so wie ihn der Browser abschickt."""
        form = StationSettingsForm(instance=Station.objects.get(pk=self.station.pk))
        data = {}
        for field in form:
            value = field.value()
            if value not in (None, False, "") and field.name != "waste_calendar_file":
                data[field.name] = "on" if value is True else value
        data |= changes
        return {name: value for name, value in data.items() if value is not None}

    def test_every_field_once_in_its_section(self):
        response = self.client.get(reverse(self.url))
        html = response.content.decode()
        names = [field.name for group in response.context["groups"] for field in group["fields"]]
        self.assertCountEqual(names, list(response.context["form"].fields))
        for name in names:
            self.assertEqual(html.count(f'name="{name}"'), 1, name)
        self.assertNotIn("weitere", [group["key"] for group in response.context["groups"]])
        for anchor in ("wache", "module", "regeln", "umgebung", "zahlung"):
            self.assertIn(f'id="{anchor}"', html)

    def test_a_field_without_section_is_still_shown(self):
        class Bigger(StationSettingsForm):
            GROUPS = StationSettingsForm.GROUPS[1:]

        last = Bigger(instance=self.station).groups()[-1]
        self.assertEqual(last["key"], "weitere")
        self.assertIn("name", [field.name for field in last["fields"]])

    def test_chat_and_timezone(self):
        response = self.client.post(
            reverse(self.url), self.values(chat_enabled=None, timezone_name="Europe/Vienna"), follow=True
        )
        self.assertContains(response, "Die Nachrichten bleiben gespeichert.")
        self.station.refresh_from_db()
        self.assertEqual((self.station.chat_enabled, self.station.timezone_name), (False, "Europe/Vienna"))
        self.assertEqual(self.client.get(reverse("chat")).status_code, 404)
        fields = self.last_audit("station.settings_updated").metadata["fields"]
        self.assertCountEqual(fields, ["chat_enabled", "timezone_name"])

    def test_timezone_is_kept_and_only_offered_values_count(self):
        Station.objects.filter(pk=self.station.pk).update(timezone_name="Europe/Rome")
        self.client.post(reverse(self.url), self.values(timezone_name=None))
        self.station.refresh_from_db()
        self.assertEqual(self.station.timezone_name, "Europe/Rome")
        response = self.client.post(reverse(self.url), self.values(timezone_name="Mond/Krater"))
        self.assertIn("timezone_name", response.context["form"].errors)

    def test_presentation_is_audited_and_too_many_entries_are_an_error(self):
        url = reverse("presentation_settings")
        self.client.post(url, {"order": "overview,handovers,wiki,more,help", "inbar_wiki": "on"})
        self.assertIn("nav_order", self.last_audit("station.presentation_updated").metadata["fields"])
        self.station.refresh_from_db()
        saved = self.station.nav_order
        everything = {"order": ",".join(CATALOG)} | {f"inbar_{key}": "on" for key in CATALOG}
        response = self.client.post(url, everything)
        self.assertContains(response, "zu viele Bereiche")
        self.assertTrue(all(row["selected"] for row in response.context["rows"]))
        self.station.refresh_from_db()
        self.assertEqual(self.station.nav_order, saved)


class LinkAuditTests(FormsTestCase):
    def assert_no_secret(self, *secrets):
        for event in AuditEvent.objects.all():
            for secret in (SECRET, *secrets):
                self.assertNotIn(secret, json.dumps(event.metadata, ensure_ascii=False))

    def test_display_links(self):
        self.client.post(reverse("display_token_create"), {"label": SECRET})
        link = self.client.session["display_new_url"]
        token = DisplayToken.objects.get()
        self.last_audit("display.link_created")
        self.client.post(
            reverse("display_token_configure", args=[token.pk]),
            {"mod_clock_enabled": "1", "mod_clock_pos": "<b>", "mod_clock_header": SECRET},
        )
        self.last_audit("display.link_updated")
        token.refresh_from_db()
        clock = next(module for module in token.layout_config["modules"] if module["id"] == "clock")
        self.assertEqual((clock["position"], clock["enabled"]), ("top_left", True))
        self.client.post(reverse("display_tokens"), {"action": "save_modules"})
        self.assertEqual(self.last_audit("display.link_updated").metadata["displays"], 1)
        for _attempt in range(2):
            self.client.post(reverse("display_token_revoke", args=[token.pk]))
        self.assertEqual(AuditEvent.objects.filter(action="display.link_revoked").count(), 1)
        self.assert_no_secret(link.rstrip("/").rsplit("/", 1)[-1], token.token_hash)

    def test_foreign_display_link_stays(self):
        token = DisplayToken.objects.create(station=self.other, label="Fremd", token_hash="f" * 64)
        self.client.post(reverse("display_token_revoke", args=[token.pk]))
        token.refresh_from_db()
        self.assertIsNone(token.revoked_at)
        self.assertFalse(AuditEvent.objects.exists())

    def test_calendar_feeds(self):
        url = reverse("calendar_feed_manage")
        self.client.post(url, {"action": "create", "label": SECRET})
        feed = CalendarFeedToken.objects.get()
        self.last_audit("calendar.feed_created")
        for _attempt in range(2):
            self.client.post(url, {"action": "revoke", "token_id": feed.pk})
        self.assertEqual(AuditEvent.objects.filter(action="calendar.feed_revoked").count(), 1)
        self.assert_no_secret(feed.token)
        foreign = CalendarFeedToken.objects.create(
            station=self.other, token="z" * 40, created_by=self.admin, created_at=timezone.now()
        )
        self.client.post(url, {"action": "revoke", "token_id": foreign.pk})
        foreign.refresh_from_db()
        self.assertTrue(foreign.is_active)


class TeamTests(FormsTestCase):
    def test_mail_address_for_new_people(self):
        self.client.post(
            reverse("team_user_create"),
            {
                "username": "neu",
                "email": "neu@example.org",
                "password1": "Lang-genug-4711",
                "password2": "Lang-genug-4711",
                "role": Role.MEMBER,
            },
        )
        self.assertEqual(User.objects.get(username="neu").email, "neu@example.org")
        self.client.post(
            reverse("team_invite_create"), {"username": "gast", "email": "gast@example.org", "role": Role.MEMBER}
        )
        self.assertEqual(User.objects.get(username="gast").email, "gast@example.org")
        metadata = json.dumps(list(AuditEvent.objects.values_list("metadata", flat=True)))
        self.assertNotIn("example.org", metadata)
        response = self.client.post(
            reverse("team_invite_create"), {"username": "falsch", "email": "kein-mail", "role": Role.MEMBER}
        )
        self.assertIn("email", response.context["form"].errors)

    def test_only_offered_accounts_are_preselected(self):
        waiting = User.objects.create_user("wartet")
        RegistrationRequest.objects.create(user=waiting, preferred_station=self.station)
        foreign = User.objects.create_user("fremd")
        RegistrationRequest.objects.create(user=foreign, preferred_station=self.other)
        url = reverse("team_create")
        self.assertContains(self.client.get(reverse("team")), f"{url}?person={waiting.pk}")
        for person, expected in ((waiting.pk, waiting.pk), (foreign.pk, None), ("abc", None), ("9" * 40, None)):
            with self.subTest(person=person):
                response = self.client.get(url, {"person": person})
                self.assertEqual(response.context["form"].initial.get("user"), expected)

    def test_more_needs_a_membership(self):
        self.assertEqual(self.client.get(reverse("more")).status_code, 200)
        self.client.logout()
        self.assertIn(reverse("login"), self.client.get(reverse("more"))["Location"])
