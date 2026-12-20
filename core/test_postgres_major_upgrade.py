"""Wechsel der PostgreSQL-Hauptversion: eigenes Volume je Version, Sicherheitsnetz im db-Image.

Den Ablauf in `staffeta update` prüft core/test_docker_install.py
(AutoUpdateCliTests, Abschnitt „Wechsel der PostgreSQL-Hauptversion“).
"""

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from django.test import SimpleTestCase

ROOT = Path(__file__).resolve().parents[1]
ENTRYPOINT = ROOT / "scripts" / "db-entrypoint.sh"
OLD_MOUNT = "/var/lib/postgresql-alt"


def dockerfile_major() -> str:
    text = (ROOT / "Dockerfile.backup").read_text(encoding="utf-8")
    return re.search(r"^FROM postgres:(\d+)\.[^ ]* AS pgbase$", text, flags=re.M).group(1)


def db_service() -> str:
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    body = text.split("\nservices:\n", 1)[1]
    return re.split(r"^  [a-z0-9-]+:\n", body, flags=re.M)[1]


class DbEntrypointGuardTests(SimpleTestCase):
    """Das db-Image legt nie eine leere Datenbank neben vorhandenen Daten an."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="wachbuch-db-entry-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.old = self.tmp / "alt"
        self.new = self.tmp / "neu" / "18" / "docker"
        self.old.mkdir()
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        # Statt des Entrypoints des offiziellen Images.
        official = bin_dir / "docker-entrypoint.sh"
        official.write_text('#!/bin/sh\necho "gestartet: $*"\n', encoding="utf-8")
        official.chmod(0o755)
        self.path = f"{bin_dir}{os.pathsep}{os.environ.get('PATH', os.defpath)}"

    def run_entrypoint(self, **extra):
        env = {
            "PATH": self.path,
            "PGDATA": str(self.new),
            "PG_MAJOR": "18",
            "WACHBUCH_OLD_PGDATA": str(self.old),
            **extra,
        }
        return subprocess.run(
            ["sh", str(ENTRYPOINT), "postgres", "-c", "x=1"],
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )

    def old_data(self, relative="PG_VERSION", version="17"):
        target = self.old / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(version + "\n", encoding="utf-8")

    def test_fresh_installation_starts(self):
        result = self.run_entrypoint()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "gestartet: postgres -c x=1\n")

    def test_empty_database_next_to_old_data_is_refused(self):
        self.old_data()
        result = self.run_entrypoint()
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("gestartet", result.stdout)
        self.assertIn("PostgreSQL 17", result.stderr)
        self.assertIn("staffeta update", result.stderr)

    def test_old_data_of_a_later_layout_is_found_too(self):
        # Ab PostgreSQL 18 liegt das Datenverzeichnis im Volume unter <Version>/docker.
        self.old_data("18/docker/PG_VERSION", "18")
        result = self.run_entrypoint(PG_MAJOR="19", PGDATA=str(self.tmp / "neu" / "19" / "docker"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("PostgreSQL 18", result.stderr)

    def test_transfer_step_may_create_the_new_database(self):
        self.old_data()
        result = self.run_entrypoint(WACHBUCH_DB_MIGRATION="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("gestartet", result.stdout)

    def test_only_the_exact_flag_counts(self):
        self.old_data()
        for value in ("0", "true", "ja", ""):
            with self.subTest(value=value):
                self.assertNotEqual(self.run_entrypoint(WACHBUCH_DB_MIGRATION=value).returncode, 0)

    def test_existing_new_database_starts_without_flag(self):
        self.old_data()
        self.new.mkdir(parents=True)
        (self.new / "PG_VERSION").write_text("18\n", encoding="utf-8")
        result = self.run_entrypoint()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_unreadable_old_volume_is_refused_instead_of_guessed(self):
        if os.geteuid() == 0:
            self.skipTest("root liest jeden Ordner")
        self.old_data("data/PG_VERSION")
        (self.old / "data").chmod(0o000)
        self.addCleanup((self.old / "data").chmod, 0o700)
        result = self.run_entrypoint()
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("gestartet", result.stdout)


class PostgresVolumeContractTests(SimpleTestCase):
    """compose, Image und Skript müssen dieselbe Hauptversion und dieselben Pfade meinen.

    Bis PostgreSQL 17 liegt das Datenverzeichnis im Volume `postgres-data`.
    Jede spätere Hauptversion bekommt ein eigenes Volume; das der vorherigen
    hängt dann nur lesbar am db-Image (Sperre und Rückweg).
    """

    def setUp(self):
        self.major = int(dockerfile_major())
        self.db = db_service()
        self.volumes = (ROOT / "docker-compose.yml").read_text(encoding="utf-8").split("\nvolumes:\n", 1)[1]

    def test_data_volume_belongs_to_the_major_version(self):
        if self.major <= 17:
            self.assertIn("      - postgres-data:/var/lib/postgresql/data\n", self.db)
            self.assertNotIn(OLD_MOUNT, self.db, "ohne Vorgänger kein zweites Datenvolume")
            return
        # Ab 18 erwartet das offizielle Image das Volume unter /var/lib/postgresql.
        self.assertIn(f"      - postgres{self.major}-data:/var/lib/postgresql\n", self.db)
        self.assertIn(f"  postgres{self.major}-data:", self.volumes)

    def test_previous_volume_is_mounted_read_only_for_the_guard(self):
        if self.major <= 17:
            self.skipTest("PostgreSQL 17 hat kein Vorgänger-Volume")
        previous = "postgres-data" if self.major == 18 else f"postgres{self.major - 1}-data"
        self.assertIn(f"      - {previous}:{OLD_MOUNT}:ro\n", self.db)
        self.assertIn(f"  {previous}:", self.volumes)
        self.assertEqual(self.db.count("-data:"), 2, "genau das eigene und das Vorgänger-Volume")

    def test_transfer_flag_reaches_the_container_only_from_the_environment(self):
        self.assertNotIn("WACHBUCH_DB_MIGRATION", (ROOT / ".env.example").read_text(encoding="utf-8"))
        if self.major <= 17:
            self.skipTest("PostgreSQL 17 hat kein Vorgänger-Volume")
        self.assertIn("      WACHBUCH_DB_MIGRATION: ${WACHBUCH_DB_MIGRATION:-}\n", self.db)

    def test_guard_reads_the_mount_point_of_the_previous_volume(self):
        self.assertIn(f'"${{WACHBUCH_OLD_PGDATA:-{OLD_MOUNT}}}"', ENTRYPOINT.read_text(encoding="utf-8"))

    def test_db_image_starts_through_the_guard(self):
        text = (ROOT / "Dockerfile.backup").read_text(encoding="utf-8")
        db_stage = text.split("FROM pgbase AS db", 1)[1].split("FROM pgbase AS backup", 1)[0]
        self.assertIn("COPY --chmod=0755 scripts/db-entrypoint.sh /usr/local/bin/rwsth-db-entrypoint", db_stage)
        self.assertIn('ENTRYPOINT ["rwsth-db-entrypoint"]', db_stage)
        self.assertIn('CMD ["postgres"', db_stage.split("ENTRYPOINT", 1)[1], "ENTRYPOINT setzt CMD zurück")

    def test_dependabot_never_proposes_a_major_version(self):
        text = (ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
        self.assertRegex(text, r'dependency-name: "postgres"\n\s+update-types: \["version-update:semver-major"\]')
