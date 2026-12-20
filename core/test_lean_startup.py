"""Der Start eines Prozesses lädt keine Bibliotheken, die nur einzelne Seiten brauchen.

Jeder Web-Worker und jeder Hintergrunddienst ist ein eigener Python-Prozess.
Was beim Start geladen wird, belegt in jedem davon Arbeitsspeicher, auf einem
kleinen Rechner dauerhaft. Passkeys, QR-Codes und Einmalcodes werden nur auf
wenigen Seiten gebraucht und deshalb erst dort geladen.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

from django.test import SimpleTestCase

REPO_ROOT = Path(__file__).resolve().parent.parent

PROBE = """
import json, sys
import django
django.setup()
from django.urls import get_resolver
get_resolver().url_patterns
print(json.dumps(sorted(name for name in sys.modules if name.split(".")[0] in {wanted!r})))
"""

# Nur auf einzelnen Seiten nötig: Passkeys (zieht OpenSSL und CBOR nach),
# QR-Codes und Einmalcodes.
LATE_LIBRARIES = {"webauthn", "OpenSSL", "cbor2", "qrcode", "pyotp"}


class LeanStartupTests(SimpleTestCase):
    def test_start_laedt_keine_seitenbezogenen_bibliotheken(self):
        env = dict(os.environ, DJANGO_SETTINGS_MODULE="config.test_settings")
        env.setdefault("DJANGO_SECRET_KEY", "test-only")
        result = subprocess.run(
            [sys.executable, "-c", PROBE.format(wanted=LATE_LIBRARIES)],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
        loaded = json.loads(result.stdout.strip().splitlines()[-1])
        roots = sorted({name.split(".")[0] for name in loaded})
        self.assertEqual(roots, [], f"Beim Start geladen: {roots}")


class GunicornPreloadTests(SimpleTestCase):
    """Die Web-Worker teilen sich den geladenen Code, statt ihn je Worker neu zu laden."""

    def _config(self, **env):
        import runpy
        from unittest import mock

        with mock.patch.dict(os.environ, env, clear=False):
            return runpy.run_path(str(REPO_ROOT / "config" / "gunicorn.py"))

    def test_vorladen_ist_ohne_angabe_aus(self):
        from unittest import mock

        with mock.patch.dict(os.environ):
            os.environ.pop("GUNICORN_PRELOAD", None)
            self.assertIs(self._config()["preload_app"], False)

    def test_vorladen_laesst_sich_einschalten(self):
        self.assertIs(self._config(GUNICORN_PRELOAD="true")["preload_app"], True)

    def test_pi_profil_schaltet_vorladen_ein(self):
        overlay = (REPO_ROOT / "deploy" / "pi" / "docker-compose.pi.yml").read_text(encoding="utf-8")
        self.assertIn('GUNICORN_PRELOAD: "true"', overlay)

    def test_worker_erben_keine_datenbankverbindung(self):
        from unittest import mock

        namespace = self._config()
        with mock.patch("django.db.connections.close_all") as close_all:
            namespace["post_fork"](mock.Mock(), mock.Mock())
        close_all.assert_called_once_with()

    def test_einstellungen_sind_gueltige_gunicorn_optionen(self):
        from gunicorn.config import Config

        config = Config()
        for name in ("preload_app", "pre_fork", "post_fork"):
            config.set(name, self._config()[name])

    def test_post_fork_laeuft_ohne_geladenes_django(self):
        # Ohne Vorladen läuft post_fork, bevor der Worker config.wsgi importiert:
        # DJANGO_SETTINGS_MODULE ist dann noch nicht gesetzt.
        probe = (
            "import runpy\n"
            "import core.gunicorn_logging  # lädt Teile von Django, wie im Hauptprozess\n"
            "ns = runpy.run_path('config/gunicorn.py')\n"
            "ns['post_fork'](None, None)\n"
        )
        env = {key: value for key, value in os.environ.items() if key != "DJANGO_SETTINGS_MODULE"}
        result = subprocess.run(
            [sys.executable, "-c", probe],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
