"""Wachenterminal: QR „Im Browser anmelden“, Darstellungsgröße, Leisten und Fotos."""

from __future__ import annotations

import re
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from PIL import Image

from . import terminal_views
from .models import Membership
from .public_url import configured_origin
from .terminal import SIZE_COOKIE, SIZE_STEPS
from .test_terminal import TerminalTestCase

BASE = Path(settings.BASE_DIR)
CSS = BASE / "core" / "static" / "core"
PUBLIC = "https://wache.example.org"
NOT_PUBLIC = (
    "",
    "wache.example.org",
    "http://localhost:8090",
    "http://LOCALHOST",
    "http://kiosk.localhost",
    "http://127.0.0.1:8090",
    "http://127.0.1.1",
    "http://[::1]:8090",
    "http://0.0.0.0:8090",
)


class WebLoginQrTests(TerminalTestCase):
    def setUp(self):
        super().setUp()
        self.use_terminal()

    @override_settings(SITE_URL=PUBLIC)
    def test_lock_screen_offers_the_code_next_to_the_app_code(self):
        response = self.client.get(reverse("terminal_home"))
        self.assertContains(response, "Im Browser anmelden")
        self.assertContains(response, reverse("terminal_web_qr"))
        self.assertContains(response, reverse("terminal_connect_qr"))

    @override_settings(SITE_URL=PUBLIC + "/")
    def test_code_holds_only_the_public_login_address(self):
        with mock.patch("core.terminal_views._qr_png", wraps=terminal_views._qr_png) as png:
            response = self.client.get(reverse("terminal_web_qr"), HTTP_HOST="localhost")
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertEqual(response["Cache-Control"], "no-store")
        png.assert_called_once_with(PUBLIC + reverse("login"))

    def test_no_code_without_a_public_address(self):
        for value in NOT_PUBLIC:
            with self.subTest(value), self.settings(SITE_URL=value):
                self.assertEqual(configured_origin(), "")
                self.assertNotContains(self.client.get(reverse("terminal_home")), "Im Browser anmelden")
                self.assertEqual(self.client.get(reverse("terminal_web_qr")).status_code, 404)

    @override_settings(SITE_URL=PUBLIC)
    def test_only_registered_terminals_get_the_code(self):
        self.assertEqual(self.client_class().get(reverse("terminal_web_qr")).status_code, 403)

    @override_settings(SITE_URL=PUBLIC, TERMINAL_WIFI_SSID="Testnetz", TERMINAL_WIFI_PASSWORD="geheim-geheim")
    def test_app_and_browser_are_two_ways_after_the_wifi_step(self):
        html = self.client.get(reverse("terminal_home")).content.decode()
        self.assertEqual(re.findall(r"<figcaption><strong>(\d)</strong>", html), ["1", "2", "2"])
        self.assertNotIn("geheim-geheim", html)


class TerminalSizeTests(TerminalTestCase):
    def test_only_the_station_terminal_gets_the_buttons(self):
        self.client.cookies[SIZE_COOKIE] = "140"
        for url in (reverse("login"), reverse("privacy")):
            response = self.client.get(url)
            self.assertNotContains(response, "data-terminal-size")
            self.assertNotContains(response, "core/terminal_size")

    def test_size_is_set_by_the_server_on_every_terminal_page(self):
        self.use_terminal()
        self.client.cookies[SIZE_COOKIE] = "140"
        pages = [self.client.get(reverse("terminal_home")), self.client.get(reverse("login"))]
        self.unlock()
        pages += [self.client.get(reverse(name)) for name in ("terminal_menu", "handover_list")]
        for response in pages:
            self.assertRegex(response.content.decode(), r'<html[^>]* data-terminal-size="140"')
            self.assertContains(response, "data-terminal-size-controls", count=1)
            self.assertContains(response, "140 %")

    def test_personal_session_at_the_terminal_keeps_the_size(self):
        user = User.objects.create_user(username="eigene", password="x")
        Membership.objects.create(user=user, station=self.station, role=Membership.Role.MEMBER)
        self.use_terminal()
        self.client.force_login(user)
        self.client.cookies[SIZE_COOKIE] = "80"
        self.assertContains(self.client.get(reverse("dashboard")), 'data-terminal-size="80"')

    def test_unknown_values_fall_back_to_100(self):
        self.use_terminal()
        for value in ("", "95", "9999", "-80", '"><script>'):
            self.client.cookies[SIZE_COOKIE] = value
            with self.subTest(value):
                self.assertContains(self.client.get(reverse("terminal_home")), 'data-terminal-size="100"')

    def test_locking_keeps_the_size(self):
        """Clear-Site-Data darf Cookies nie nennen, sonst wäre auch die Registrierung weg."""
        self.use_terminal()
        self.unlock()
        self.client.cookies[SIZE_COOKIE] = "125"
        response = self.client.post(reverse("terminal_logout"))
        self.assertNotIn("cookies", response["Clear-Site-Data"])
        self.assertNotIn(SIZE_COOKIE, response.cookies)
        self.assertContains(self.client.get(reverse("terminal_home")), 'data-terminal-size="125"')

    def test_every_step_has_a_style_and_the_cookie_is_scoped(self):
        self.assertEqual((SIZE_STEPS[0], SIZE_STEPS[-1]), (80, 180))
        css = (CSS / "terminal.css").read_text(encoding="utf-8")
        for step in SIZE_STEPS:
            if step != 100:
                self.assertIn(f'[data-terminal-size="{step}"] {{ font-size: {step}%; }}', css)
        script = (CSS / "terminal_size.js").read_text(encoding="utf-8")
        self.assertIn(f'"{SIZE_COOKIE}="', script)
        for part in ("path=/", "max-age=31536000", "SameSite=Lax", "Secure"):
            self.assertIn(part, script)

    def test_script_runs_before_the_first_paint(self):
        self.use_terminal()
        for url in (reverse("terminal_home"), reverse("login")):
            html = self.client.get(url).content.decode()
            head = html[: html.index("</head>")]
            tag = re.search(r"<script src=\"[^\"]*terminal_size[^\"]*\"[^>]*>", head)
            self.assertNotIn("defer", tag.group())
            self.assertGreater(tag.start(), head.rindex('rel="stylesheet"'))

    def test_privacy_page_names_the_cookie(self):
        self.assertContains(self.client.get(reverse("privacy")), SIZE_COOKIE)
        with self.settings(TERMINAL_ENABLED=False):
            self.assertNotContains(self.client.get(reverse("privacy")), SIZE_COOKIE)


class BarTests(SimpleTestCase):
    def test_phone_bar_leaves_help_to_more_and_footer(self):
        css = (CSS / "modules.css").read_text(encoding="utf-8")
        self.assertRegex(
            css, r'@media \(max-width: 48rem\) \{\s*\.app-nav a\[data-nav="help"\] \{ display: none; \}\s*\}'
        )
        # Der Ersatzweg: Fußbereich auf jeder Seite, in der installierten App „Mehr“ (immer in der Leiste).
        from .navigation import PINNED

        self.assertIn("more", PINNED)
        self.assertIn("{% url 'help_index' %}", (BASE / "templates/base.html").read_text(encoding="utf-8"))
        self.assertIn("{% url 'help_index' %}", (BASE / "templates/core/more.html").read_text(encoding="utf-8"))


class LockscreenPhotoTests(SimpleTestCase):
    def test_photos_are_full_hd_and_stay_small(self):
        files = sorted((CSS / "lockscreen").glob("*.jpg"))
        self.assertEqual(len(files), 36)
        for path in files:
            with Image.open(path) as image:
                self.assertEqual(image.size, (1920, 1080), path.name)
                self.assertFalse(image.getexif(), path.name)
        self.assertLessEqual(sum(path.stat().st_size for path in files), 12_000_000)


class CaddyTests(SimpleTestCase):
    def test_calls_without_a_name_get_the_configured_certificate(self):
        """Browser senden bei einer IP-Adresse keinen Namen (SNI) mit."""
        text = (BASE / "deploy/caddy/Caddyfile").read_text(encoding="utf-8")
        options = text[text.index("\n{\n") : text.index("\n}\n")]
        # In Anführungszeichen: Mehrere Adressen (Komma) legten Caddy sonst beim Start lahm.
        self.assertIn('\tdefault_sni "{$WACHBUCH_HOSTNAME}"\n', options)
