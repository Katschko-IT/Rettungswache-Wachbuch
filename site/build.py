#!/usr/bin/env python3
"""Baut die Webseite (und die Folien mit Kontakt) aus Vorlagen und ``betreiber.json``.

Nur Standardbibliothek. Alle Betreiberangaben kommen aus der einen Datei, die
auch der Server liest (docs/BETREIBERANGABEN.md, core/operator_file.py).

    python3 site/build.py --file betreiber.json --check       # nur prüfen
    python3 site/build.py --file betreiber.json --out _site   # Webseite
    python3 site/build.py --file betreiber.json --praesentation --out _praesentation
    python3 site/build.py --wegweiser --out _site             # GitHub Pages, siehe site/README.md
    python3 site/build.py --vorschau --out _vorschau          # erfundene Angaben, nicht veröffentlichen

Fehlt eine Pflichtangabe, entsteht nichts: Der Befehl nennt die Felder, endet
mit Fehler und lässt einen vorhandenen Ausgabeordner, wie er ist. Meldungen
nennen nur Felder, nie Werte, denn Protokolle von GitHub Actions sind öffentlich.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote, urlsplit

SITE = Path(__file__).resolve().parent
ROOT = SITE.parent
TEMPLATES = SITE / "vorlagen"
SLIDES = ROOT / "docs" / "praesentation"

# Format und Feldnamen wie core/operator_file.py; core/test_project_site.py vergleicht beide.
FORMAT = 1
MAX_BYTES = 64 * 1024
MAX_LENGTH = {
    "operator_name": 200,
    "legal_form": 120,
    "represented_by": 200,
    "street": 120,
    "postal_code": 10,
    "city": 80,
    "country": 80,
    "email": 254,
    "phone": 60,
    "register_entry": 200,
    "vat_id": 40,
    "content_responsible": 300,
    "impressum_extra": None,
    "privacy_email": 254,
    "supervisory_authority": 300,
    "server_location": 20,
    "hosting_provider": 300,
}
PROFILE_FIELDS = ("public_site", *MAX_LENGTH)
URL_FIELDS = ("website_url", "demo_url", "app_url", "repository_url")
SITE_FIELDS = (*URL_FIELDS, "contact_hint", "website_hosting", "website_log_days")
MULTILINE_FIELDS = {"impressum_extra", "contact_hint"}
MAX_CONTACT_HINT = 500
MAX_LOG_DAYS = 365
SERVER_LOCATIONS = ("station", "germany", "eu", "other")
WEBSITE_HOSTINGS = ("server", "github_pages")
DEFAULT_WEBSITE = "https://staffeta.de"

EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")
HTTPS_URL = re.compile(r"https://[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+(:\d{1,5})?(/[^\s\"'<>\\]*)?")

# Schlüssel -> Dateiname je Sprache. Die Reihenfolge ist egal, beide Sprachen sind Pflicht.
PAGES = {
    "index": ("index.html", "index.html"),
    "funktionen": ("funktionen.html", "features.html"),
    "kontakt": ("kontakt.html", "contact.html"),
    "impressum": ("impressum.html", "imprint.html"),
    "datenschutz": ("datenschutz.html", "privacy.html"),
}
LANGUAGES = ("de", "en")

TEXTS = {
    "de": {
        "station": "Der Server ist ein eigener Server des Betreibers.",
        "germany": "Der Server steht in einem Rechenzentrum in Deutschland.",
        "eu": "Der Server steht in einem Rechenzentrum in der Europäischen Union.",
        "other": "Der Server steht in einem Rechenzentrum außerhalb der Europäischen Union oder an einem anderen Standort, siehe Anbieter.",
        "day": "einem Tag",
        "days": "{n} Tagen",
    },
    "en": {
        "station": "The server is the operator's own server.",
        "germany": "The server is in a data centre in Germany.",
        "eu": "The server is in a data centre in the European Union.",
        "other": "The server is in a data centre outside the European Union or at another location, see provider.",
        "day": "one day",
        "days": "{n} days",
    },
}

# Frei erfunden, nur für Vorschau und Tests (.example ist für Beispiele reserviert).
SAMPLE = {
    "public_site": True,
    "operator_name": "Beispielbetreiber (erfunden)",
    "legal_form": "Beispielverein",
    "represented_by": "Vorname Beispiel",
    "street": "Beispielweg 1",
    "postal_code": "00000",
    "city": "Beispielstadt",
    "email": "kontakt@beispielbetreiber.example",
    "phone": "+49 (0) 000 000000",
    "supervisory_authority": "Beispiel-Aufsichtsbehörde",
    "server_location": "germany",
    "hosting_provider": "Beispiel-Rechenzentrum, Beispielstadt",
    "website_url": DEFAULT_WEBSITE,
    "demo_url": "https://demo.staffeta.de",
    "app_url": "https://app.katschko.de/staffeta/",
    "repository_url": "https://github.com/Katschko-IT/Rettungswache-Wachbuch",
    "website_hosting": "server",
    "website_log_days": "0",
}

# Aussagen, die keine Software prüfen kann. Der Betreiber bestätigt sie vor dem Veröffentlichen.
OPERATOR_CHECKS = (
    "Impressum: vollständig und richtig für diesen Betreiber?",
    "Datenschutz: Rechtsgrundlagen, Empfänger, Speicherdauer und Aufsichtsbehörde richtig?",
    "Datenschutz: Stimmen Hosting und Protokolle (website_hosting, website_log_days) mit dem Server überein?",
    "Datenschutz: Gibt es eine Datenschutzbeauftragte oder einen Datenschutzbeauftragten? Dafür hat die Datei kein Feld.",
    "Datenschutz: Läuft kein weiterer Dienst vor dem Server (CDN, Schutz- oder Statistikdienst)?",
    "Adressen: Antworten Webseite, Demo und App-Seite? Sonst demo_url oder app_url leer lassen.",
)


class SiteError(Exception):
    """Abbruch mit verständlichen Meldungen, ohne Werte aus der Datei."""

    def __init__(self, *problems: str) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems


class Html(str):
    """Fertiges HTML: wird beim Einsetzen nicht noch einmal maskiert."""


# —— Betreiberdatei ——


def _no_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise SiteError(f"{key}: steht zweimal in der Datei.")
        result[key] = value
    return result


def parse(raw: bytes) -> dict:
    """Aufbau und Typen wie core/operator_file.parse, ohne Django."""
    if len(raw) > MAX_BYTES:
        raise SiteError("Die Datei ist zu groß (höchstens 64 KB).")
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_no_duplicates)
    except UnicodeDecodeError:
        raise SiteError("Die Datei ist nicht in UTF-8 gespeichert.") from None
    except json.JSONDecodeError as exc:
        raise SiteError(f"Kein gültiges JSON (Zeile {exc.lineno}, Spalte {exc.colno}).") from None
    if not isinstance(data, dict):
        raise SiteError("Die Datei muss ein JSON-Objekt mit den Betreiberangaben enthalten.")
    problems = []
    if type(data.get("format")) is not int or data["format"] != FORMAT:
        problems.append(f"format: erwartet wird {FORMAT}.")
    values = {}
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
    if problems:
        raise SiteError(*problems)
    return values


def check(values: dict) -> list[str]:
    """Pflichtangaben und Schreibweise für die Webseite. Wirft ``SiteError``; gibt Hinweise zurück."""
    required = ["operator_name", "street", "postal_code", "city", "email", "website_url", "website_hosting"]
    if values.get("website_hosting") != "github_pages":
        required += ["server_location", "website_log_days"]
        if values.get("server_location") not in ("", None, "station"):
            required.append("hosting_provider")
    order = (*PROFILE_FIELDS, *SITE_FIELDS)
    missing = sorted((name for name in required if not values.get(name)), key=order.index)
    problems = [f"{name}: fehlt." for name in missing]
    if values.get("public_site") is not True:
        problems.insert(0, "public_site: muss für die Webseite true sein, sie steht im Internet.")
    for name, limit in MAX_LENGTH.items():
        if limit and len(values.get(name, "")) > limit:
            problems.append(f"{name}: höchstens {limit} Zeichen.")
    for name in ("email", "privacy_email"):
        if values.get(name) and not EMAIL.fullmatch(values[name]):
            problems.append(f"{name}: ist keine gültige E-Mail-Adresse.")
    for name in URL_FIELDS:
        if values.get(name) and not HTTPS_URL.fullmatch(values[name]):
            problems.append(f"{name}: muss eine vollständige https-Adresse ohne Zugangsdaten sein.")
    if re.search(r"[?#]", values.get("website_url", "")):
        problems.append("website_url: ohne ? und # angeben.")
    if len(values.get("contact_hint", "")) > MAX_CONTACT_HINT:
        problems.append(f"contact_hint: höchstens {MAX_CONTACT_HINT} Zeichen.")
    if values.get("server_location") and values["server_location"] not in SERVER_LOCATIONS:
        problems.append(f"server_location: erlaubt sind {', '.join(SERVER_LOCATIONS)}.")
    if values.get("website_hosting") and values["website_hosting"] not in WEBSITE_HOSTINGS:
        problems.append(f"website_hosting: erlaubt sind {', '.join(WEBSITE_HOSTINGS)}.")
    days = values.get("website_log_days")
    if days and not (re.fullmatch(r"[0-9]{1,3}", days) and int(days) <= MAX_LOG_DAYS):
        problems.append(f"website_log_days: eine Zahl von 0 bis {MAX_LOG_DAYS}, 0 = keine Zugriffsprotokolle.")
    if problems:
        raise SiteError(*problems)
    hints = []
    if values.get("legal_form") and not values.get("represented_by"):
        hints.append("represented_by: Bei einer Organisation gehört die Vertretung ins Impressum.")
    if not values.get("phone"):
        hints.append("phone: Prüfen, ob neben der E-Mail ein zweiter schneller Kontaktweg nötig ist.")
    if not values.get("supervisory_authority"):
        hints.append("supervisory_authority: Die zuständige Aufsichtsbehörde fehlt in der Datenschutz-Information.")
    return hints


# —— Vorlagen ——

_BLOCK = re.compile(r"\{\{([#^])(\w+)\}\}(.*?)\{\{/\2\}\}", re.DOTALL)
_VALUE = re.compile(r"\{\{(\w+)\}\}")


def escape(value: str) -> str:
    return value if isinstance(value, Html) else html.escape(value, quote=True)


def render(template: str, context: dict) -> str:
    """``{{name}}`` maskiert, ``{{#name}}…{{/name}}`` nur mit Wert, ``{{^name}}…{{/name}}`` nur ohne.

    Eingesetzte Werte werden nicht erneut als Vorlage gelesen.
    """

    def block(match):
        kind, name, body = match.groups()
        if name not in context:
            raise SiteError(f"Vorlage: unbekannter Name {name}.")
        return expand(body) if bool(context[name]) == (kind == "#") else ""

    def expand(text):
        return _BLOCK.sub(block, text)

    def value(match):
        if match[1] not in context:
            raise SiteError(f"Vorlage: unbekannter Name {match[1]}.")
        return escape(context[match[1]])

    text = expand(template)
    if "{{" in _VALUE.sub("", text):
        raise SiteError("Vorlage: ein Platzhalter ist nicht geschlossen.")
    return _VALUE.sub(value, text)


def lines(text: str) -> Html:
    return Html("<br>".join(html.escape(line, quote=True) for line in text.splitlines()))


def address_lines(values: dict) -> list[str]:
    """Wie SiteProfile.address_lines."""
    result = [values["street"], f"{values['postal_code']} {values['city']}"]
    if values.get("country") and values["country"].casefold() != "deutschland":
        result.append(values["country"])
    return result


def with_path(url: str) -> str:
    return url if urlsplit(url).path or not url else url + "/"


def host_of(url: str) -> str:
    return urlsplit(url).netloc


def operator_context(values: dict, lang: str) -> dict:
    texts = TEXTS[lang]
    context = {name: values.get(name) or "" for name in (*PROFILE_FIELDS, *SITE_FIELDS)}
    phone = context["phone"]
    # „+49 (0) 123“: Die Null in Klammern wird aus dem Ausland nicht gewählt.
    dial = re.sub(r"\(0\)", "", phone) if phone.startswith("+") else phone
    dial = ("+" if dial.startswith("+") else "") + re.sub(r"\D", "", dial)
    days = int(context["website_log_days"] or 0)
    privacy_mail = context["privacy_email"] or context["email"]
    context.update(
        address=Html("<br>".join(html.escape(line, quote=True) for line in address_lines(values))),
        mail_href="mailto:" + quote(context["email"], safe="@"),
        privacy_mail=privacy_mail,
        privacy_mail_href="mailto:" + quote(privacy_mail, safe="@"),
        tel_href="tel:" + dial if len(dial) > 2 else "",
        impressum_extra=lines(context["impressum_extra"]),
        # Stehen am Satzende: „… e. V.“ soll dort keinen zweiten Punkt bekommen.
        hosting_provider=context["hosting_provider"].rstrip(". "),
        supervisory_authority=context["supervisory_authority"].rstrip(". "),
        contact_hint=lines(context["contact_hint"]),
        demo_url=with_path(context["demo_url"]),
        demo_host=host_of(context["demo_url"]),
        app_url=with_path(context["app_url"]),
        app_host=host_of(context["app_url"]),
        app_label=context["app_url"].removeprefix("https://").rstrip("/"),
        website_host=host_of(context["website_url"]),
        hosted_on_github=context["website_hosting"] == "github_pages",
        location=texts.get(context["server_location"], ""),
        log_period=(texts["day"] if days == 1 else texts["days"].format(n=days)) if days else "",
    )
    return context


def split_template(text: str) -> tuple[dict, str]:
    """Kopfzeilen ``name: wert`` bis ``---``, danach der Inhalt."""
    head, _, body = text.partition("\n---\n")
    return dict(line.split(": ", 1) for line in head.splitlines()), body


def render_site(values: dict, *, preview: bool = False) -> dict[str, str]:
    """Alle HTML-Seiten als ``{Pfad: Inhalt}``."""
    base = values["website_url"].rstrip("/") + "/"
    pages = {}
    for position, lang in enumerate(LANGUAGES):
        frame = (TEMPLATES / f"rahmen.{lang}.html").read_text(encoding="utf-8")
        other = LANGUAGES[1 - position]
        folder = {"de": "", "en": "en/"}
        for key, names in PAGES.items():
            meta, body = split_template((TEMPLATES / lang / f"{key}.html").read_text(encoding="utf-8"))

            def public(code, names=names, folder=folder):
                name = names[LANGUAGES.index(code)]
                return folder[code] + ("" if name == "index.html" else name)

            context = operator_context(values, lang)
            context.update(meta)
            context.update(
                root="" if lang == "de" else "../",
                start="" if key == "index" else "./",
                home="#top" if key == "index" else "./",
                url_de=base + public("de"),
                url_en=base + public("en"),
                canonical=base + public(lang),
                switch=("en/" if other == "en" else "../") + public(other).removeprefix("en/"),
                preview=preview,
                **{f"is_{name}": name == key for name in PAGES},
            )
            context["content"] = Html(render(body, context))
            pages[folder[lang] + names[position]] = render(frame, context)
    # Die Fehlerseite erscheint unter jeder Adresse, deshalb Pfade ab der Wurzel.
    root = urlsplit(base).path
    pages["404.html"] = render(
        (TEMPLATES / "404.html").read_text(encoding="utf-8"),
        {"root": root, **{name: f"{root}{name}.html" for name in ("kontakt", "impressum", "datenschutz")}},
    )
    return pages


def render_signpost(website_url: str) -> dict[str, str]:
    """Wegweiser für GitHub Pages: keine zweite Webseite, nur der Weg zur richtigen."""
    base = website_url.rstrip("/") + "/"
    template = (TEMPLATES / "wegweiser.html").read_text(encoding="utf-8")
    return {
        name: render(
            template,
            {
                "target": base + path,
                "website": base,
                "host": host_of(base),
                "imprint": base + imprint,
                "privacy": base + privacy,
                "english": bool(path),
                "lang": "en" if path else "de",
            },
        )
        for name, path, imprint, privacy in (
            ("index.html", "", "impressum.html", "datenschutz.html"),
            ("404.html", "", "impressum.html", "datenschutz.html"),
            ("en/index.html", "en/", "en/imprint.html", "en/privacy.html"),
        )
    }


SLIDE_CONTACT = re.compile(r"(<!-- KONTAKT:ANFANG[^>]*-->).*?(<!-- KONTAKT:ENDE -->)", re.DOTALL)


def render_slides(values: dict) -> str:
    """Folien mit den Angaben des Betreibers auf der Kontaktfolie."""
    contact = render((TEMPLATES / "folie-kontakt.html").read_text(encoding="utf-8"), operator_context(values, "de"))
    page = (SLIDES / "index.html").read_text(encoding="utf-8")
    result, count = SLIDE_CONTACT.subn(lambda match: match[1] + "\n" + contact + match[2], page)
    if count != 1:
        raise SiteError("docs/praesentation/index.html: Die Marken KONTAKT:ANFANG und KONTAKT:ENDE fehlen.")
    return result


# —— Ausgabe ——


def _write_pages(target: Path, pages: dict[str, str]) -> None:
    for name, content in pages.items():
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        (target / name).write_text(content, encoding="utf-8")


def write_site(target: Path, values: dict, *, preview: bool = False) -> None:
    pages = render_site(values, preview=preview)
    shutil.copytree(SITE / "assets", target / "assets")
    shutil.copy2(SITE / "styles.css", target)
    _write_pages(target, pages)


def write_slides(target: Path, values: dict) -> None:
    page = render_slides(values)
    shutil.copytree(SLIDES / "design", target / "design")
    for name in ("slides.css", "slides.js"):
        shutil.copy2(SLIDES / name, target)
    _write_pages(target, {"index.html": page})


# Woran ein früherer Lauf erkennbar ist; einen fremden Ordner ersetzt der Befehl nie.
MARKER = ".nojekyll"


def publish(out: Path, write) -> None:
    """Erst vollständig daneben bauen, dann tauschen: Bei einem Fehler bleibt der alte Stand."""
    out = out.resolve()
    if out.exists() and (not out.is_dir() or (any(out.iterdir()) and not (out / MARKER).is_file())):
        raise SiteError(f"{out}: Der Ordner enthält fremde Dateien und wird nicht überschrieben.")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f".{out.name}-", dir=out.parent) as work:
        new = Path(work) / "neu"
        new.mkdir(mode=0o755)
        write(new)
        (new / MARKER).write_text("", encoding="utf-8")
        if out.exists():
            out.rename(Path(work) / "alt")
        new.rename(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Webseite aus Vorlagen und betreiber.json bauen.")
    parser.add_argument("--file", help="ausgefüllte Betreiberdatei, - liest von der Eingabe")
    parser.add_argument("--out", type=Path, help="Ausgabeordner")
    parser.add_argument("--hosting", choices=WEBSITE_HOSTINGS, help="bricht ab, wenn website_hosting anders lautet")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="nur prüfen, nichts schreiben")
    mode.add_argument("--praesentation", action="store_true", help="Folien mit Kontaktfolie statt der Webseite")
    mode.add_argument("--wegweiser", action="store_true", help="nur Hinweisseiten auf die Webseite (GitHub Pages)")
    mode.add_argument("--vorschau", action="store_true", help="Webseite mit erfundenen Angaben und Hinweis darauf")
    args = parser.parse_args(argv)
    if not args.check and not args.out:
        parser.error("--out fehlt")
    if not args.file and not (args.wegweiser or args.vorschau):
        parser.error("--file fehlt")
    try:
        if args.vorschau:
            publish(args.out, lambda target: write_site(target, SAMPLE, preview=True))
            print(f"Vorschau mit erfundenen Angaben: {args.out}. Nicht veröffentlichen.")
            return 0
        values = {}
        if args.file:
            try:
                raw = sys.stdin.buffer.read(MAX_BYTES + 1) if args.file == "-" else Path(args.file).read_bytes()
            except OSError as exc:
                raise SiteError(f"Die Datei lässt sich nicht lesen: {exc.strerror}.") from None
            values = parse(raw)
        if args.wegweiser:
            website = values.get("website_url") or DEFAULT_WEBSITE
            if not HTTPS_URL.fullmatch(website):
                raise SiteError("website_url: muss eine vollständige https-Adresse ohne Zugangsdaten sein.")
            publish(args.out, lambda target: _write_pages(target, render_signpost(website)))
            print(f"Wegweiser: {args.out}")
            return 0
        hints = check(values)
        if args.hosting and values["website_hosting"] != args.hosting:
            raise SiteError(f"website_hosting: Die Datei nennt nicht {args.hosting}. Hier wird deshalb nichts gebaut.")
        if args.praesentation:
            publish(args.out, lambda target: write_slides(target, values))
        elif not args.check:
            publish(args.out, lambda target: write_site(target, values))
    except SiteError as error:
        print("Nichts gebaut. Bitte in der Betreiberdatei ergänzen oder berichtigen:", file=sys.stderr)
        for problem in error.problems:
            print(f"  - {problem}", file=sys.stderr)
        print("Bedeutung der Felder: docs/BETREIBERANGABEN.md", file=sys.stderr)
        return 1
    print("Alle Pflichtangaben sind da." if args.check else f"Fertig: {args.out}")
    for hint in hints:
        print(f"  Hinweis: {hint}")
    print("Vor dem Veröffentlichen prüft der Betreiber:")
    for item in OPERATOR_CHECKS:
        print(f"  [ ] {item}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
