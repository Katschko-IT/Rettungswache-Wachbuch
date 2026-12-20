"""Übergabe mit offenen Punkten für die Folgeschicht und Rückbestätigung (Roadmap 0.30)."""

from __future__ import annotations

from datetime import timedelta

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, connection
from django.test import RequestFactory, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from core.api.views import DEFAULT_MOBILE_SCOPES, hash_api_token
from core.fleet_models import Vehicle, VehicleHandover
from core.models import ApiToken, AuditEvent, HandoverEntry, HandoverRevision, Membership, Station
from core.shift_band import previous_shift_open_items
from core.terminal import COOKIE_NAME, create_terminal_device, set_station_code
from core.views import handover_detail
from core.wachalltag_models import Defect, HandoverResponse

PASSWORD = "test-password-12345"


class HandoverOpenItemsBase(TestCase):
    def setUp(self):
        self.station = Station.objects.create(name="Wache Nord", slug="wache-nord", fleet_enabled=True)
        self.other_station = Station.objects.create(name="Wache Süd", slug="wache-sued", fleet_enabled=True)
        self.author = User.objects.create_user("vorschicht", password=PASSWORD, first_name="Vera")
        self.next_shift = User.objects.create_user("folgeschicht", password=PASSWORD, first_name="Felix")
        self.stranger = User.objects.create_user("fremde-wache", password=PASSWORD, first_name="Fina")
        self.auditor = User.objects.create_user("pruefer", password=PASSWORD, first_name="Paul")
        Membership.objects.create(user=self.author, station=self.station, role=Membership.Role.SHIFT_LEAD)
        Membership.objects.create(user=self.next_shift, station=self.station, role=Membership.Role.MEMBER)
        Membership.objects.create(user=self.stranger, station=self.other_station, role=Membership.Role.ADMIN)
        Membership.objects.create(user=self.auditor, station=self.station, role=Membership.Role.AUDITOR)

    def _handover(self, station=None, author=None, **kwargs):
        values = {
            "station": station or self.station,
            "author": author or self.author,
            "category": HandoverEntry.Category.STATION,
            "priority": HandoverEntry.Priority.IMPORTANT,
            "title": "Offener Punkt",
            "details": "Bitte prüfen.",
        }
        values.update(kwargs)
        return HandoverEntry.objects.create(**values)

    def _vehicle(self, station=None, slug="rtw-1", call_sign="RTW 1", **kwargs):
        values = {"station": station or self.station, "slug": slug, "call_sign": call_sign, "license_plate": "N-RD 1"}
        values.update(kwargs)
        return Vehicle.objects.create(**values)

    def _vehicle_handover(self, vehicle, *, hours_ago=2, is_paper_backfill=False):
        vh = VehicleHandover.objects.create(
            station=vehicle.station,
            vehicle=vehicle,
            crew_member=self.author,
            mileage=10000,
            is_paper_backfill=is_paper_backfill,
            occurred_at=(timezone.now() - timedelta(hours=hours_ago)).replace(second=0, microsecond=0)
            if is_paper_backfill
            else None,
        )
        if not is_paper_backfill:
            VehicleHandover.objects.filter(pk=vh.pk).update(
                performed_at=timezone.now() - timedelta(hours=hours_ago),
            )
            vh.refresh_from_db()
        return vh

    def _defect(self, vehicle, *, hours_ago=1, status=Defect.Status.OPEN, **kwargs):
        values = {
            "station": vehicle.station,
            "title": "Blaulicht ohne Funktion",
            "vehicle": vehicle,
            "category": Defect.Category.VEHICLE,
            "priority": Defect.Priority.URGENT,
            "status": status,
            "created_by": self.author,
        }
        values.update(kwargs)
        defect = Defect.objects.create(**values)
        Defect.objects.filter(pk=defect.pk).update(created_at=timezone.now() - timedelta(hours=hours_ago))
        defect.refresh_from_db()
        return defect


class OpenForNextShiftTests(HandoverOpenItemsBase):
    def test_create_and_edit_flag_creates_revision_and_structured_audit(self):
        self.client.force_login(self.author)
        response = self.client.post(
            reverse("handover_create"),
            {
                "category": HandoverEntry.Category.MATERIAL,
                "priority": HandoverEntry.Priority.IMPORTANT,
                "title": "Sauerstoff nachfüllen",
                "details": "Reserveflasche im Lager prüfen.",
                "open_for_next_shift": "on",
            },
        )
        self.assertEqual(response.status_code, 302)
        handover = HandoverEntry.objects.get(title="Sauerstoff nachfüllen")
        self.assertTrue(handover.open_for_next_shift)
        first_rev = HandoverRevision.objects.get(handover=handover, version=1)
        self.assertTrue(first_rev.snapshot["open_for_next_shift"])
        created_audit = AuditEvent.objects.get(action="handover.created", object_id=str(handover.pk))
        self.assertIn("open_for_next_shift", created_audit.metadata["fields"])

        response = self.client.post(
            reverse("handover_edit", args=[handover.pk]),
            {
                "category": HandoverEntry.Category.MATERIAL,
                "priority": HandoverEntry.Priority.IMPORTANT,
                "title": "Sauerstoff nachfüllen",
                "details": "Reserveflasche im Lager prüfen.",
            },
        )
        self.assertEqual(response.status_code, 302)
        handover.refresh_from_db()
        self.assertFalse(handover.open_for_next_shift)
        self.assertEqual(handover.version, 2)
        second_rev = HandoverRevision.objects.get(handover=handover, version=2)
        self.assertFalse(second_rev.snapshot["open_for_next_shift"])
        updated_audit = AuditEvent.objects.get(action="handover.content_updated", object_id=str(handover.pk))
        self.assertEqual(
            updated_audit.metadata["changes"]["open_for_next_shift"],
            {"from": True, "to": False},
        )

    def test_previous_shift_section_shows_marked_open_handovers_and_hides_done_and_self(self):
        carry = self._handover(title="Tor prüfen", open_for_next_shift=True)
        done = self._handover(title="Schon erledigt", open_for_next_shift=True, status=HandoverEntry.Status.DONE)
        plain = self._handover(title="Nur Info", open_for_next_shift=False)
        foreign = self._handover(
            station=self.other_station, author=self.stranger, title="Fremdpunkt", open_for_next_shift=True
        )

        self.client.force_login(self.next_shift)
        list_page = self.client.get(reverse("handover_list"))
        self.assertEqual(list_page.status_code, 200)
        self.assertContains(list_page, "Von der Vorschicht offen")
        self.assertContains(list_page, "Tor prüfen")
        self.assertContains(list_page, "Offen für Folgeschicht")
        self.assertNotContains(list_page, foreign.title)
        self.assertEqual([h.pk for h in list_page.context["previous_open"]["handovers"]], [carry.pk])

        # Archiv blendet „Von der Vorschicht offen“ aus; eigene Detailseite schließt sich selbst aus.
        archive = self.client.get(reverse("handover_list") + "?ansicht=archiv")
        self.assertIsNone(archive.context["previous_open"])
        self.assertContains(archive, done.title)

        detail_plain = self.client.get(reverse("handover_detail", args=[plain.pk]))
        self.assertContains(detail_plain, "Von der Vorschicht offen")
        self.assertEqual([h.pk for h in detail_plain.context["previous_open"]["handovers"]], [carry.pk])

        detail_carry = self.client.get(reverse("handover_detail", args=[carry.pk]))
        self.assertContains(detail_carry, "Offen für die Folgeschicht")
        self.assertEqual(detail_carry.context["previous_open"]["handovers"], [])
        self.assertNotContains(detail_carry, "Von der Vorschicht offen")

    def test_vehicle_handover_defects_are_linked_and_filtered(self):
        rtw1 = self._vehicle(slug="rtw-1", call_sign="RTW 1")
        rtw_old = self._vehicle(slug="rtw-alt", call_sign="RTW Alt", license_plate="N-RD 2")
        rtw_retired = self._vehicle(slug="rtw-ad", call_sign="RTW AD", license_plate="N-RD 3", is_active=False)
        rtw_no_vh = self._vehicle(slug="rtw-ohne", call_sign="RTW Ohne", license_plate="N-RD 4")
        rtw_foreign = self._vehicle(station=self.other_station, slug="rtw-fremd", call_sign="RTW Fremd")

        self._vehicle_handover(rtw1, hours_ago=3)
        self._vehicle_handover(rtw_old, hours_ago=30)
        self._vehicle_handover(rtw_retired, hours_ago=2)
        self._vehicle_handover(rtw_foreign, hours_ago=2)
        # Nachgetragene Fahrzeugübernahme vor 3 Tagen zählt nicht zur letzten Schicht.
        rtw_backfill = self._vehicle(slug="rtw-bf", call_sign="RTW BF", license_plate="N-RD 5")
        self._vehicle_handover(rtw_backfill, hours_ago=72, is_paper_backfill=True)

        visible = self._defect(rtw1, hours_ago=1, title="Heckklappe klemmt")
        self._defect(rtw1, hours_ago=1, status=Defect.Status.DONE, title="Bereits behoben")
        self._defect(rtw1, hours_ago=30, title="Alter Fahrzeugmangel")
        self._defect(rtw_old, hours_ago=1, title="Ohne junge Übernahme")
        self._defect(rtw_retired, hours_ago=1, title="Außer Betrieb")
        self._defect(rtw_no_vh, hours_ago=1, title="Gar keine Übernahme")
        self._defect(rtw_foreign, hours_ago=1, title="Fremder Mangel")
        self._defect(rtw_backfill, hours_ago=1, title="Alter Nachtrag")

        current = self._handover(title="Tagesübergabe")
        self.client.force_login(self.next_shift)
        page = self.client.get(reverse("handover_detail", args=[current.pk]))
        self.assertEqual([d.pk for d in page.context["previous_open"]["vehicle_defects"]], [visible.pk])
        self.assertContains(page, "Von der Vorschicht offen")
        self.assertContains(page, reverse("defect_detail_web", args=[visible.pk]))
        self.assertContains(page, "Heckklappe klemmt")
        for excluded in (
            "Bereits behoben",
            "Alter Fahrzeugmangel",
            "Ohne junge Übernahme",
            "Außer Betrieb",
            "Gar keine Übernahme",
            "Fremder Mangel",
            "Alter Nachtrag",
        ):
            self.assertNotContains(page, excluded)

        # Bei ausgeschaltetem Fuhrparkmodul erscheinen keine Fahrzeugmängel.
        self.station.fleet_enabled = False
        self.station.save(update_fields=["fleet_enabled"])
        self.assertEqual(previous_shift_open_items(self.station)["vehicle_defects"], [])


class HandoverResponseTests(HandoverOpenItemsBase):
    def setUp(self):
        super().setUp()
        self.handover = self._handover(title="Funkgerät 2 lädt nicht")
        self.url = reverse("handover_detail", args=[self.handover.pk])

    def test_question_and_understood_flow_visible_to_outgoing_shift_without_audit_freetext(self):
        self.client.force_login(self.next_shift)
        secret_question = "Ist Ersatzgerät im Fach B verfügbar?"

        bad_q = self.client.post(self.url, {"action": "respond", "kind": "question", "note": "   "})
        self.assertEqual(bad_q.status_code, 200)
        self.assertFalse(HandoverResponse.objects.exists())
        self.assertContains(bad_q, "Bitte die Rückfrage kurz formulieren.")

        bad_u = self.client.post(self.url, {"action": "respond", "kind": "understood", "note": "Doch noch Frage"})
        self.assertEqual(bad_u.status_code, 200)
        self.assertFalse(HandoverResponse.objects.exists())

        ok_q = self.client.post(self.url, {"action": "respond", "kind": "question", "note": secret_question})
        self.assertRedirects(ok_q, self.url)
        self.assertEqual(HandoverResponse.objects.filter(handover=self.handover).count(), 1)

        # Vorschicht sieht die Rückfrage samt Text und im Listen-Eintrag als Kennzeichnung.
        self.client.force_login(self.author)
        author_detail = self.client.get(self.url)
        self.assertContains(author_detail, secret_question)
        self.assertContains(author_detail, "Felix")
        self.assertContains(author_detail, "Rückfrage")
        self.assertNotContains(author_detail, "Rückbestätigung speichern")
        author_list = self.client.get(reverse("handover_list"))
        self.assertContains(author_list, "Rückfrage")

        # Audit enthält keinen Freitext.
        audit_row = AuditEvent.objects.get(action="handover.responded", object_id=str(self.handover.pk))
        self.assertEqual(audit_row.metadata, {"handover": self.handover.pk, "kind": "question"})
        self.assertNotIn(secret_question, str(audit_row.metadata))

        # Später folgt ein „Verstanden“ als neue append-only-Zeile.
        self.client.force_login(self.next_shift)
        ok_u = self.client.post(self.url, {"action": "respond", "kind": "understood", "note": ""})
        self.assertRedirects(ok_u, self.url)
        responses = list(HandoverResponse.objects.filter(handover=self.handover))
        self.assertEqual([r.kind for r in responses], ["question", "understood"])

        list_after = self.client.get(reverse("handover_list"))
        self.assertContains(list_after, "Verstanden")

    def test_author_cannot_confirm_own_handover(self):
        self.client.force_login(self.author)
        response = self.client.post(self.url, {"action": "respond", "kind": "understood", "note": ""})
        self.assertRedirects(response, self.url)
        self.assertFalse(HandoverResponse.objects.exists())

    def test_cross_station_respond_is_refused(self):
        self.client.force_login(self.stranger)
        response = self.client.post(self.url, {"action": "respond", "kind": "question", "note": "Fremd"})
        self.assertEqual(response.status_code, 404)
        self.assertFalse(HandoverResponse.objects.exists())

    def test_auditor_cannot_view_or_respond(self):
        HandoverResponse.objects.create(
            station=self.station,
            handover=self.handover,
            user=self.next_shift,
            kind=HandoverResponse.Kind.QUESTION,
            note="Vertraulicher Hinweis",
        )
        self.client.force_login(self.auditor)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, {"action": "respond", "kind": "understood"}).status_code, 403)

    @override_settings(TERMINAL_ENABLED=True, TERMINAL_IDLE_SECONDS=120)
    def test_terminal_service_account_cannot_respond_and_gets_no_fleet_links(self):
        rtw1 = self._vehicle(slug="rtw-term", call_sign="RTW Term")
        self._vehicle_handover(rtw1, hours_ago=1)
        defect = self._defect(rtw1, hours_ago=1, title="Scheibenwischer defekt")

        service = set_station_code(self.station, "4827", set_by=self.author).service_user
        request_post = RequestFactory().post(self.url, {"action": "respond", "kind": "understood"})
        request_post.user = service
        with self.assertRaises(PermissionDenied):
            handover_detail(request_post, pk=self.handover.pk)
        self.assertFalse(HandoverResponse.objects.filter(user=service).exists())

        terminal, raw = create_terminal_device(self.station, label="Halle", created_by=self.author)
        self.client.cookies[COOKIE_NAME] = raw
        unlock = self.client.post(reverse("terminal_home"), {"code": "4827"})
        self.assertEqual(unlock.status_code, 302)
        self.assertEqual(self.client.session.get("terminal_id"), terminal.pk)
        page = self.client.get(self.url)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, reverse("defect_detail_web", args=[defect.pk]))
        self.assertNotContains(page, "/fuhrpark/")
        self.assertNotContains(page, "Rückbestätigung speichern")
        blocked_post = self.client.post(self.url, {"action": "respond", "kind": "understood"})
        self.assertEqual(blocked_post.status_code, 403)
        self.assertFalse(HandoverResponse.objects.filter(user=service).exists())

    def test_model_enforces_station_match_and_note_kind_constraint(self):
        with self.assertRaises(ValidationError):
            HandoverResponse.objects.create(
                station=self.other_station,
                handover=self.handover,
                user=self.stranger,
                kind=HandoverResponse.Kind.UNDERSTOOD,
            )
        with self.assertRaises(ValidationError):
            HandoverResponse.objects.create(
                station=self.station,
                handover=self.handover,
                user=self.next_shift,
                kind=HandoverResponse.Kind.QUESTION,
                note="   ",
            )
        with self.assertRaises(ValidationError):
            HandoverResponse.objects.create(
                station=self.station,
                handover=self.handover,
                user=self.next_shift,
                kind=HandoverResponse.Kind.UNDERSTOOD,
                note="Nicht erlaubt",
            )
        # Datenbank-CheckConstraint greift auch bei bulk_create (umgeht save()).
        with self.assertRaises(IntegrityError):
            HandoverResponse.objects.bulk_create(
                [
                    HandoverResponse(
                        station=self.station,
                        handover=self.handover,
                        user=self.next_shift,
                        kind=HandoverResponse.Kind.QUESTION,
                        note="",
                    ),
                ]
            )


class HandoverOpenItemsApiTests(HandoverOpenItemsBase):
    def setUp(self):
        super().setUp()
        raw = "wb_test_handover_open_items_token_123456"
        ApiToken.objects.create(
            user=self.next_shift,
            label="Test",
            token_prefix=raw[:11],
            token_hash=hash_api_token(raw),
            scopes=list(DEFAULT_MOBILE_SCOPES),
            expires_at=timezone.now() + timedelta(days=1),
        )
        self.auth = {"HTTP_AUTHORIZATION": f"Token {raw}"}

    def test_api_reads_open_items_vehicle_defects_and_responses(self):
        carry = self._handover(title="Prüfauftrag", open_for_next_shift=True)
        current = self._handover(title="Aktuelle Übergabe")
        HandoverResponse.objects.create(
            station=self.station,
            handover=current,
            user=self.next_shift,
            kind=HandoverResponse.Kind.QUESTION,
            note="Wann erledigt?",
        )
        rtw = self._vehicle(slug="rtw-api", call_sign="RTW API")
        self._vehicle_handover(rtw, hours_ago=1)
        defect = self._defect(rtw, hours_ago=1, title="API-Mangel")

        foreign_carry = self._handover(
            station=self.other_station,
            author=self.stranger,
            title="Geheim",
            open_for_next_shift=True,
        )

        list_data = self.client.get("/api/v1/handovers/", **self.auth).json()
        self.assertTrue(list_data["ok"])
        by_id = {item["id"]: item for item in list_data["results"]}
        self.assertTrue(by_id[carry.pk]["open_for_next_shift"])
        self.assertFalse(by_id[current.pk]["open_for_next_shift"])
        self.assertEqual([h["id"] for h in list_data["open_from_previous_shift"]["handovers"]], [carry.pk])
        self.assertEqual([d["id"] for d in list_data["open_from_previous_shift"]["vehicle_defects"]], [defect.pk])
        self.assertNotIn(foreign_carry.pk, [h["id"] for h in list_data["open_from_previous_shift"]["handovers"]])

        detail_data = self.client.get(f"/api/v1/handovers/{current.pk}/", **self.auth).json()
        self.assertEqual([h["id"] for h in detail_data["open_from_previous_shift"]["handovers"]], [carry.pk])
        self.assertEqual([d["id"] for d in detail_data["open_from_previous_shift"]["vehicle_defects"]], [defect.pk])
        self.assertEqual(len(detail_data["responses"]), 1)
        self.assertEqual(detail_data["responses"][0]["kind"], "question")
        self.assertEqual(detail_data["responses"][0]["note"], "Wann erledigt?")
        self.assertEqual(detail_data["responses"][0]["by"], self.next_shift.username)


class HandoverOpenItemsQueryCountTests(HandoverOpenItemsBase):
    def test_handover_list_and_detail_queries_stay_constant(self):
        self.client.force_login(self.next_shift)
        first = self._handover(title="Erste", open_for_next_shift=True)
        rtw = self._vehicle(slug="rtw-q", call_sign="RTW Q")
        self._vehicle_handover(rtw, hours_ago=1)
        self._defect(rtw, hours_ago=1, title="Mangel 1")
        HandoverResponse.objects.create(
            station=self.station,
            handover=first,
            user=self.next_shift,
            kind=HandoverResponse.Kind.QUESTION,
            note="Frage 1",
        )

        def measure(url):
            with CaptureQueriesContext(connection) as ctx:
                response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            return len(ctx)

        list_url = reverse("handover_list")
        detail_url = reverse("handover_detail", args=[first.pk])
        list_before = measure(list_url)
        detail_before = measure(detail_url)

        for idx in range(5):
            extra = self._handover(title=f"Extra {idx}", open_for_next_shift=True)
            self._defect(rtw, hours_ago=1, title=f"Mangel extra {idx}")
            HandoverResponse.objects.create(
                station=self.station,
                handover=extra,
                user=self.next_shift,
                kind=HandoverResponse.Kind.UNDERSTOOD,
            )
            HandoverResponse.objects.create(
                station=self.station,
                handover=first,
                user=self.next_shift,
                kind=HandoverResponse.Kind.QUESTION,
                note=f"Frage extra {idx}",
            )

        self.assertEqual(measure(list_url), list_before)
        self.assertEqual(measure(detail_url), detail_before)
