#!/usr/bin/env python3
"""Prüft, dass jede feste Version aus einer Eingabedatei auch in der Lock-Datei steht.

  check_lock.py EINGABE LOCK [EINGABE LOCK ...]

Installiert wird überall nur aus den Lock-Dateien (CI, Dockerfile). Ändert
jemand (zum Beispiel Dependabot) nur requirements.txt, bleibt die alte
Version im Einsatz, ohne dass es auffällt. Dieser Schritt macht das sichtbar.
Nur Standardbibliothek.
"""

import re
import sys
from pathlib import Path

PIN_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]*\])?==([^\s;\\]+)")


def pins(path):
    found = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        match = PIN_RE.match(line.strip())
        if match:
            name = re.sub(r"[-_.]+", "-", match.group(1)).lower()
            found[name] = match.group(3)
    return found


def main(argv):
    if len(argv) < 2 or len(argv) % 2:
        print(__doc__)
        return 2
    problems = []
    for source, lock in zip(argv[::2], argv[1::2], strict=True):
        locked = pins(lock)
        for name, version in pins(source).items():
            if locked.get(name) != version:
                problems.append(
                    f"{source}: {name}=={version}, aber {lock}: "
                    f"{name}=={locked.get(name, 'fehlt')}"
                )
    if problems:
        print("Lock-Datei passt nicht zur Eingabedatei. Lock neu erzeugen (Befehl steht im Kopf der Lock-Datei):")
        print("\n".join(f"  {p}" for p in problems))
        return 1
    print("Lock-Dateien passen zu den Eingabedateien.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
