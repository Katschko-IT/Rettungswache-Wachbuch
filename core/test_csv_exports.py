"""CSV-Exporte dürfen keine Zelle ausliefern, die ein Tabellenprogramm als Formel ausführt."""

from __future__ import annotations

import csv
import io
import pathlib

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from core.app_labels import OWN_APP_LABELS
from core.csv_safety import safe_csv_writer
from core.fleet_models import Vehicle
from core.models import Membership, Station

ROOT = pathlib.Path(__file__).resolve().parents[1]
# Diese Dateien sichern ihre Zellen selbst (``_csv_cell``) bzw. schreiben nur die leere Importvorlage.
OWN_ESCAPING = {
    "core/checklists_views.py",
    "core/coffee_views.py",
    "core/masterdata_import.py",
    "core/csv_safety.py",
}


def rows(text):
    return list(csv.reader(io.StringIO(text), delimiter=";"))


class SafeCsvWriterTests(SimpleTestCase):
    def write(self, row):
        buffer = io.StringIO()
        safe_csv_writer(buffer, delimiter=";").writerow(row)
        return rows(buffer.getvalue())[0]

    def test_formula_like_text_gets_apostrophe(self):
        self.assertEqual(
            self.write(["=HYPERLINK(1)", "+49 5241", "-x", "@a", "\tb"]),
            ["'=HYPERLINK(1)", "'+49 5241", "'-x", "'@a", "'\tb"],
        )

    def test_plain_values_and_numbers_stay_unchanged(self):
        self.assertEqual(
            self.write(["RTW 1", -5, "-5", "-2,5", "+3.0", None, 12.5]),
            ["RTW 1", "-5", "-5", "-2,5", "+3.0", "", "12.5"],
        )


class ExportUsesSafeWriterTests(TestCase):
    def test_fleet_export_neutralises_formula_in_call_sign(self):
        station = Station.objects.create(name="RW Nord", slug="rw-nord", city="Nordstadt")
        user = User.objects.create_user("nfs", password="x-test-pass-123")
        Membership.objects.create(user=user, station=station, role=Membership.Role.MEMBER)
        Vehicle.objects.create(station=station, slug="boese", call_sign="=HYPERLINK(1)")
        self.client.force_login(user)

        response = self.client.get(reverse("fleet_export_csv"))

        self.assertEqual(response.status_code, 200)
        data = rows(response.content.decode("utf-8-sig"))
        self.assertEqual(data[1][0], "'=HYPERLINK(1)")
        # Genau ein BOM am Dateianfang, nicht vor jeder Zeile.
        self.assertEqual(response.content.count(b"\xef\xbb\xbf"), 1)
        self.assertTrue(response.content.startswith(b"\xef\xbb\xbf"))

    def test_no_export_writes_cells_with_the_plain_csv_writer(self):
        offenders = sorted(
            rel
            for label in OWN_APP_LABELS
            for path in (ROOT / label).rglob("*.py")
            if not path.name.startswith("test")
            and (rel := path.relative_to(ROOT).as_posix()) not in OWN_ESCAPING
            and "csv.writer(" in path.read_text(encoding="utf-8")
        )
        self.assertEqual(offenders, [])
