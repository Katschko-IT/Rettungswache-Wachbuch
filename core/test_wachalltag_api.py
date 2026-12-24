import base64
import json
from datetime import timedelta
from io import BytesIO

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from PIL import Image

from core.api.views import hash_api_token
from core.errors import build_error_payload
from core.models import ApiToken, AuditEvent, Checklist, HandoverEntry, Membership, Station
from core.wachalltag_models import (
    AssetEvent,
    ChecklistSchedule,
    Defect,
    DefectEvent,
    HandoverAck,
    InventoryEvent,
    InventoryItem,
    StationAsset,
)


class _WachalltagApiCase(TestCase):
    def setUp(self):
        self.station = Station.objects.create(name="Wache Nord", slug="wache-nord", checklists_enabled=True)
        self.user = User.objects.create_user(username="michael", password="secret-test-password")
        Membership.objects.create(user=self.user, station=self.station, role=Membership.Role.SHIFT_LEAD)
        self.raw_token = "wb_test_wachalltag_token_1234567890"
        ApiToken.objects.create(
            user=self.user,
            label="Tests",
            token_prefix=self.raw_token[:11],
            token_hash=hash_api_token(self.raw_token),
            scopes=[
                "read:me",
                "read:handovers",
                "write:handovers",
                "read:calendar",
                "write:calendar",
                "read:coffee",
                "write:coffee",
                "read:checklists",
                "write:checklists",
            ],
            expires_at=timezone.now() + timedelta(days=1),
        )
        self.auth = {"HTTP_AUTHORIZATION": f"Token {self.raw_token}"}

    def _json(self, method, path, body=None):
        return getattr(self.client, method)(
            path,
            data=json.dumps(body or {}),
            content_type="application/json",
            **self.auth,
        )


class WachalltagApiTests(_WachalltagApiCase):
    def _image_bytes(self, image_format="JPEG"):
        output = BytesIO()
        mode = "RGBA" if image_format == "PNG" else "RGB"
        Image.new(mode, (4, 4), color="white").save(output, format=image_format)
        return output.getvalue()

    def test_canonical_errors_and_mfa_code_are_stable(self):
        response = self.client.get("/api/v1/me/")
        self.assertEqual(response.status_code, 401)
        payload = response.json()
        self.assertEqual(payload["error"]["code"], "auth_required")
        self.assertTrue(payload["error"]["correlation_id"])
        self.assertEqual(build_error_payload("mfa_required")["error"]["code"], "mfa_required")
        self.assertEqual(build_error_payload("mfa_setup_required")["error"]["code"], "mfa_setup_required")

    def test_discovery_and_me_advertise_real_capabilities(self):
        discovery = self.client.get("/api/v1/").json()
        self.assertTrue(discovery["capabilities"]["defects"])
        self.assertEqual(discovery["endpoints"]["inventory"], "/api/v1/inventory/")
        response = self.client.get("/api/v1/me/", **self.auth)
        self.assertEqual(response.status_code, 200)
        modules = response.json()["membership"]["station"]["modules"]
        self.assertTrue(modules["defects"])
        self.assertTrue(modules["assets"])
        self.assertTrue(modules["inventory"])
        self.assertTrue(modules["reports"])

    def test_defect_workflow_is_persistent_audited_and_station_scoped(self):
        create = self._json(
            "post",
            "/api/v1/defects/",
            {
                "title": "Defi-Akku prüfen",
                "description": "Kapazität auffällig",
                "asset_ref": "RTW 1 / Defi",
                "priority": "urgent",
                "category": "device",
                "owner": "michael",
                "due_at": (timezone.now() + timedelta(hours=4)).isoformat(),
            },
        )
        self.assertEqual(create.status_code, 201)
        defect_id = create.json()["id"]
        self.assertEqual(DefectEvent.objects.filter(defect_id=defect_id).count(), 1)

        update = self._json("post", f"/api/v1/defects/{defect_id}/status/", {"status": "done"})
        self.assertEqual(update.status_code, 200)
        self.assertEqual(update.json()["status"], "done")
        self.assertEqual(DefectEvent.objects.filter(defect_id=defect_id).count(), 2)

        other = Station.objects.create(name="Wache Süd", slug="wache-sued")
        Defect.objects.create(
            station=other,
            title="Unsichtbar",
            created_by=self.user,
        )
        listed = self.client.get("/api/v1/defects/", **self.auth).json()["results"]
        self.assertFalse(any(row["title"] == "Unsichtbar" for row in listed))

    def test_assets_inventory_and_ack_workflows(self):
        asset = self._json(
            "post",
            "/api/v1/assets/",
            {"id": "rtw-1", "label": "RTW 1", "kind": "vehicle"},
        )
        self.assertEqual(asset.status_code, 201)
        changed = self._json(
            "post",
            "/api/v1/assets/rtw-1/status/",
            {"status": "limited", "note": "Klimaanlage prüfen"},
        )
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(changed.json()["status"], "limited")
        self.assertGreaterEqual(AssetEvent.objects.count(), 2)

        inventory = self._json(
            "post",
            "/api/v1/inventory/",
            {"id": "funk-a", "label": "Funkgerät A", "kind": "device"},
        )
        self.assertEqual(inventory.status_code, 201)
        checkout = self._json("post", "/api/v1/inventory/funk-a/checkout/")
        self.assertEqual(checkout.status_code, 200)
        self.assertEqual(checkout.json()["holder"], "michael")
        checkin = self._json("post", "/api/v1/inventory/funk-a/checkin/")
        self.assertEqual(checkin.status_code, 200)
        self.assertIsNone(checkin.json()["holder"])
        self.assertEqual(InventoryEvent.objects.filter(item__item_id="funk-a").count(), 2)

        handover = HandoverEntry.objects.create(
            station=self.station,
            category=HandoverEntry.Category.MATERIAL,
            priority=HandoverEntry.Priority.IMPORTANT,
            status=HandoverEntry.Status.OPEN,
            title="Materialübergabe",
            details="Bitte prüfen",
            author=User.objects.create_user(username="kollegin", password="secret-test-password"),
        )
        first = self._json("post", f"/api/v1/handovers/{handover.pk}/ack/")
        second = self._json("post", f"/api/v1/handovers/{handover.pk}/ack/")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(HandoverAck.objects.filter(handover=handover, user=self.user).count(), 1)

    def test_own_handover_cannot_be_acknowledged(self):
        handover = HandoverEntry.objects.create(
            station=self.station,
            category=HandoverEntry.Category.MATERIAL,
            title="Eigene Übergabe",
            details="Bitte prüfen",
            author=self.user,
        )
        response = self._json("post", f"/api/v1/handovers/{handover.pk}/ack/")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "conflict")
        self.assertFalse(HandoverAck.objects.filter(handover=handover).exists())
        self.assertFalse(AuditEvent.objects.filter(action="handover.acknowledged").exists())

    def test_recurring_checklist_is_returned_and_advanced(self):
        checklist = Checklist.objects.create(station=self.station, title="Fahrzeugcheck")
        due = timezone.now() - timedelta(hours=1)
        schedule_response = self._json(
            "put",
            f"/api/v1/checklisten/{checklist.pk}/schedule/",
            {"interval": "daily", "due_next": due.isoformat()},
        )
        self.assertEqual(schedule_response.status_code, 200)
        listed = self.client.get("/api/v1/checklisten/", **self.auth).json()["results"]
        row = next(item for item in listed if item["id"] == checklist.pk)
        self.assertEqual(row["interval"], "daily")
        self.assertTrue(row["overdue"])

        complete = self._json("post", f"/api/v1/checklisten/{checklist.pk}/abschluss/")
        self.assertEqual(complete.status_code, 201)
        schedule = ChecklistSchedule.objects.get(checklist=checklist)
        self.assertGreater(schedule.due_next, timezone.now())
        self.assertEqual(complete.json()["interval"], "daily")

    def test_very_overdue_recurring_check_fast_forwards_to_future(self):
        checklist = Checklist.objects.create(station=self.station, title="Monatscheck")
        due = timezone.now() - timedelta(days=95)
        schedule_response = self._json(
            "put",
            f"/api/v1/checklisten/{checklist.pk}/schedule/",
            {"interval": "monthly", "due_next": due.isoformat()},
        )
        self.assertEqual(schedule_response.status_code, 200)

        complete = self._json("post", f"/api/v1/checklisten/{checklist.pk}/abschluss/")
        self.assertEqual(complete.status_code, 201)
        schedule = ChecklistSchedule.objects.get(checklist=checklist)
        self.assertGreater(schedule.due_next, timezone.now())
        self.assertFalse(complete.json()["overdue"])

    def test_defect_photo_roundtrip_with_size_type_and_decode_guard(self):
        defect = Defect.objects.create(station=self.station, title="Foto-Test", created_by=self.user)
        jpeg = self._image_bytes("JPEG")
        upload = self._json(
            "post",
            f"/api/v1/defects/{defect.pk}/attachments/",
            {
                "filename": "mangel.jpg",
                "content_type": "image/jpeg",
                "data_base64": base64.b64encode(jpeg).decode("ascii"),
            },
        )
        self.assertEqual(upload.status_code, 201)
        payload = upload.json()
        self.assertEqual(payload["content_type"], "image/jpeg")
        self.assertTrue(payload["filename"].endswith(".jpg"))
        self.assertLessEqual(payload["size"], 2 * 1024 * 1024)
        attachment_id = payload["id"]
        download = self.client.get(f"/api/v1/attachments/{attachment_id}/", **self.auth)
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download["Content-Type"], "image/jpeg")
        self.assertNotEqual(download.content, jpeg)
        with Image.open(BytesIO(download.content)) as sanitized:
            sanitized.load()
            self.assertEqual(sanitized.format, "JPEG")
            self.assertEqual(sanitized.size, (4, 4))
            self.assertEqual(len(sanitized.getexif()), 0)

        bad = self._json(
            "post",
            f"/api/v1/defects/{defect.pk}/attachments/",
            {
                "filename": "fake.jpg",
                "content_type": "image/jpeg",
                "data_base64": base64.b64encode(b"\xff\xd8\xffnot-a-real-jpeg").decode("ascii"),
            },
        )
        self.assertEqual(bad.status_code, 415)

    def test_defect_photo_count_quota_prevents_unbounded_database_growth(self):
        defect = Defect.objects.create(station=self.station, title="Foto-Kontingent", created_by=self.user)
        jpeg = self._image_bytes("JPEG")
        payload = {
            "filename": "mangel.jpg",
            "content_type": "image/jpeg",
            "data_base64": base64.b64encode(jpeg).decode("ascii"),
        }
        for index in range(8):
            response = self._json(
                "post",
                f"/api/v1/defects/{defect.pk}/attachments/",
                {**payload, "filename": f"mangel-{index}.jpg"},
            )
            self.assertEqual(response.status_code, 201)
        ninth = self._json(
            "post",
            f"/api/v1/defects/{defect.pk}/attachments/",
            {**payload, "filename": "mangel-9.jpg"},
        )
        self.assertEqual(ninth.status_code, 409)
        self.assertEqual(ninth.json()["error"]["code"], "conflict")
        self.assertEqual(defect.attachments.count(), 8)

    def test_defect_pdf_attachment_is_accepted_and_spoofed_pdf_rejected(self):
        defect = Defect.objects.create(station=self.station, title="PDF-Test", created_by=self.user)
        pdf = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
        upload = self._json(
            "post",
            f"/api/v1/defects/{defect.pk}/attachments/",
            {
                "filename": "pruefbericht.pdf",
                "content_type": "application/pdf",
                "data_base64": base64.b64encode(pdf).decode("ascii"),
            },
        )
        self.assertEqual(upload.status_code, 201)
        spoofed = self._json(
            "post",
            f"/api/v1/defects/{defect.pk}/attachments/",
            {
                "filename": "fake.pdf",
                "content_type": "application/pdf",
                "data_base64": base64.b64encode(b"<html>kein pdf</html>").decode("ascii"),
            },
        )
        self.assertEqual(spoofed.status_code, 415)
        self.assertEqual(spoofed.json()["error"]["code"], "unsupported_media_type")

    def test_token_can_be_revoked_after_membership_was_removed(self):
        Membership.objects.filter(user=self.user).update(is_active=False)
        self.assertEqual(self.client.get("/api/v1/me/", **self.auth).status_code, 403)
        response = self.client.delete("/api/v1/token/", **self.auth)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(ApiToken.objects.get(token_hash=hash_api_token(self.raw_token)).is_active)
        self.assertEqual(self.client.delete("/api/v1/token/", **self.auth).status_code, 401)

    def test_reports_aggregate_real_station_state(self):
        Defect.objects.create(
            station=self.station, title="Offen", created_by=self.user, due_at=timezone.now() - timedelta(days=1)
        )
        StationAsset.objects.create(
            station=self.station, asset_id="rtw-1", label="RTW 1", kind="vehicle", status="ready"
        )
        StationAsset.objects.create(
            station=self.station, asset_id="rtw-2", label="RTW 2", kind="vehicle", status="limited"
        )
        InventoryItem.objects.create(station=self.station, item_id="key-1", label="Schlüssel 1", kind="key")
        response = self.client.get("/api/v1/reports/", **self.auth)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["open_defects"], 1)
        self.assertEqual(data["overdue_defects"], 1)
        self.assertEqual(data["asset_ready_percent"], 50)

    def test_server_rendered_wachalltag_pages_are_available(self):
        self.client.force_login(self.user)
        for path in ["/maengel/", "/geraete/", "/checklisten/intervalle/", "/auswertung/"]:
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, path)


class WachalltagWorkflowTests(_WachalltagApiCase):
    def test_patch_defect_records_field_names_and_can_clear_owner_and_deadline(self):
        defect = Defect.objects.create(station=self.station, title="Tür", created_by=self.user)
        path = f"/api/v1/defects/{defect.pk}/"
        due = timezone.now() + timedelta(days=2)
        changes = {
            "description": "Scharnier prüfen",
            "asset_ref": "Schrank 2",
            "owner": self.user.username,
            "due_at": due.isoformat(),
            "priority": "urgent",
        }
        response = self._json("patch", path, changes)
        self.assertEqual(response.status_code, 200)
        detail = self.client.get(path, **self.auth).json()
        self.assertEqual({field: detail[field] for field in changes}, changes)
        self.assertEqual([(e["kind"], e["by"]) for e in detail["events"]], [("updated", self.user.username)])
        event = defect.events.get()
        audit = AuditEvent.objects.get(station=self.station, action="defect.updated", object_id=str(defect.pk))
        for record in (event, audit):
            self.assertEqual(record.actor, self.user)
            self.assertEqual(set(record.metadata), {"fields"})
            self.assertCountEqual(record.metadata["fields"], changes.keys())

        cleared = self._json("patch", path, {"owner": None, "due_at": None})
        self.assertEqual(cleared.status_code, 200)
        defect.refresh_from_db()
        self.assertIsNone(defect.owner)
        self.assertIsNone(defect.due_at)
        self.assertEqual(defect.description, changes["description"])
        self.assertEqual(defect.events.count(), 2)

    def test_invalid_patch_never_partially_updates_a_defect(self):
        other = Station.objects.create(name="Süd", slug="sued")
        foreign = User.objects.create_user(username="sued")
        Membership.objects.create(station=other, user=foreign)
        defect = Defect.objects.create(station=self.station, title="Tür", created_by=self.user)
        for body, status in (
            (["kein Objekt"], 400),
            ({"status": "done"}, 422),
            ({"description": "neu", "owner": foreign.username}, 422),
            ({"description": "neu", "due_at": "morgen"}, 422),
            ({"description": "neu", "priority": "unbekannt"}, 422),
        ):
            with self.subTest(body=body):
                response = self._json("patch", f"/api/v1/defects/{defect.pk}/", body)
                self.assertEqual(response.status_code, status)
                self.assertEqual(response.json()["error"]["code"], "validation_error")
                defect.refresh_from_db()
                self.assertEqual(defect.description, "")
                self.assertEqual(defect.status, Defect.Status.OPEN)
                self.assertIsNone(defect.owner)
                self.assertFalse(defect.events.exists())
                self.assertFalse(AuditEvent.objects.filter(action="defect.updated").exists())

    def test_defect_status_is_idempotent_and_member_cannot_close(self):
        Membership.objects.filter(user=self.user).update(role=Membership.Role.MEMBER)
        defect = Defect.objects.create(station=self.station, title="Tür", created_by=self.user)
        path = f"/api/v1/defects/{defect.pk}/status/"
        for status, expected in (("unbekannt", 422), ("done", 403), ("in_progress", 200), ("in_progress", 200)):
            with self.subTest(status=status):
                self.assertEqual(self._json("post", path, {"status": status}).status_code, expected)
        defect.refresh_from_db()
        self.assertEqual(defect.status, Defect.Status.IN_PROGRESS)
        self.assertIsNone(defect.closed_at)
        event = defect.events.get()
        self.assertEqual((event.from_status, event.to_status), ("open", "in_progress"))
        self.assertEqual(AuditEvent.objects.filter(action="defect.status_changed").count(), 1)

    def test_auditor_cannot_read_or_change_daily_content_with_full_scopes(self):
        Membership.objects.filter(user=self.user).update(role=Membership.Role.AUDITOR)
        defect = Defect.objects.create(station=self.station, title="Intern", created_by=self.user)
        item = InventoryItem.objects.create(station=self.station, item_id="bund", label="Intern")
        checklist = Checklist.objects.create(station=self.station, title="Intern")
        paths = (
            "defects/",
            f"defects/{defect.pk}/",
            f"defects/{defect.pk}/attachments/",
            "assets/",
            "inventory/",
            "reports/",
            f"checklisten/{checklist.pk}/schedule/",
        )
        for path in paths:
            with self.subTest(path=path):
                response = self.client.get(f"/api/v1/{path}", **self.auth)
                self.assertNotContains(response, "Intern", status_code=403)
                self.assertEqual(response.json()["error"]["code"], "forbidden")
        for method, path, body in (
            ("post", "defects/", {"title": "Neu"}),
            ("patch", f"defects/{defect.pk}/", {"priority": "urgent"}),
            ("post", f"defects/{defect.pk}/status/", {"status": "waiting"}),
            ("post", f"defects/{defect.pk}/attachments/", {}),
            ("post", "inventory/bund/checkout/", {}),
            ("post", "inventory/bund/checkin/", {}),
        ):
            with self.subTest(path=path):
                self.assertEqual(self._json(method, f"/api/v1/{path}", body).status_code, 403)
        self.assertEqual(Defect.objects.count(), 1)
        self.assertFalse(defect.events.exists())
        item.refresh_from_db()
        self.assertIsNone(item.holder)
        self.assertFalse(InventoryEvent.objects.exists())

    def test_member_cannot_take_over_or_return_another_members_key(self):
        holder = User.objects.create_user(username="ausleiher")
        Membership.objects.create(station=self.station, user=holder)
        item = InventoryItem.objects.create(
            station=self.station, item_id="bund", label="Bund", kind="key", holder=holder, checked_out_at=timezone.now()
        )
        membership = Membership.objects.filter(user=self.user)
        membership.update(role=Membership.Role.MEMBER)
        path = "/api/v1/inventory/bund/"
        self.assertEqual(self._json("post", path + "checkout/").status_code, 409)
        self.assertEqual(self._json("post", path + "checkin/").status_code, 403)
        item.refresh_from_db()
        self.assertEqual(item.holder, holder)
        self.assertFalse(InventoryEvent.objects.exists())

        membership.update(role=Membership.Role.SHIFT_LEAD)
        for _ in range(2):
            returned = self._json("post", path + "checkin/")
            self.assertEqual(returned.status_code, 200)
            self.assertIsNone(returned.json()["holder"])
            self.assertIsNone(returned.json()["since"])
        event = InventoryEvent.objects.get(item=item)
        self.assertEqual((event.actor, event.holder, event.action), (self.user, holder, InventoryEvent.Action.CHECKIN))

    def test_checklist_schedule_validation_permissions_and_removal(self):
        checklist = Checklist.objects.create(station=self.station, title="Woche")
        path = f"/api/v1/checklisten/{checklist.pk}/schedule/"
        due = timezone.now() - timedelta(days=1)
        plan = {"interval": "weekly", "due_next": due.isoformat()}
        self.assertEqual(self._json("put", path, plan).status_code, 200)
        for invalid in ({"interval": "yearly"}, {"interval": "daily", "due_next": "morgen"}):
            self.assertEqual(self._json("put", path, invalid).status_code, 422)
        membership = Membership.objects.filter(user=self.user)
        membership.update(role=Membership.Role.MEMBER)
        self.assertEqual(self._json("put", path, {"interval": "daily"}).status_code, 403)
        self.assertEqual(self._json("delete", path).status_code, 403)
        self.assertEqual(self.client.get(path, **self.auth).json(), {"ok": True, **plan, "overdue": True})
        membership.update(role=Membership.Role.SHIFT_LEAD)
        self.assertEqual(self._json("delete", path).status_code, 200)
        self.assertFalse(ChecklistSchedule.objects.filter(checklist=checklist).exists())
        self.assertEqual(
            self.client.get(path, **self.auth).json(), {"ok": True, "interval": "", "due_next": None, "overdue": False}
        )
        self.assertTrue(AuditEvent.objects.filter(action="checklist.schedule_removed", actor=self.user).exists())

    def test_member_can_borrow_but_cannot_manage_inventory_or_device_status(self):
        Membership.objects.filter(user=self.user).update(role=Membership.Role.MEMBER)
        device = StationAsset.objects.create(station=self.station, asset_id="funk", label="Funk", status="oob")
        key = InventoryItem.objects.create(station=self.station, item_id="bund", label="Bund", kind="key")
        for path, body in (
            ("assets/", {"label": "Neu"}),
            ("assets/funk/status/", {"status": "ready"}),
            ("inventory/", {"label": "Neu"}),
        ):
            with self.subTest(path=path):
                self.assertEqual(self._json("post", f"/api/v1/{path}", body).status_code, 403)
        self.assertEqual(StationAsset.objects.get(), device)
        device.refresh_from_db()
        self.assertEqual(device.status, StationAsset.Status.OOB)
        self.assertEqual(InventoryItem.objects.get(), key)
        for _ in range(2):
            borrowed = self._json("post", "/api/v1/inventory/bund/checkout/")
            self.assertEqual(borrowed.status_code, 200)
            self.assertEqual(borrowed.json()["holder"], self.user.username)
        self.assertEqual(InventoryEvent.objects.get(item=key).action, InventoryEvent.Action.CHECKOUT)

    def test_overdue_filter_excludes_closed_and_not_yet_due_defects(self):
        now = timezone.now()
        yesterday = now - timedelta(days=1)
        for title, status, due, priority in (
            ("Offen", "open", yesterday, "urgent"),
            ("Erledigt", "done", yesterday, "urgent"),
            ("Morgen", "open", now + timedelta(days=1), "urgent"),
            ("Normal", "open", yesterday, "normal"),
            ("Wartend", "waiting", yesterday, "urgent"),
        ):
            Defect.objects.create(
                station=self.station, created_by=self.user, title=title, status=status, due_at=due, priority=priority
            )
        filters = {"overdue": "1", "priority": "urgent"}
        result = self.client.get("/api/v1/defects/", filters, **self.auth).json()
        self.assertCountEqual([row["title"] for row in result["results"]], ["Offen", "Wartend"])
        result = self.client.get("/api/v1/defects/", {**filters, "status": "waiting"}, **self.auth).json()
        self.assertEqual([row["title"] for row in result["results"]], ["Wartend"])
