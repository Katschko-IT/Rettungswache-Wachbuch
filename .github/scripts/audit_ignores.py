#!/usr/bin/env python3
"""Gibt die gültigen Ausnahmen für pip-audit als Argumente aus (je Zeile eins).

  audit_ignores.py [DATEI]        Standard: .github/pip-audit-ignores.toml

Endet mit Fehler, wenn ein Eintrag abgelaufen ist, länger als 30 Tage gilt
oder Angaben fehlen. So bleibt keine Ausnahme unbemerkt bestehen.
Nur Standardbibliothek.
"""

import datetime
import re
import sys
import tomllib
from pathlib import Path

DEFAULT = Path(__file__).resolve().parents[1] / "pip-audit-ignores.toml"
MAX_DAYS = 30
ID_RE = re.compile(r"^(CVE-\d{4}-\d{4,}|GHSA(-[0-9a-z]{4}){3}|PYSEC-\d{4}-\d+)$")


def load(path):
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    if set(data) - {"ignore"}:
        raise ValueError(f"unbekannte Angaben: {', '.join(sorted(set(data) - {'ignore'}))}")
    return data.get("ignore", [])


def problems(entries, today):
    """Fehlertexte; leer, wenn jede Ausnahme heute gilt."""
    found = []
    for number, entry in enumerate(entries, 1):
        name = str(entry.get("id", "")) or f"Eintrag {number}"
        if not ID_RE.match(name):
            found.append(f"{name}: id fehlt oder ist keine CVE-, GHSA- oder PYSEC-Nummer")
        if not str(entry.get("reason", "")).strip():
            found.append(f"{name}: reason fehlt")
        expires = entry.get("expires")
        if type(expires) is not datetime.date:
            found.append(f"{name}: expires fehlt oder ist kein Datum (JJJJ-MM-TT)")
        elif expires < today:
            found.append(f"{name}: Ausnahme am {expires} abgelaufen; Paket aktualisieren oder neu bewerten")
        elif (expires - today).days > MAX_DAYS:
            found.append(f"{name}: expires liegt mehr als {MAX_DAYS} Tage voraus")
    return found


def main(argv):
    try:
        entries = load(argv[0] if argv else DEFAULT)
    except (OSError, ValueError) as error:
        print(f"::error::Ausnahmeliste nicht lesbar: {error}", file=sys.stderr)
        return 1
    found = problems(entries, datetime.datetime.now(datetime.UTC).date())
    for text in found:
        print(f"::error::{text}", file=sys.stderr)
    if found:
        return 1
    for entry in entries:
        print(f"--ignore-vuln={entry['id']}")
        print(f"Befristet ausgenommen bis {entry['expires']}: {entry['id']}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
