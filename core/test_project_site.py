"""Die Seitentests der Projektseite (site/tests/check_site.py) auch in der
Django-Testsuite: pages.yml prüft erst nach dem Merge auf main, CI schon im
Pull Request. Nach #123 war das Pages-Deployment so tagelang unbemerkt rot."""

import importlib.util
import json
from pathlib import Path

from django.test import SimpleTestCase

from core import operator_file
from core.site_profile import SiteProfile

_PATH = Path(__file__).resolve().parents[1] / "site" / "tests" / "check_site.py"
_SPEC = importlib.util.spec_from_file_location("wachwerk_check_site", _PATH)
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)

ProjectSiteIntegrityTests = _MODULE.TestSiteIntegrity
ProjectSiteEnglishTests = _MODULE.TestEnglishSite
ProjectSitePagesTests = _MODULE.TestAllPages
ProjectSiteOperatorDetailsTests = _MODULE.TestOperatorDetails


class OperatorFileParityTests(SimpleTestCase):
    """site/build.py liest dieselbe Datei ohne Django: Beide müssen sie gleich verstehen."""

    build = _MODULE.build

    def test_same_fields_and_limits(self):
        for name in (
            "FORMAT",
            "MAX_BYTES",
            "PROFILE_FIELDS",
            "URL_FIELDS",
            "SITE_FIELDS",
            "MULTILINE_FIELDS",
            "MAX_CONTACT_HINT",
            "MAX_LOG_DAYS",
            "WEBSITE_HOSTINGS",
        ):
            self.assertEqual(getattr(self.build, name), getattr(operator_file, name), name)
        self.assertEqual(self.build.SERVER_LOCATIONS, tuple(SiteProfile.ServerLocation.values))
        for name, limit in self.build.MAX_LENGTH.items():
            self.assertEqual(limit, SiteProfile._meta.get_field(name).max_length, name)

    def test_same_answer_for_the_same_file(self):
        sample = {"format": 1, **self.build.SAMPLE}
        files = [
            json.dumps(sample).encode(),
            json.dumps(sample).encode("utf-8-sig"),
            json.dumps({**sample, "format": 2}).encode(),
            json.dumps({**sample, "Stadt": "x"}).encode(),
            json.dumps({**sample, "city": 5}).encode(),
            json.dumps({**sample, "city": "a\nb"}).encode(),
            json.dumps({**sample, "public_site": "ja"}).encode(),
            b'{"format": 1, "city": "a", "city": "b"}',
            b"[]",
            b"{",
            b"\xff",
            b" " * (operator_file.MAX_BYTES + 1),
        ]
        for raw in files:
            with self.subTest(raw=raw[:60]):
                try:
                    expected = operator_file.parse(raw)
                except operator_file.OperatorFileError as error:
                    with self.assertRaises(self.build.SiteError) as caught:
                        self.build.parse(raw)
                    self.assertEqual(list(caught.exception.problems), list(error.problems))
                else:
                    self.assertEqual(self.build.parse(raw), expected)
