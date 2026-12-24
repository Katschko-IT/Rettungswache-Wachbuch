"""Prüfbericht 0.30 – Zugriff, sichtbare Daten, Zeitraum und reproduzierbarer Druck."""

import hashlib
import json
from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .audit_report import _year_start
from .fleet_models import DisinfectantMaster, DisinfectionLevel, DisinfectionProtocol, Vehicle
from .models import Membership, Station
from .mpg_models import DeviceRoutineCheck, DeviceTrainingRecord, MaintenanceLog, MedicalDevice
from .orga_models import SOPDocument, SOPReceipt, SOPRevision


class AuditReportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.station = Station.objects.create(name="Wache Süd", slug="sued")
        cls.other = Station.objects.create(name="Fremdwache", slug="fremd")
        cls.users = {}
        for role in Membership.Role:
            user = User.objects.create_user(username=f"konto-{role}")
            Membership.objects.create(station=cls.station, user=user, role=role)
            cls.users[role] = user
        cls.admin = cls.users[Membership.Role.ADMIN]
        cls.reader = cls.users[Membership.Role.MEMBER]
        cls.device = MedicalDevice.objects.create(
            station=cls.station,
            slug="geraet",
            name="Gerät <B>",
            location="Schrank-XY",
            inventory_number="INV-172",
            next_stk_date=date(2026, 3, 5),
            notes="Vertraulicher Befund",
        )
        cls.vehicle = Vehicle.objects.create(
            station=cls.station,
            slug="auto",
            call_sign="RTW-XYZ",
            next_hu_date=date(2026, 3, 1),
        )
        cls.agent = DisinfectantMaster.objects.create(station=cls.station, name="Mittel-XY")
        cls.level = DisinfectionLevel.objects.create(station=cls.station, name="Stufe-XY", disinfectant=cls.agent)
        cls.doc = SOPDocument.objects.create(
            station=cls.station,
            slug="pflicht",
            title="Interner Titel",
            doc_number="DA-XY",
            created_by=cls.admin,
            review_due_date=date(2026, 3, 31),
        )
        cls.revision = SOPRevision.objects.create(sop=cls.doc, content_markdown="Vertraulicher Inhalt")
        cls.url = reverse("audit_report")
        cls.period = {"von": "2026-03-01", "bis": "2026-03-31"}

    def setUp(self):
        self.client.force_login(self.admin)

    def report(self):
        response = self.client.get(self.url, self.period)
        self.assertEqual(response.status_code, 200)
        return response

    def test_only_admin_and_auditor_can_print(self):
        self.client.logout()
        self.assertRedirects(
            self.client.get(self.url), f"{reverse('login')}?next={self.url}", fetch_redirect_response=False
        )
        for role, user in self.users.items():
            with self.subTest(role=role):
                self.client.force_login(user)
                if role in {Membership.Role.ADMIN, Membership.Role.AUDITOR}:
                    self.assertContains(self.client.get(reverse("audit_log")), self.url)
                    response = self.report()
                    self.assertContains(response, "data-print")
                    self.assertIn("no-store", response["Cache-Control"])
                    self.assertEqual(self.client.post(self.url).status_code, 405)
                else:
                    self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_default_period_and_invalid_dates(self):
        self.assertEqual(_year_start(date(2024, 2, 29)), date(2023, 3, 1))
        Station.objects.filter(pk=self.station.pk).update(timezone_name="Asia/Tokyo")
        with patch("core.audit_report.timezone.now", return_value=datetime(2026, 6, 30, 17, 45, tzinfo=UTC)):
            response = self.client.get(self.url)
        self.assertContains(response, "2025-07-02 – 2026-07-01")
        self.assertContains(response, "01.07.2026 02:45:00")
        self.assertContains(response, "Asia/Tokyo")
        for start, end in (("2026-02-29", "2026-03-01"), ("2026-03-02", "2026-03-01"), ("0001-01-01", "9999-12-31")):
            response = self.client.get(self.url, {"von": start, "bis": end})
            self.assertNotContains(response, "INV-172", status_code=400)
            self.assertNotContains(response, "data-print", status_code=400)

    def test_evidence_by_event_time_with_backfill_and_cancellation(self):
        # Berliner Mitternacht vor und nach der Umstellung auf Sommerzeit.
        start = datetime(2026, 2, 28, 23, tzinfo=UTC)
        end = datetime(2026, 3, 31, 22, tzinfo=UTC)
        check = DeviceRoutineCheck.objects.create(
            station=self.station,
            device=self.device,
            performed_by=self.reader,
            is_paper_backfill=True,
            occurred_at=start,
        )
        DeviceRoutineCheck.objects.create(
            station=self.station,
            device=self.device,
            performed_by=self.reader,
            is_cancellation=True,
            cancels_check=check,
        )
        for event in (start - timedelta(seconds=1), end - timedelta(seconds=1), end):
            DisinfectionProtocol.objects.create(
                station=self.station,
                vehicle=self.vehicle,
                disinfectant=self.agent,
                performed_by=self.reader,
                started_at=end + timedelta(hours=1),
                occurred_at=event,
                is_paper_backfill=True,
                lock_timer_applied=False,
            )
        DeviceTrainingRecord.objects.create(
            station=self.station,
            device=self.device,
            trainee=self.reader,
            trained_at=date(2026, 3, 31),
        )
        for day in (date(2026, 2, 28), date(2026, 3, 1), date(2026, 4, 1)):
            MaintenanceLog.objects.create(
                station=self.station,
                device=self.device,
                created_by=self.admin,
                performed_at=day,
                kind=MaintenanceLog.Kind.REPAIR,
                passed=False,
                findings="Privater Befund",
            )
        response = self.report()
        for label in (
            "MP-Buch",
            "Bestandsverzeichnis",
            "Desinfektionsnachweise",
            "Fristen",
            "Lesequote der Dienstanweisungen",
            "Storniert",
            "Einweisung",
            "2026-03-31T23:59:59+02:00",
        ):
            self.assertContains(response, label)
        self.assertContains(response, "Nachtrag vom Papierbogen", count=2)
        self.assertContains(response, "Instandsetzung", count=1)
        self.assertContains(response, "Mittel-XY", count=1)
        self.assertNotContains(response, "Privater Befund")

    def test_auditor_gets_no_operational_free_text_or_disinfection_details(self):
        DisinfectionProtocol.objects.create(
            station=self.station,
            vehicle=self.vehicle,
            disinfectant=self.agent,
            level=self.level,
            exposure_minutes=47,
            started_at=datetime(2026, 3, 4, tzinfo=UTC),
            performed_by=self.reader,
        )
        response = self.report()
        self.assertContains(response, "Gerät &lt;B&gt;")
        self.assertContains(response, "Stufe-XY")
        self.assertContains(response, "<td>47</td>")
        self.client.force_login(self.users[Membership.Role.AUDITOR])
        response = self.report()
        for hidden in (
            "Gerät &lt;B&gt;",
            "INV-172",
            "Schrank-XY",
            "RTW-XYZ",
            "Mittel-XY",
            "Stufe-XY",
            "Einwirkzeit",
            "<td>47</td>",
            "Vertraulicher",
            "Interner Titel",
            "DA-XY",
        ):
            self.assertNotContains(response, hidden)
        self.assertContains(response, f"<td>#{self.device.pk}</td>")
        self.assertContains(response, "STK")
        MedicalDevice.objects.filter(pk=self.device.pk).update(name="Anderer Name")
        self.assertEqual(response.context["checksum"], self.report().context["checksum"])

    def test_deadlines_include_both_bounds_and_use_reminder_rules(self):
        deadlines = self.report().context["report"]["tables"][3]
        self.assertIn(("2026-03-01", "HU", "RTW-XYZ"), deadlines.rows)
        self.assertIn(("2026-03-31", "STK", "Gerät <B>"), deadlines.rows)
        self.assertIn(("2026-03-31", "QM-Überprüfung", "DA-XY"), deadlines.rows)
        response = self.client.get(self.url, {"von": "2026-03-02", "bis": "2026-03-30"})
        self.assertEqual(
            response.context["report"]["tables"][3].rows,
            [("2026-03-01", "HU (vor dem Zeitraum fällig)", "RTW-XYZ")],
        )

    def test_deadline_overdue_since_before_the_default_period_is_listed(self):
        due = timezone.localdate() - timedelta(days=430)
        Vehicle.objects.filter(pk=self.vehicle.pk).update(next_hu_date=due)
        for role, name in (
            (Membership.Role.ADMIN, self.vehicle.call_sign),
            (Membership.Role.AUDITOR, f"#{self.vehicle.pk}"),
        ):
            with self.subTest(role=role):
                self.client.force_login(self.users[role])
                deadlines = self.client.get(self.url).context["report"]["tables"][3]
                self.assertIn((str(due), "HU (vor dem Zeitraum fällig)", name), deadlines.rows)

    def test_reading_counts_only_target_current_revision_and_station_in_period(self):
        Station.objects.filter(pk=self.station.pk).update(sop_receipt_names_agreed=True)
        other_reader = User.objects.create_user(username="nicht-im-bericht", first_name="Lesername")
        Membership.objects.create(
            station=self.station, user=other_reader, role=Membership.Role.MEMBER, is_fleet_lead=True
        )
        Membership.objects.filter(user=self.reader).update(is_fleet_lead=True)
        self.doc.target_role = Membership.Role.MEMBER
        self.doc.target_function = "fleet"
        self.doc.save()
        latest = SOPRevision.objects.create(sop=self.doc, version_label="2.0", content_markdown="Zweite Fassung")
        inside = datetime(2026, 3, 3, tzinfo=UTC)
        for user, revision, station, when in (
            (self.reader, latest, self.station, inside),
            (self.admin, latest, self.station, inside),
            (other_reader, self.revision, self.station, inside),
            (other_reader, latest, self.other, inside),
        ):
            SOPReceipt.objects.create(station=station, sop=self.doc, revision=revision, user=user, acknowledged_at=when)
        response = self.report()
        self.assertEqual(
            response.context["report"]["tables"][-1].rows, [("DA-XY · Interner Titel", "2.0", "1", "2", "50 %")]
        )
        for hidden in ("Lesername", "nicht-im-bericht", "konto-member", "Zweite Fassung", "Fremdwache"):
            self.assertNotContains(response, hidden)
        response = self.client.get(self.url, {"von": "2026-03-04", "bis": "2026-03-31"})
        self.assertContains(response, "<td>0 %</td>")

    def test_retired_devices_keep_their_history_without_open_deadlines(self):
        Station.objects.filter(pk=self.station.pk).update(orga_enabled=False, fleet_enabled=False)
        MedicalDevice.objects.filter(pk=self.device.pk).update(
            current_status=MedicalDevice.Status.DECOMMISSIONED,
            decommissioned_at=date(2026, 3, 10),
        )
        MaintenanceLog.objects.create(
            station=self.station,
            device=self.device,
            created_by=self.admin,
            performed_at=date(2026, 3, 3),
            kind=MaintenanceLog.Kind.INSPECTION,
        )
        response = self.report()
        self.assertContains(response, "Herstellerwartung")
        self.assertContains(response, "INV-172")
        self.assertContains(response, "2026-03-10")
        self.assertEqual(response.context["report"]["tables"][-1].rows, [])

    def test_modules_and_foreign_records_are_excluded(self):
        MedicalDevice.objects.create(station=self.other, name="Fremdgerät", slug="fremd")
        self.assertNotContains(self.report(), "Fremdgerät")
        Station.objects.filter(pk=self.station.pk).update(mpg_enabled=False, fleet_enabled=False, orga_enabled=False)
        tables = self.report().context["report"]["tables"]
        self.assertEqual([(t.title, t.rows) for t in tables], [("Fristen", [])])

    def test_checksum_is_sha256_of_printed_data_independent_of_generation_time(self):
        first = self.report()
        checksum = first.context["checksum"]
        data = first.context["report"]
        self.assertContains(first, f"<code>{checksum}</code>")
        canonical = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        self.assertEqual(checksum, hashlib.sha256(canonical.encode()).hexdigest())
        for table in data["tables"]:
            self.assertEqual(table.rows, sorted(table.rows))
            for row in table.rows:
                self.assertEqual(len(row), len(table.columns))
        with patch("core.audit_report.timezone.now", return_value=timezone.now() + timedelta(hours=1)):
            second = self.report()
        self.assertNotEqual(first.context["generated_at"], second.context["generated_at"])
        self.assertEqual(second.context["checksum"], checksum)
        MedicalDevice.objects.filter(pk=self.device.pk).update(inventory_number="INV-173")
        changed = self.report()
        self.assertContains(changed, "INV-173")
        self.assertNotEqual(changed.context["checksum"], checksum)

    def test_english_report_and_page_numbers(self):
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "en"
        response = self.report()
        self.assertContains(response, "Inspection report")
        self.assertContains(response, "core/audit_report.css")
        css = (settings.BASE_DIR / "core/static/core/audit_report.css").read_text()
        for rule in ("@media print", "@page", "@bottom-right", "counter(page)", "counter(pages)"):
            self.assertIn(rule, css)
