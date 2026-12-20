"""Gemeinsame Regel gegen Formel-Injektion in CSV-Dateien.

Tabellenprogramme führen Zellen, die mit ``=``, ``+``, ``-`` oder ``@`` (oder
einem Tabulator/Zeilenumbruch) beginnen, als Formel aus. Exporte stellen solchen
Werten ein Apostroph voran (``core/coffee_views.py``); der Stammdatenimport
(``core/masterdata_import.py``) weist sie zurück, damit über den Import kein
neuer Formelweg in die übrigen Exporte entsteht.
"""

from __future__ import annotations

import csv
import re

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def starts_like_formula(text) -> bool:
    return str(text)[:1] in FORMULA_PREFIXES


_PLAIN_NUMBER = re.compile(r"[+-]?\d+(?:[.,]\d+)?")


def csv_cell(value):
    """Text, der wie eine Formel beginnt, bekommt ein Apostroph; Zahlen bleiben Zahlen."""
    if value is None:
        return ""
    if not isinstance(value, str):
        return value
    if starts_like_formula(value) and not _PLAIN_NUMBER.fullmatch(value):
        return "'" + value
    return value


class _SafeCsvWriter:
    def __init__(self, target, **kwargs):
        self._writer = csv.writer(target, **kwargs)

    def writerow(self, row):
        return self._writer.writerow([csv_cell(value) for value in row])

    def writerows(self, rows):
        for row in rows:
            self.writerow(row)


def safe_csv_writer(target, **kwargs):
    """Wie ``csv.writer``, sichert aber jede Textzelle gegen Formel-Injektion."""
    return _SafeCsvWriter(target, **kwargs)
