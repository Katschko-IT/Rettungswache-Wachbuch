"""Betreiberangaben aus ``betreiber.json`` lesen (docs/BETREIBERANGABEN.md).

Dieselbe Datei gilt für Webseite, Testserver und öffentliche Demo. Der Server
übernimmt die Angaben für Impressum und Datenschutz (``PROFILE_FIELDS``, Namen
wie in ``SiteProfile``). Die Adressen und der Kontakthinweis (``SITE_FIELDS``)
sind für die Webseite; der Server prüft sie nur.

Meldungen nennen nur Felder, nie Werte: Sie landen in Protokollen.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.forms.models import model_to_dict

from .forms import SiteProfileForm
from .site_profile import SiteProfile

FORMAT = 1
MAX_BYTES = 64 * 1024

PROFILE_FIELDS = (
    "public_site",
    "operator_name",
    "legal_form",
    "represented_by",
    "street",
    "postal_code",
    "city",
    "country",
    "email",
    "phone",
    "register_entry",
    "vat_id",
    "content_responsible",
    "impressum_extra",
    "privacy_email",
    "supervisory_authority",
    "server_location",
    "hosting_provider",
)
URL_FIELDS = ("website_url", "demo_url", "app_url", "repository_url")
# website_hosting und website_log_days machen die Datenschutz-Seite der Webseite wahr
# (site/build.py); der Server speichert sie nicht.
SITE_FIELDS = (*URL_FIELDS, "contact_hint", "website_hosting", "website_log_days")
WEBSITE_HOSTINGS = ("server", "github_pages")
MAX_LOG_DAYS = 365
MULTILINE_FIELDS = frozenset({"impressum_extra", "contact_hint"})
MAX_CONTACT_HINT = 500


class OperatorFileError(ValueError):
    """Die Datei ist nicht lesbar oder hat das falsche Format."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems


@dataclass
class Plan:
    """Was die Übernahme tun würde; geändert ist noch nichts."""

    form: SiteProfileForm
    changed: list[str]
    unchanged: list[str]
    # Schon ausgefüllt und anders als in der Datei; bleibt ohne --overwrite.
    kept: list[str]
    missing: list[str]
    errors: list[str]
    hints: list[str]

    @property
    def valid(self) -> bool:
        return not self.missing and not self.errors


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise OperatorFileError([f"{key}: steht zweimal in der Datei."])
        result[key] = value
    return result


def _url_problem(name: str, value: str) -> str:
    try:
        URLValidator(schemes=["https"])(value)
        parts = urlsplit(value)
        if parts.username is not None or parts.password is not None:
            raise ValidationError("credentials")
    except ValidationError, ValueError:
        return f"{name}: muss eine vollständige https-Adresse ohne Zugangsdaten sein."
    return ""


def parse(raw: bytes) -> dict[str, Any]:
    """Prüft Aufbau und Typen. Unbekannte Felder sind Fehler, damit kein Tippfehler untergeht."""
    if len(raw) > MAX_BYTES:
        raise OperatorFileError(["Die Datei ist zu groß (höchstens 64 KB)."])
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_no_duplicates)
    except UnicodeDecodeError:
        raise OperatorFileError(["Die Datei ist nicht in UTF-8 gespeichert."]) from None
    except json.JSONDecodeError as exc:
        raise OperatorFileError([f"Kein gültiges JSON (Zeile {exc.lineno}, Spalte {exc.colno})."]) from None
    if not isinstance(data, dict):
        raise OperatorFileError(["Die Datei muss ein JSON-Objekt mit den Betreiberangaben enthalten."])
    problems = []
    if type(data.get("format")) is not int or data["format"] != FORMAT:
        problems.append(f"format: erwartet wird {FORMAT}.")
    values: dict[str, Any] = {}
    for name, value in data.items():
        if name == "format" or name.startswith("_"):
            continue
        if name not in PROFILE_FIELDS and name not in SITE_FIELDS:
            problems.append(f"{name}: unbekanntes Feld.")
        elif name == "public_site":
            if not isinstance(value, bool):
                problems.append("public_site: erwartet wird true oder false, ohne Anführungszeichen.")
            values[name] = value
        elif not isinstance(value, str):
            problems.append(f"{name}: erwartet wird Text in Anführungszeichen.")
        else:
            value = value.strip()
            allowed = "\n\r\t" if name in MULTILINE_FIELDS else ""
            if any(ord(char) < 32 and char not in allowed for char in value):
                problems.append(f"{name}: enthält einen Zeilenumbruch oder ein Steuerzeichen.")
            values[name] = value
    problems += [problem for name in URL_FIELDS if values.get(name) and (problem := _url_problem(name, values[name]))]
    if len(values.get("contact_hint", "")) > MAX_CONTACT_HINT:
        problems.append(f"contact_hint: höchstens {MAX_CONTACT_HINT} Zeichen.")
    hosting, days = values.get("website_hosting"), values.get("website_log_days")
    if hosting and hosting not in WEBSITE_HOSTINGS:
        problems.append(f"website_hosting: erlaubt sind {', '.join(WEBSITE_HOSTINGS)}.")
    if days and not (len(days) <= 3 and days.isascii() and days.isdigit() and int(days) <= MAX_LOG_DAYS):
        problems.append(f"website_log_days: eine Zahl von 0 bis {MAX_LOG_DAYS}, 0 = keine Zugriffsprotokolle.")
    if problems:
        raise OperatorFileError(problems)
    return values


def _hints(profile: SiteProfile) -> list[str]:
    """Leere Angaben, die das Formular zulässt, der Betreiber aber prüfen muss."""
    hints = []
    if profile.legal_form and not profile.represented_by:
        hints.append("represented_by: Bei einer Organisation gehört die Vertretung ins Impressum.")
    if profile.public_site and not profile.phone:
        hints.append("phone: Prüfen, ob neben der E-Mail ein zweiter schneller Kontaktweg nötig ist.")
    if profile.server_location != SiteProfile.ServerLocation.STATION and not profile.hosting_provider:
        hints.append("hosting_provider: Der Server steht nicht in der Wache, der Anbieter fehlt.")
    if not profile.supervisory_authority:
        hints.append("supervisory_authority: Die zuständige Aufsichtsbehörde fehlt in der Datenschutz-Information.")
    return hints


def plan(values: dict[str, Any], *, profile: SiteProfile | None, overwrite: bool) -> Plan:
    """Datei und gespeicherte Angaben zusammenführen und mit ``SiteProfileForm`` prüfen.

    Leere Felder der Datei löschen nie etwas. Ausgefüllte Angaben bleiben ohne
    ``overwrite`` stehen.
    """
    exists = profile is not None
    profile = profile or SiteProfile()
    changed, unchanged, kept = [], [], []
    merged = {**model_to_dict(profile), "dpo_name": "", "dpo_email": "", "dpo_phone": ""}
    merged_fields = {}
    for name in PROFILE_FIELDS:
        current = getattr(profile, name)
        # Vor der ersten Speicherung sind Standort und Öffentlichkeit nur Vorgaben, keine Angaben.
        if not exists and name in ("server_location", "public_site"):
            current = ""
        incoming = values.get(name, "")
        filled = current not in ("", False)
        if incoming == "":
            merged_fields[name] = current
        elif incoming == current:
            unchanged.append(name)
            merged_fields[name] = current
        elif filled and exists and not overwrite:
            kept.append(name)
            merged_fields[name] = current
        else:
            changed.append(name)
            merged_fields[name] = incoming
    form = SiteProfileForm({**merged, **merged_fields}, instance=profile)
    missing, errors = [], []
    if merged_fields["public_site"] == "":
        missing.append("public_site")
    for name, field_errors in form.errors.items():
        if name in merged_fields and merged_fields[name] == "":
            missing.append(name)
        else:
            errors += [f"{name}: {text}" for text in field_errors]
    if not merged_fields["city"] and "city" not in missing:
        # Ohne Ort zeigt die Seite „noch kein Impressum hinterlegt“ (SiteProfile.is_configured).
        missing.append("city")
    missing.sort(key=PROFILE_FIELDS.index)
    result = Plan(form, changed, unchanged, kept, missing, errors, [])
    if result.valid:
        result.hints = _hints(form.instance)
    return result
