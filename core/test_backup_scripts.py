"""Shell-Skripte gegen Attrappen: Passwort-Rotation und Backup-Schleife."""

import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PASSWORDS = ("APP_DB_PASSWORD", "FEED_DB_PASSWORD", "BACKUP_DB_PASSWORD", "PUSH_DB_PASSWORD")


class ScriptTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="wachbuch-scripts-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()

    def stub(self, name, content):
        path = self.bin / name
        path.write_text("#!/bin/sh\n" + content, encoding="utf-8")
        path.chmod(0o755)

    def run_script(self, name, **env):
        return subprocess.run(
            ["sh", str(ROOT / "scripts" / name)],
            env={"PATH": f"{self.bin}{os.pathsep}{os.environ.get('PATH', os.defpath)}", "HOME": str(self.tmp), **env},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )


@unittest.skipUnless(shutil.which("openssl"), "openssl fehlt")
class RotatePasswordsTests(ScriptTestCase):
    def setUp(self):
        super().setUp()
        lines = ["POSTGRES_DB=rwsth", "POSTGRES_USER='rwsth_owner'", "DEFAULT_STATION_NAME=RW Musterstadt"]
        for role in ("app", "feed", "backup", "push"):
            lines += [f"{role.upper()}_DB_USER=rwsth_{role}", f"{role.upper()}_DB_PASSWORD=alt-{role}"]
        (self.tmp / ".env").write_text("\n".join(lines) + "\n", encoding="utf-8")
        # Wie Compose: Variablen der Shell gelten vor denen aus .env.
        effective = "".join(
            f'echo "{key}=${{{key}-$(sed -n "s/^{key}=//p" .env)}}" >>"$STUB_LOG.up"\n' for key in PASSWORDS
        )
        self.stub(
            "docker",
            'case "$2" in\n'
            'exec) cat >/dev/null; for arg do echo "$arg" >>"$STUB_LOG.exec"; done ;;\n'
            f'up) echo "$*" >"$STUB_LOG.args"\n{effective};;\nesac\n',
        )
        self.log = self.tmp / "log"

    def rotate(self, **env):
        result = self.run_script("rotate-db-passwords.sh", WACHBUCH_DIR=str(self.tmp), STUB_LOG=str(self.log), **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = Path(f"{self.log}.up").read_text(encoding="utf-8").splitlines()
        return dict(line.split("=", 1) for line in lines)

    def assert_new_everywhere(self, effective):
        env = (self.tmp / ".env").read_text(encoding="utf-8")
        database = Path(f"{self.log}.exec").read_text(encoding="utf-8").splitlines()
        for key in PASSWORDS:
            with self.subTest(key=key):
                self.assertRegex(effective[key], r"^[0-9a-f]{48}$")
                self.assertIn(f"{key}={effective[key]}\n", env)
                role = key.split("_", 1)[0].lower()
                self.assertIn(f"--set={role}_password={effective[key]}", database)
        self.assertIn("rwsth_owner", database)

    def test_services_start_with_the_new_passwords(self):
        self.assert_new_everywhere(self.rotate())
        self.assertIn(" --wait ", Path(f"{self.log}.args").read_text(encoding="utf-8"))

    def test_exported_old_passwords_of_the_caller_do_not_win(self):
        self.assert_new_everywhere(self.rotate(**dict.fromkeys(PASSWORDS, "alt")))


class BackupLoopTests(ScriptTestCase):
    """Attrappen protokollieren jeden Dump und jede Pause und beenden den Lauf."""

    def setUp(self):
        super().setUp()
        self.log = self.tmp / "log"
        self.backups = self.tmp / "backups"
        self.backups.mkdir()
        stop = '[ "$(wc -l <"$STUB_LOG")" -lt 5 ] || kill -TERM "$PPID"\n'
        self.stub("sleep", f'echo "pause $1" >>"$STUB_LOG"\n{stop}')
        self.stub("pg_dump", f'for file do :; done\n: >"$file"\necho dump >>"$STUB_LOG"\n{stop}')

    def loop(self, age=None):
        if age is not None:
            dump = self.backups / "rwsth-20990101T000000Z.dump"
            dump.touch()
            os.utime(dump, (time.time() - age,) * 2)
        result = self.run_script(
            "backup-loop.sh",
            STUB_LOG=str(self.log),
            BACKUP_DIR=str(self.backups),
            BACKUP_INTERVAL_SECONDS="1000",
            BACKUP_RETRY_SECONDS="300",
            PGHOST="db",
            PGUSER="backup",
            PGDATABASE="rwsth",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return self.log.read_text(encoding="utf-8").splitlines()[:5], result.stderr

    def test_dump_from_the_future_causes_no_dump_storm(self):
        steps, errors = self.loop(age=-2400)
        self.assertEqual(steps, ["pause 300", "dump", "pause 1000", "dump", "pause 1000"])
        self.assertIn("liegt in der Zukunft", errors)

    def test_first_dump_comes_at_once_then_at_the_interval(self):
        steps, _errors = self.loop()
        self.assertEqual(steps[:2], ["dump", "pause 1000"])

    def test_recent_dump_delays_the_next_one(self):
        steps, _errors = self.loop(age=400)
        self.assertRegex(steps[0], r"^pause (600|59\d)$")
