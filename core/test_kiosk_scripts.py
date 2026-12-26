"""Wachenterminal auf Ubuntu: deploy/lan/setup-kiosk.sh, kiosk-session.sh, kiosk-scale.py.

Einrichtung und Vollbild-Sitzung laufen gegen Attrappen in einem Temp-Ordner
(Systemdateien unter WACHBUCH_KIOSK_ROOT); das System bleibt unberührt.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

from django.test import SimpleTestCase

from core.test_hetzner_scripts import linux_only, write_sh_stub

ROOT = Path(__file__).resolve().parents[1]
SETUP = ROOT / "deploy" / "lan" / "setup-kiosk.sh"
SESSION = ROOT / "deploy" / "lan" / "kiosk-session.sh"
SCALE = ROOT / "deploy" / "lan" / "kiosk-scale.py"
START_PATH = "/terminal/start/abcDEF_123-x/"
GDM_DEFAULT = """# GDM configuration storage
[daemon]
# WaylandEnable=false
#  AutomaticLoginEnable = true

[security]
"""


@linux_only
class KioskTestCase(SimpleTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="wachbuch-kiosk-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.home = self.root / "home"
        self.home.mkdir()
        self.calls = self.root / "calls.log"

    def stub(self, name: str, body: str = "exit 0"):
        write_sh_stub(self.bin, name, f'echo "{name} $*" >> "{self.calls}"\n{body}')

    def called(self) -> str:
        return self.calls.read_text() if self.calls.exists() else ""


class KioskSetupTests(KioskTestCase):
    def setUp(self):
        super().setUp()
        self.sys = self.root / "sys"
        (self.sys / "etc" / "gdm3").mkdir(parents=True)
        self.gdm = self.sys / "etc" / "gdm3" / "custom.conf"
        self.gdm.write_text(GDM_DEFAULT)
        self.dir = self.root / "wachbuch"
        self.dir.mkdir()
        self.env_file = self.dir / ".env"
        self.env_file.write_text(
            "WACHBUCH_MODE=proxy\nHTTP_PORT=8091\nSITE_URL=https://wache.example.org\nCRYPTO_MASTER_KEY=geheim\n"
        )
        self.env_file.chmod(0o600)
        write_sh_stub(self.dir, "wachbuch", f'echo "wachbuch $*" >> "{self.calls}"')
        users = self.root / "users"
        self.groups = self.root / "groups"
        self.groups.write_text("wachenterminal\n")
        self.create_terminal = self.root / "create_terminal"
        self.create_terminal.write_text(f"INFO axes\n{START_PATH}\n")
        write_sh_stub(
            self.bin,
            "id",
            f"""case "$*" in
  -u) echo "${{FAKE_UID:-0}}" ;;
  -nG*) cat "{self.groups}" ;;
  -u*) echo 1001 ;;
  *) grep -qx "$1" "{users}" 2>/dev/null ;;
esac""",
        )
        self.stub("useradd", f'for last; do :; done; echo "$last" >> "{users}"')
        self.passwd = self.root / "passwd"
        self.passwd.write_text("wachenterminal:x:1001:1001:Wachenterminal:/home/w:/bin/bash\n")
        self.stub("getent", f'grep "^$2:" "{self.passwd}"')
        self.stub("userdel")
        self.stub("loginctl")
        self.stub("curl")
        self.stub("snap", 'case "$1" in list) [ -e "$HOME/chromium" ] ;; install) touch "$HOME/chromium" ;; esac')
        self.stub("systemctl")
        self.stub("gsettings")
        self.stub("docker", f'cat "{self.create_terminal}"; ! grep -q CommandError "{self.create_terminal}"')
        # runuser -u NAME -- BEFEHL: führt den Befehl im Attrappen-Zuhause aus.
        self.stub("runuser", 'shift 3; exec "$@"')

    def setup(self, *args, **env):
        base = {
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "HOME": str(self.home),
            "LC_ALL": "C.UTF-8",
            "WACHBUCH_KIOSK_ROOT": str(self.sys),
            "SUDO_USER": "chefin",
        }
        return subprocess.run(
            ["sh", str(SETUP), "--dir", str(self.dir), *args],
            env=base | env,
            capture_output=True,
            text=True,
            timeout=30,
            stdin=subprocess.DEVNULL,
        )

    def test_help_and_wrong_arguments(self):
        self.assertIn("--uninstall", self.setup("--help").stdout)
        for args, message in (
            (["--quatsch"], "Unbekannte Option"),
            (["--scale", "3"], "--scale"),
            (["--scale", "1.5;id"], "--scale"),
            (["--platform", "mir"], "--platform"),
            (["--user", "Root x"], "--user"),
            (["--user", "chefin"], "nicht dein Konto"),
        ):
            with self.subTest(args=args):
                result = self.setup(*args)
                self.assertEqual(result.returncode, 1)
                self.assertIn(message, result.stderr)
        self.assertIn("sudo", self.setup(FAKE_UID="1000").stderr)
        self.assertEqual(self.gdm.read_text(), GDM_DEFAULT)

    def test_full_setup_is_complete_and_repeatable(self):
        first = self.setup()
        self.assertEqual(first.returncode, 0, first.stderr)
        env = self.env_file.read_text()
        self.assertIn("\nTERMINAL_ENABLED=true\n", env)
        self.assertIn("CRYPTO_MASTER_KEY=geheim\n", env)
        self.assertEqual(self.env_file.stat().st_mode & 0o777, 0o600)
        self.assertEqual(
            (self.sys / "etc" / "wachbuch-kiosk.conf").read_text().splitlines()[1:],
            [
                "KIOSK_USER=wachenterminal",
                "KIOSK_PORT=8091",
                "KIOSK_SCALE=auto",
                "KIOSK_PLATFORM=x11",
                "KIOSK_RESET_IDLE_SECONDS=300",
            ],
        )
        gdm = self.gdm.read_text()
        self.assertIn("[daemon]\nAutomaticLoginEnable=true\nAutomaticLogin=wachenterminal\n", gdm)
        self.assertIn("[security]\n", gdm)
        self.assertEqual((self.gdm.parent / "custom.conf.vor-kiosk").read_text(), GDM_DEFAULT)
        policy = json.loads(
            (self.sys / "etc/chromium-browser/policies/managed/wachbuch-kiosk.json").read_text(encoding="utf-8")
        )
        self.assertEqual(policy["URLAllowlist"], ["http://localhost:8091"])
        self.assertFalse(policy["PasswordManagerEnabled"])
        start = self.home / ".config" / "wachbuch" / "terminal-start"
        self.assertEqual(start.read_text(), START_PATH)
        self.assertEqual(start.stat().st_mode & 0o777, 0o600)
        self.assertIn("HandleLidSwitch=ignore", (self.sys / "etc/systemd/logind.conf.d/staffeta.conf").read_text())
        self.assertTrue(os.access(self.sys / "usr/local/bin/wachbuch-kiosk", os.X_OK))
        self.assertTrue((self.sys / "etc/xdg/autostart/wachbuch-kiosk.desktop").exists())
        # Weder Ausgabe noch Prozessliste enthalten das Gerätegeheimnis.
        self.assertNotIn("abcDEF_123", first.stdout + first.stderr + self.called())
        self.assertIn("wachbuch start\n", self.called())
        self.assertIn("mask sleep.target", self.called())

        self.calls.unlink()
        second = self.setup("--scale", "1.25")
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(self.gdm.read_text(), gdm)
        self.assertEqual(self.env_file.read_text(), env)
        self.assertIn("KIOSK_SCALE=1.25\n", (self.sys / "etc/wachbuch-kiosk.conf").read_text())
        for command in ("useradd", "docker", "wachbuch start", "snap install"):
            self.assertNotIn(command, self.called())
        self.setup("--register")
        self.assertIn("create_terminal", self.called())
        # Ohne Angabe bleibt die frühere Einstellung.
        self.assertIn("KIOSK_SCALE=1.25\n", (self.sys / "etc/wachbuch-kiosk.conf").read_text())

    def test_user_with_admin_rights_is_refused(self):
        self.setup()
        self.gdm.write_text(GDM_DEFAULT)
        self.groups.write_text("wachenterminal docker\n")
        result = self.setup()
        self.assertEqual(result.returncode, 1)
        self.assertIn("Gruppe docker", result.stderr)
        self.assertEqual(self.gdm.read_text(), GDM_DEFAULT)
        result = self.setup("--uninstall", "--remove-user")
        self.assertIn("Verwaltungsrechte", result.stderr)
        self.assertNotIn("userdel", self.called())

    def test_before_first_setup_the_wizard_registers(self):
        for error in (
            "Bitte genau eine aktive Wache mit --station angeben.",
            "Die Wache hat noch keinen aktiven Admin. Zuerst die Ersteinrichtung abschließen.",
        ):
            with self.subTest(error=error):
                self.create_terminal.write_text(f"CommandError: {error}\n")
                result = self.setup()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("Ersteinrichtung", result.stdout)
                self.assertFalse((self.home / ".config/wachbuch/terminal-start").exists())
                self.assertFalse((self.sys / "etc/wachbuch-kiosk.registered").exists())

    def test_failed_registration_does_not_touch_the_login(self):
        self.create_terminal.write_text("CommandError: Datenbank nicht erreichbar\n")
        result = self.setup()
        self.assertEqual(result.returncode, 1)
        self.assertIn("Registrierung fehlgeschlagen", result.stderr)
        self.assertEqual(self.gdm.read_text(), GDM_DEFAULT)

    def test_unsuitable_installations_get_a_clear_error(self):
        self.gdm.unlink()
        self.assertIn("Ubuntu Desktop mit GNOME", self.setup().stderr)
        self.gdm.write_text(GDM_DEFAULT)
        self.env_file.write_text("PI_TLS_DIR=/etc/wachbuch/tls\n")
        self.assertIn("setup-pi.sh", self.setup().stderr)
        self.env_file.unlink()
        self.assertIn(".env fehlt", self.setup().stderr)

    def test_missing_public_address_is_reported(self):
        self.env_file.write_text("HTTP_PORT=8091\n")
        self.assertIn("SITE_URL fehlt", self.setup().stderr)

    def test_uninstall_removes_only_the_kiosk(self):
        self.assertIn("kein Wachenterminal eingerichtet", self.setup("--uninstall").stderr)
        self.setup()
        env = self.env_file.read_text()
        result = self.setup("--uninstall")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("AutomaticLogin=", self.gdm.read_text())
        self.assertIn("AutomaticLoginEnable=false\n", self.gdm.read_text())
        left = {str(p.relative_to(self.sys)) for p in self.sys.rglob("*") if p.is_file()}
        self.assertEqual(
            left,
            {"etc/gdm3/custom.conf", "etc/gdm3/custom.conf.vor-kiosk", "etc/systemd/logind.conf.d/staffeta.conf"},
        )
        self.assertEqual(self.env_file.read_text(), env)
        self.assertNotIn("userdel", self.called())

    def test_uninstall_never_deletes_an_account_it_did_not_create(self):
        (self.root / "users").write_text("anna\n")
        self.passwd.write_text("anna:x:1002:1002:Anna Beispiel,,,:/home/anna:/bin/bash\n")
        self.assertIn("anna gab es schon", self.setup("--user", "anna").stderr)
        result = self.setup("--uninstall", "--remove-user")
        self.assertEqual(result.returncode, 1)
        self.assertIn("nicht gelöscht", result.stderr)
        self.assertNotIn("userdel", self.called())
        self.assertEqual(self.setup("--uninstall").returncode, 0)
        self.assertNotIn("AutomaticLogin=", self.gdm.read_text())

    def test_failed_user_removal_can_be_repeated(self):
        """Der Benutzer ist am Bildschirm angemeldet; userdel lehnt dann ab."""
        self.setup()
        self.stub("sleep")
        self.stub("userdel", "exit 8")
        self.assertIn("erneut versuchen", self.setup("--uninstall", "--remove-user").stderr)
        self.stub("userdel")
        self.assertEqual(self.setup("--uninstall", "--remove-user").returncode, 0)
        self.assertFalse((self.sys / "etc/wachbuch-kiosk.conf").exists())

    def test_uninstall_with_another_user_changes_nothing(self):
        """NEGATIV: Sonst bliebe die automatische Anmeldung ohne Kiosk bestehen."""
        self.setup()
        before = self.gdm.read_text()
        result = self.setup("--uninstall", "--user", "anna", "--remove-user")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Eingerichtet ist der Benutzer wachenterminal", result.stderr)
        self.assertEqual(self.gdm.read_text(), before)
        self.assertTrue((self.sys / "etc/wachbuch-kiosk.conf").exists())
        self.assertNotIn("userdel", self.called())

    def test_uninstall_keeps_a_foreign_automatic_login(self):
        self.setup()
        foreign = "[daemon]\nAutomaticLoginEnable=true\nAutomaticLogin=chefin\n"
        self.gdm.write_text(foreign)
        self.setup("--uninstall", "--remove-user")
        self.assertEqual(self.gdm.read_text(), foreign)
        self.assertIn("userdel --remove wachenterminal", self.called())


class KioskSessionTests(KioskTestCase):
    """Vollbild-Sitzung mit einem Attrappen-Browser und verkürzten Zeiten."""

    def setUp(self):
        super().setUp()
        self.conf = self.root / "kiosk.conf"
        user = subprocess.run(["id", "-un"], capture_output=True, text=True, check=True).stdout.strip()
        self.browser = self.bin / "chromium"
        self.write_conf(user)
        self.idle = self.root / "idle"
        self.up = self.root / "up"
        self.up.touch()
        self.stub("gsettings")
        write_sh_stub(self.bin, "curl", f'case "$*" in *redirect_url*) exit 0 ;; esac; [ -e "{self.up}" ]')
        write_sh_stub(self.bin, "gdbus", f'[ -e "{self.idle}" ] && echo "(uint64 $(cat "{self.idle}"),)"')
        self.stub("chromium", "exec sleep 60")

    def write_conf(self, user: str, **extra):
        values = {
            "KIOSK_USER": user,
            "KIOSK_PORT": "8091",
            "KIOSK_SCALE": "1.5",
            "KIOSK_CHROMIUM": str(self.browser),
            "KIOSK_INTERVAL": "1",
            "KIOSK_RESET_IDLE_SECONDS": "1",
            "KIOSK_BACKOFF_SECONDS": "0",
            "KIOSK_START_FILE_SECONDS": "1",
        } | extra
        self.conf.write_text("".join(f"{key}='{value}'\n" for key, value in values.items()))

    def env(self) -> dict:
        return {
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "HOME": str(self.home),
            "LC_ALL": "C.UTF-8",
            "WACHBUCH_KIOSK_CONF": str(self.conf),
        }

    def start(self):
        process = subprocess.Popen(
            ["sh", str(SESSION)],
            env=self.env(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )

        def stop():
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()

        self.addCleanup(stop)
        return process

    def wait_for(self, condition, message: str):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if condition():
                return
            time.sleep(0.1)
        self.fail(message)

    def starts(self) -> list[str]:
        return [line for line in self.called().splitlines() if line.startswith("chromium ")]

    def test_other_users_are_left_alone(self):
        self.write_conf("jemand-anders")
        result = subprocess.run(["sh", str(SESSION)], env=self.env(), capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(self.called(), "")

    def test_waits_for_the_server_then_opens_the_terminal_full_screen(self):
        self.up.unlink()
        self.start()
        time.sleep(1)
        self.assertEqual(self.starts(), [])
        self.up.touch()
        self.wait_for(self.starts, "Browser startet nicht")
        line = self.starts()[0]
        self.assertIn("--kiosk ", line)
        self.assertIn("--force-device-scale-factor=1.5 ", line)
        self.assertIn(f"--user-data-dir={self.home}/snap/chromium/common/wachenterminal ", line)
        self.assertTrue(line.endswith(" http://localhost:8091/terminal/"), line)
        self.assertIn("screensaver lock-enabled false", self.called())
        self.assertIn("show-banners false", self.called())

    def test_restarts_after_a_crash(self):
        self.stub("chromium", "exit 1")
        self.start()
        self.wait_for(lambda: len(self.starts()) >= 3, "kein Neustart nach Absturz")

    def test_start_link_is_used_once_and_only_if_well_formed(self):
        link = self.home / ".config" / "wachbuch" / "terminal-start"
        link.parent.mkdir(parents=True)
        link.write_text(START_PATH)
        process = self.start()
        self.wait_for(lambda: not link.exists(), "Start-Link bleibt liegen")
        self.assertTrue(self.starts()[0].endswith(START_PATH))
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()
        self.calls.unlink()
        link.write_text("/terminal/start/x/ --load-extension=/tmp")
        self.start()
        self.wait_for(self.starts, "Browser startet nicht")
        self.assertTrue(self.starts()[0].endswith("8091/terminal/"))

    def test_fresh_browser_after_use_but_not_while_the_server_is_down(self):
        self.start()
        self.wait_for(self.starts, "Browser startet nicht")
        self.up.unlink()
        self.idle.write_text("1500")
        time.sleep(6)
        self.assertEqual(len(self.starts()), 1)
        self.up.touch()
        self.wait_for(lambda: len(self.starts()) == 2, "kein frischer Browser")

    def outage(self):
        self.start()
        self.wait_for(self.starts, "Browser startet nicht")
        self.up.unlink()
        time.sleep(4)
        self.up.touch()

    def test_browser_restarts_after_an_outage(self):
        """Sonst bleibt die Fehlerseite des Browsers ohne Neuladen-Taste stehen."""
        self.idle.write_text("9000000")
        self.outage()
        self.wait_for(lambda: len(self.starts()) == 2, "Fehlerseite bleibt stehen")

    def test_outage_does_not_interrupt_typing(self):
        self.idle.write_text("0")
        self.outage()
        time.sleep(4)
        self.assertEqual(len(self.starts()), 1)

    def test_unused_screen_keeps_its_browser(self):
        self.idle.write_text("9000000")
        self.start()
        self.wait_for(self.starts, "Browser startet nicht")
        time.sleep(5)
        self.assertEqual(len(self.starts()), 1)

    def test_signal_ends_browser_and_session(self):
        process = self.start()
        self.wait_for(self.starts, "Browser startet nicht")
        process.terminate()
        self.assertEqual(process.wait(timeout=15), 0)

    def test_term_before_the_first_browser_start_exits_cleanly(self):
        """NEGATIV: Sonst träfe `kill 0` die eigene Prozessgruppe statt nur des Browsers."""
        self.up.unlink()  # Der Server antwortet nicht, der Browser startet noch nicht.
        process = self.start()
        time.sleep(2)
        self.assertEqual(self.starts(), [])
        process.terminate()
        self.assertEqual(process.wait(timeout=15), 0)


class KioskScaleTests(KioskTestCase):
    def scale(self, width_px: int, width_cm: int, status: str = "connected") -> str:
        output = self.root / "drm" / "card1-eDP-1"
        output.mkdir(parents=True, exist_ok=True)
        (output / "status").write_text(status + "\n")
        (output / "modes").write_text(f"{width_px}x1080\n")
        (output / "edid").write_bytes(bytes(21) + bytes([width_cm]) + bytes(106))
        python = shutil.which("python3")
        return subprocess.run(
            [python, str(SCALE), str(self.root / "drm")], capture_output=True, text=True, check=True, timeout=20
        ).stdout.strip()

    def test_scale_follows_the_screen_size(self):
        self.assertEqual(self.scale(1920, 31), "1.5")  # 14 Zoll Full HD
        self.assertEqual(self.scale(1366, 31), "1")  # 14 Zoll HD
        self.assertEqual(self.scale(1366, 22), "1.25")  # kleiner HD-Schirm: mehr ließe der Tastatur keinen Platz
        self.assertEqual(self.scale(1920, 53), "1")  # 24 Zoll Full HD
        self.assertEqual(self.scale(3840, 31), "2")  # nie über 2
        self.assertEqual(self.scale(1920, 0), "1")  # ohne Angabe
        self.assertEqual(self.scale(1920, 31, "disconnected"), "1")
