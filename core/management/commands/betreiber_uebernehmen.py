"""Betreiberangaben aus betreiber.json übernehmen (docs/BETREIBERANGABEN.md).

docker compose exec -T web python manage.py betreiber_uebernehmen --file - --dry-run < betreiber.json
"""

import sys
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import InstallationSetup, Station
from core.operator_file import MAX_BYTES, SITE_FIELDS, OperatorFileError, parse, plan
from core.services import audit
from core.setup_wizard import setup_pending
from core.site_profile import SiteProfile


class Command(BaseCommand):
    help = "Übernimmt Impressum und Datenschutzangaben aus betreiber.json. Bei einem Fehler ändert sich nichts."

    def add_arguments(self, parser):
        parser.add_argument("--file", required=True, help="Pfad zu betreiber.json; - liest von der Standardeingabe.")
        parser.add_argument("--dry-run", action="store_true", help="Nur prüfen und anzeigen, nichts speichern.")
        parser.add_argument(
            "--overwrite",
            action="store_true",
            help="Auch schon ausgefüllte Angaben ersetzen. Leere Felder der Datei löschen nie etwas.",
        )

    def _read(self, name: str) -> bytes:
        if name == "-":
            return sys.stdin.buffer.read(MAX_BYTES + 1)
        try:
            with Path(name).open("rb") as source:
                return source.read(MAX_BYTES + 1)
        except OSError as exc:
            raise CommandError(f"Die Datei lässt sich nicht lesen ({exc.__class__.__name__}).") from None

    def _list(self, title: str, lines) -> None:
        if lines:
            self.stdout.write(title)
            for line in lines:
                self.stdout.write(f"  - {line}")

    def handle(self, *args, **options):
        if setup_pending():
            raise CommandError(
                "Zuerst den Einrichtungsassistenten (/setup/) abschließen: Er würde die Angaben sonst überschreiben."
            )
        try:
            values = parse(self._read(options["file"]))
        except OperatorFileError as exc:
            raise CommandError("Nichts geändert.\n" + "\n".join(f"  - {text}" for text in exc.problems)) from None
        with transaction.atomic():
            profile = SiteProfile.objects.select_for_update().filter(pk=1).first()
            result = plan(values, profile=profile, overwrite=options["overwrite"])
            if not result.valid:
                lines = [f"{name}: fehlt (Pflicht)" for name in result.missing] + result.errors
                raise CommandError("Nichts geändert.\n" + "\n".join(f"  - {line}" for line in lines))
            if result.changed and not options["dry_run"]:
                self._save(result)
        dry_run = options["dry_run"]
        self._list("Würde übernommen:" if dry_run else "Übernommen:", result.changed)
        self._list("Schon ausgefüllt, nicht geändert (ersetzen mit --overwrite):", result.kept)
        self._list("Nur für die Webseite, hier nicht gespeichert:", [name for name in SITE_FIELDS if values.get(name)])
        self._list("Bitte prüfen:", result.hints)
        if dry_run:
            self.stdout.write(self.style.WARNING("Probelauf: nichts gespeichert."))
        elif result.changed:
            self.stdout.write(
                self.style.SUCCESS("Gespeichert. Bitte /impressum/ und /datenschutz/ ansehen und prüfen.")
            )
        else:
            self.stdout.write("Keine Änderung nötig.")

    @staticmethod
    def _save(result) -> None:
        saved = result.form.save(commit=False)
        saved.updated_by = None
        saved.save()
        state = InstallationSetup.objects.filter(pk=1).select_related("station").first()
        station = state.station if state and state.station else Station.get_default()
        # Nur Feldnamen: Angaben zu Personen gehören nicht ins Audit.
        audit(None, station, "legal.updated", saved, {"fields": sorted(result.changed), "source": "betreiber.json"})
