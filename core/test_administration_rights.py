"""Das Register der Rechte (core/administration.py) sagt die Wahrheit.

Jedes Recht wird mit jeder Rolle und Funktion an der echten Seite geprüft: Das
Register darf weder ein Recht behaupten, das die Seite verweigert, noch eines
verschweigen.
"""

from __future__ import annotations

import datetime

from django.contrib.auth.models import User
from django.db import transaction
from django.template.loader import render_to_string
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from core.administration import (
    AREAS,
    ENTRIES,
    FUNCTION_MODULES,
    GROUPS,
    RIGHT_BY_KEY,
    RIGHTS,
    gained_by_function,
    gained_by_role,
    holders,
)
from core.demo_sandbox import BLOCKED_URL_NAMES
from core.fleet_models import Vehicle
from core.models import ChatMessage, Checklist, ChecklistItem, HandoverEntry, Membership, PinboardNote, Station
from core.mpg_models import MedicalDevice
from core.orga_models import StationContact
from core.templatetags.administration_tags import role_help
from core.wachalltag_models import ChecklistSchedule, Defect, StationAsset
from core.warehouse_models import MedicalItem, StorageLocation

Role = Membership.Role
FUNCTIONS = tuple(FUNCTION_MODULES)
MODULES_ON = {
    f"{name}_enabled": True
    for name in (
        "calendar",
        "coffee",
        "tasks",
        "chat",
        "pinboard",
        "checklists",
        "mpg",
        "warehouse",
        "fleet",
        "display",
        "orga",
        "safety",
        "safety_trainings",
    )
}


class _Undo(Exception):
    """Macht die Wirkung einer Probe rückgängig."""


@override_settings(TERMINAL_ENABLED=True)
class RightsTruthTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.station = Station.objects.create(name="RW Rechte", slug="rw-rechte", **MODULES_ON)
        author = User.objects.create_user("verfasserin", password="x-test-pass-123")
        other = Membership.objects.create(user=author, station=cls.station, role=Role.MEMBER)
        checklist = Checklist.objects.create(station=cls.station, title="Tagescheck")
        ChecklistItem.objects.create(checklist=checklist, text="Sauerstoff")
        defect = Defect.objects.create(station=cls.station, title="Lampe", created_by=author)
        vehicle = Vehicle.objects.create(station=cls.station, slug="rtw-1", call_sign="RTW 1", license_plate="X-YZ 1")
        device = MedicalDevice.objects.create(
            station=cls.station, slug="defi-1", name="Defi 1", current_status=MedicalDevice.Status.OOB
        )
        item = MedicalItem.objects.create(station=cls.station, slug="nadel", name="Nadel")
        StorageLocation.objects.create(station=cls.station, slug="lager", name="Lager")
        cls.targets = {
            "handover": HandoverEntry.objects.create(
                station=cls.station,
                category=HandoverEntry.Category.STATION,
                title="Tor",
                details="Klemmt",
                author=author,
            ).pk,
            "note": PinboardNote.objects.create(station=cls.station, title="Grillen", body="Freitag", author=author).pk,
            "chat_message": ChatMessage.objects.create(station=cls.station, author=author, body="Hallo").pk,
            "checklist": checklist.pk,
            "defect": defect.pk,
            "vehicle": vehicle.slug,
            "device": device.slug,
            "item": item.slug,
            "membership": other.pk,
        }
        # Wirkung je Handlung: Formulardaten und die Frage „ist es passiert?“.
        cls.effects = {
            "checklist_schedule": (
                {"checklist_id": checklist.pk, "interval": ChecklistSchedule.Interval.values[0]},
                lambda: ChecklistSchedule.objects.filter(checklist=checklist).exists(),
            ),
            "defect_close": (
                {"action": "status", "status": Defect.Status.DONE},
                lambda: Defect.objects.filter(pk=defect.pk, status=Defect.Status.DONE).exists(),
            ),
            "equipment_create": (
                {"action": "asset-create", "label": "Funkgerät", "kind": StationAsset.Kind.DEVICE},
                lambda: StationAsset.objects.filter(station=cls.station, label="Funkgerät").exists(),
            ),
            "vehicle_retire": ({}, lambda: Vehicle.objects.filter(pk=vehicle.pk, is_active=False).exists()),
            "device_release": (
                {"battery_ok": "on", "visual_ok": "on", "function_ok": "on"},
                lambda: MedicalDevice.objects.filter(pk=device.pk, current_status=MedicalDevice.Status.READY).exists(),
            ),
            "device_retire": (
                {},
                lambda: MedicalDevice.objects.filter(
                    pk=device.pk, current_status=MedicalDevice.Status.DECOMMISSIONED
                ).exists(),
            ),
            "contact_create": (
                {
                    "category": StationContact._meta.get_field("category").get_default(),
                    "name": "Leitstelle",
                    "phone_primary": "0800 000000",
                    "order_rank": 10,
                },
                lambda: StationContact.objects.filter(station=cls.station, name="Leitstelle").exists(),
            ),
        }

    def _answer(self, right) -> bool:
        url = reverse(right.url_name, args=[self.targets[right.target]] if right.target else [])
        allowed = False
        try:
            with transaction.atomic():
                if right.probe == "get":
                    status = self.client.get(url).status_code
                    self.assertIn(status, (200, 302, 403), f"{right.key}: {status}")
                    allowed = status == 200
                elif right.probe == "post":
                    status = self.client.post(url).status_code
                    self.assertIn(status, (200, 204, 302, 400, 403), f"{right.key}: {status}")
                    allowed = status != 403
                else:
                    data, happened = self.effects[right.key]
                    self.client.post(url, data)
                    allowed = happened()
                raise _Undo
        except _Undo:
            pass
        return allowed

    def test_every_right_matches_the_real_page_for_every_role_and_function(self):
        user = User.objects.create_user("probe", password="x-test-pass-123", is_staff=False)
        membership = Membership.objects.create(user=user, station=self.station, role=Role.MEMBER)
        self.client.force_login(user)
        self.client.get(reverse("more"))
        for role in Role.values:
            for function in ("", *FUNCTIONS):
                membership.role = role
                for field in FUNCTIONS:
                    setattr(membership, field, field == function)
                membership.save()
                for right in RIGHTS:
                    with self.subTest(right=right.key, role=role, function=function):
                        self.assertEqual(self._answer(right), right.allows(membership))


class RegistryTests(SimpleTestCase):
    def test_keys_are_unique_and_areas_exist(self):
        for items in (RIGHTS, ENTRIES):
            keys = [item.key for item in items]
            self.assertEqual(len(keys), len(set(keys)))
        self.assertLessEqual({right.area for right in RIGHTS}, {key for key, _label in AREAS})
        self.assertLessEqual({entry.group for entry in ENTRIES}, {key for key, _label in GROUPS})

    def test_demo_flags_match_the_blocked_pages_of_the_demo(self):
        for entry in ENTRIES:
            with self.subTest(entry=entry.key):
                if entry.url_name in BLOCKED_URL_NAMES:
                    self.assertFalse(entry.demo)
                elif not entry.demo:
                    self.assertTrue(entry.server_wide, "Nur Auskünfte über den Server fehlen in der Demo zusätzlich.")

    def test_only_hygiene_and_safety_add_rights(self):
        gains = {field: {right.key for right in gained_by_function(field)} for field in FUNCTIONS}
        self.assertEqual(
            gains,
            {
                "is_mpg_lead": set(),
                "is_hygiene_lead": {"disinfection_plan"},
                "is_material_lead": set(),
                "is_fleet_lead": set(),
                "is_safety_lead": {"safety_manage"},
            },
        )

    def test_server_wide_settings_stay_with_the_master_admin(self):
        self.assertEqual([str(name) for name in holders(RIGHT_BY_KEY["server_settings"])], [str(Role.ADMIN.label)])
        for entry in ENTRIES:
            if entry.server_wide:
                self.assertEqual((entry.roles, entry.functions), ((Role.ADMIN,), ()), entry.key)

    def test_help_shows_only_what_the_form_can_assign(self):
        everything = role_help()
        self.assertEqual(len(everything["roles"]), len(Role.values))
        self.assertEqual(len(everything["functions"]), len(Membership.FUNCTIONS))
        invite = role_help(functions=False, admin=False)
        labels = {str(item["label"]) for item in invite["roles"]}
        self.assertEqual(labels, {str(role.label) for role in (Role.MEMBER, Role.SHIFT_LEAD, Role.CASHIER)})
        self.assertEqual(invite["functions"], [])
        html = render_to_string("core/_role_help.html", everything)
        self.assertIn("keine zusätzlichen Rechte", html)
        for right in gained_by_role(Role.SHIFT_LEAD):
            self.assertIn(str(right.label).split("&")[0], html)

    def test_dates_are_real(self):
        # Beitragsmonat der Kaffeekasse: core/administration_state.py rechnet wie coffee.services.
        from coffee.services import month_start

        day = datetime.date(2026, 12, 24)
        self.assertEqual(month_start(day), day.replace(day=1))
