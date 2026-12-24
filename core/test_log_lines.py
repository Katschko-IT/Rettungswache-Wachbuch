from __future__ import annotations

from django.test import RequestFactory, SimpleTestCase

from core.errors import json_error


class LogLineTests(SimpleTestCase):
    def test_line_breaks_in_the_address_cannot_fake_a_log_line(self):
        request = RequestFactory().get("/api/v1/x%0d%0aapi_error%20code=gefaelscht")
        self.assertIn("\n", request.path)
        with self.assertLogs("wachbuch.errors", level="WARNING") as logs:
            json_error(request, "not_found", status=404, log=True)
        self.assertEqual(len(logs.records), 1)
        self.assertNotRegex(logs.records[0].getMessage(), r"[\r\n]")
