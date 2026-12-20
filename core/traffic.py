"""Verkehrs- und Baustellenlage rund um die Wache.

Welche Quellen eine Wache nutzt, steht in ihren Einstellungen (Straßen,
Umkreis, Warngebiete, kommunale Quellen). Es gibt keine festen Standort- oder
Regionswerte: Ohne Koordinaten der Wache entfällt die Autobahnquelle, ohne
Warngebiet (oder Ort der Wache) entfallen die Bevölkerungswarnungen.

* **Autobahn GmbH** (``verkehr.autobahn.de``) liefert Baustellen und Sperrungen
  der Bundesautobahnen als JSON – ohne Schlüssel und ohne Registrierung.
* **BBK/NINA** (``warnung.bund.de``) liefert Bevölkerungswarnungen; gefiltert
  wird auf die konfigurierten Gebiete.
* Kommunale Quellen (nur je Wache zuschaltbar, Standard aus) sind
  ortsspezifische HTML-Auswertungen: **Gemeinde Steinhagen** (Straßenbau im
  Ortsgebiet) und **Kreis Gütersloh** (Bauabschnitte an Kreisstraßen).

Fällt eine Quelle aus, liefert sie eine leere Liste – die Anzeige bleibt
bestehen und zeigt die übrigen Quellen. Es gibt keine erfundenen Ersatzdaten.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date, timedelta
from html.parser import HTMLParser

from django.core.cache import cache
from django.utils import timezone

TIMEOUT_SECONDS = 12
MAX_RESPONSE_BYTES = 3 * 1024 * 1024
CACHE_SECONDS = 600

AUTOBAHN_BASE = "https://verkehr.autobahn.de/o/autobahn"
STEINHAGEN_URL = "https://www.steinhagen.de/wirtschaft-wohnen/baustellen/"
KREIS_URL = (
    "https://www.kreis-guetersloh.de/themen/auto-verkehr-mobilitaet/"
    "kreisstrassen-und-deren-radwege/aktuelle-bauabschnitte/"
)

ALLOWED_HOSTS = {
    "verkehr.autobahn.de",
    "www.steinhagen.de",
    "steinhagen.de",
    "www.kreis-guetersloh.de",
    "kreis-guetersloh.de",
    "warnung.bund.de",
}

NINA_URL = "https://warnung.bund.de/api31/mowas/mapData.json"

DEFAULT_RADIUS_KM = 25.0
MIN_RADIUS_KM = 1
MAX_RADIUS_KM = 200

# Die Straßenkennung geht in die Abruf-URL ein und wird deshalb streng geprüft.
ROAD_PATTERN = re.compile(r"^[AB]\d{1,3}$")
MAX_ROADS = 6
MAX_WARNING_AREAS = 8


def parse_roads(text: str | None) -> tuple[str, ...]:
    """Kommagetrennte Straßenkennungen (``A2, A33, B61``) normalisieren.

    Wirft ``ValueError`` bei unbekanntem Format oder mehr als ``MAX_ROADS``
    Einträgen; Duplikate werden entfernt.
    """
    roads: list[str] = []
    for part in re.split(r"[,;\s]+", (text or "").upper()):
        if not part:
            continue
        if not ROAD_PATTERN.match(part):
            raise ValueError(part)
        if part not in roads:
            roads.append(part)
    if len(roads) > MAX_ROADS:
        raise ValueError("zu viele Straßen")
    return tuple(roads)


def split_areas(text: str | None) -> list[str]:
    """Kommagetrennte Orts- oder Kreisnamen, normalisiert und ohne Duplikate."""
    areas: list[str] = []
    seen: set[str] = set()
    for part in (text or "").split(","):
        name = " ".join(part.split())
        if name and name.casefold() not in seen:
            seen.add(name.casefold())
            areas.append(name)
    return areas


def parse_areas(text: str | None) -> tuple[str, ...]:
    """Wie ``split_areas``, aber auf ``MAX_WARNING_AREAS`` begrenzt."""
    return tuple(split_areas(text)[:MAX_WARNING_AREAS])


def warning_areas_for(station) -> tuple[str, ...]:
    """Warngebiete der Wache; leer bedeutet: Ort der Wache, sonst keine."""
    areas = parse_areas(getattr(station, "traffic_warning_areas", ""))
    if areas:
        return areas
    return parse_areas(getattr(station, "city", ""))


USER_AGENT = "Wachbuch/1.0 (interner Wachenbetrieb)"

_MONTHS = {
    "januar": 1,
    "februar": 2,
    "märz": 3,
    "maerz": 3,
    "april": 4,
    "mai": 5,
    "juni": 6,
    "juli": 7,
    "august": 8,
    "september": 9,
    "oktober": 10,
    "november": 11,
    "dezember": 12,
}

_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


class TrafficUnavailable(Exception):
    """Eine Verkehrsquelle ist nicht erreichbar oder liefert Unerwartetes."""


@dataclass(frozen=True)
class TrafficItem:
    """Ein einzelner Baustellen- oder Sperrhinweis."""

    source: str
    title: str
    section: str = ""
    starts_at: date | None = None
    ends_at: date | None = None
    closed: bool = False
    restricted: bool = False
    distance_km: float | None = None
    url: str = ""
    detail: str = ""

    def as_dict(self) -> dict:
        return {
            "source": self.source,
            "title": self.title,
            "section": self.section,
            "starts_at": self.starts_at.isoformat() if self.starts_at else None,
            "ends_at": self.ends_at.isoformat() if self.ends_at else None,
            "closed": self.closed,
            "restricted": self.restricted,
            "distance_km": round(self.distance_km, 1) if self.distance_km is not None else None,
            "url": self.url,
            "detail": self.detail,
        }

    def sort_key(self) -> tuple:
        """Gesperrtes zuerst, danach nach Entfernung, dann nach Namen."""
        return (not self.closed, self.distance_km if self.distance_km is not None else 9e9, self.title)


# --------------------------------------------------------------------------- #
# Netzwerk
# --------------------------------------------------------------------------- #


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Verhindert automatische HTTP-Weiterleitungen im urllib-Transport."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

    def http_error_301(self, req, fp, code, msg, headers):
        raise urllib.error.HTTPError(req.full_url, code, "HTTP-Redirects sind nicht erlaubt.", headers, fp)

    http_error_302 = http_error_301
    http_error_303 = http_error_301
    http_error_307 = http_error_301
    http_error_308 = http_error_301


def _build_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_NoRedirectHandler)


def _urlopen(request: urllib.request.Request, timeout: float = TIMEOUT_SECONDS):
    opener = _build_opener()
    return opener.open(request, timeout=timeout)


def _validate_traffic_url(url: str, allowed_hosts: set[str], error_label: str) -> None:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in allowed_hosts:
        raise TrafficUnavailable(f"Nicht erlaubte {error_label}.")
    try:
        port = parsed.port
    except ValueError as exc:
        raise TrafficUnavailable("Ungültiger Port.") from exc
    if port not in (None, 443):
        raise TrafficUnavailable("Nicht erlaubter Port.")
    if parsed.username or parsed.password or "@" in (parsed.netloc or ""):
        raise TrafficUnavailable("Benutzerdaten in URL nicht erlaubt.")


def _guarded_request(url: str, *, accept: str) -> bytes:
    _validate_traffic_url(url, ALLOWED_HOSTS, "Verkehrsquelle")
    request = urllib.request.Request(  # noqa: S310 – Adresse oben per _validate_traffic_url geprüft (https, Host-Liste)
        url, headers={"User-Agent": USER_AGENT, "Accept": accept}
    )
    try:
        with _urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            status = getattr(response, "status", getattr(response, "code", 200))
            if status != 200:
                raise TrafficUnavailable(f"HTTP {status}")
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except TrafficUnavailable:
        raise
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise TrafficUnavailable("Verkehrsquelle nicht erreichbar.") from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise TrafficUnavailable("Antwort der Verkehrsquelle ist zu groß.")
    return raw


def _fetch_json(url: str) -> dict:
    raw = _guarded_request(url, accept="application/json")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TrafficUnavailable("Ungültige Antwort der Verkehrsquelle.") from exc
    if not isinstance(data, dict):
        raise TrafficUnavailable("Unerwartetes Format der Verkehrsquelle.")
    return data


def _fetch_html(url: str) -> str:
    raw = _guarded_request(url, accept="text/html")
    for encoding in ("utf-8", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise TrafficUnavailable("Antwort der Verkehrsquelle ist nicht lesbar.")


# --------------------------------------------------------------------------- #
# Datums- und Textauswertung
# --------------------------------------------------------------------------- #


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _two_digit_year(year: int) -> int:
    return 2000 + year if year < 100 else year


_AUTOBAHN_RANGE = re.compile(
    r"(?P<d1>\d{1,2})\.(?P<m1>\d{1,2})\.(?P<y1>\d{2,4})"
    r"(?:\s*(?:von\s*)?(?P<t1>\d{1,2}:\d{2}))?"
    r"\s*bis\s*(?:zum\s+)?"
    r"(?:(?P<d2>\d{1,2})\.(?P<m2>\d{1,2})\.(?P<y2>\d{2,4}))?"
    r"(?:\s*(?P<t2>\d{1,2}:\d{2}))?",
    re.IGNORECASE,
)


_AUTOBAHN_PHASE = re.compile(
    r"Beginn:\s*(?P<d1>\d{1,2})\.(?P<m1>\d{1,2})\.(?P<y1>\d{2,4})"
    r"(?:\s*um\s*(?P<t1>\d{1,2}:\d{2}))?"
    r".{0,40}?Ende:\s*(?P<d2>\d{1,2})\.(?P<m2>\d{1,2})\.(?P<y2>\d{2,4})"
    r"(?:\s*um\s*(?P<t2>\d{1,2}:\d{2}))?",
    re.IGNORECASE | re.DOTALL,
)


def parse_autobahn_period(description: list[str] | str | None) -> tuple[date | None, date | None]:
    """Liest den Gültigkeitszeitraum aus dem Beschreibungstext der Autobahn-API.

    Die API liefert keine strukturierten Zeitstempel; der Zeitraum steht als
    Fließtext in ``description``, etwa
    ``"20.10.26 19:00 bis zum 21.10.26 05:00 Uhr."``.
    """
    text = " ".join(str(part) for part in description) if isinstance(description, list) else str(description or "")
    if not text.strip():
        return None, None

    # Format der längeren Bauphasen: "Beginn: 19.10.26 um 20:00 Uhr
    # Ende: 30.10.26 um 19:00 Uhr".
    phase = _AUTOBAHN_PHASE.search(text)
    if phase:
        start = _safe_date(
            _two_digit_year(int(phase.group("y1"))),
            int(phase.group("m1")),
            int(phase.group("d1")),
        )
        end = _safe_date(
            _two_digit_year(int(phase.group("y2"))),
            int(phase.group("m2")),
            int(phase.group("d2")),
        )
        if start or end:
            return start, end

    match = _AUTOBAHN_RANGE.search(text)
    if not match:
        return None, None
    start_year = _two_digit_year(int(match.group("y1")))
    start = _safe_date(start_year, int(match.group("m1")), int(match.group("d1")))
    if match.group("d2"):
        end_year = _two_digit_year(int(match.group("y2")))
        end = _safe_date(end_year, int(match.group("m2")), int(match.group("d2")))
    elif start:
        # Ohne Enddatum gilt derselbe Tag; läuft die Uhrzeit über Mitternacht
        # ("19:00 bis 05:00"), endet der Zeitraum am Folgetag.
        end = start
        first, last = match.group("t1"), match.group("t2")
        if first and last and last < first:
            end = start + timedelta(days=1)
    else:
        end = None
    return start, end


_STEINHAGEN_RANGE = re.compile(
    r"vom\s+(?P<d1>\d{1,2})\.\s*(?P<m1>\d{1,2})\."
    r"(?:\s*(?P<y1>\d{4}))?"
    r"\s+bis\s+(?:einschließlich\s+\w+\s+)?(?:zum\s+|dem\s+)?"
    r"(?P<d2>\d{1,2})\.\s*(?P<m2>\d{1,2})\.\s*(?P<y2>\d{4})",
    re.IGNORECASE,
)


def parse_german_period(text: str) -> tuple[date | None, date | None]:
    """Liest Zeiträume wie ``"vom 21.10. bis zum 03.11.2026"``.

    Fehlt das Jahr am Startdatum, gilt das Jahr des Enddatums; liegt der Start
    damit in der Zukunft, gehört er ins Vorjahr (Jahreswechsel).
    """
    if not text:
        return None, None
    match = _STEINHAGEN_RANGE.search(text)
    if not match:
        return None, None
    end_year = int(match.group("y2"))
    start_year = int(match.group("y1")) if match.group("y1") else end_year
    start = _safe_date(start_year, int(match.group("m1")), int(match.group("d1")))
    end = _safe_date(end_year, int(match.group("m2")), int(match.group("d2")))
    if start and end and not match.group("y1") and start > end:
        start = _safe_date(start_year - 1, start.month, start.day)
    return start, end


_CLOSURE_WORDS = (
    "vollsperrung",
    "gesperrt",
    "sperrung",
    "nicht anfahrbar",
    "nicht befahrbar",
    "keine durchfahrt",
    "unpassierbar",
)


def looks_closed(text: str) -> bool:
    """Erkennt eine Sperraussage im Fließtext – ohne sie zu erfinden."""
    lowered = (text or "").lower().translate(_UMLAUTS)
    return any(word.translate(_UMLAUTS) in lowered for word in _CLOSURE_WORDS)


def _short(text: str, limit: int = 220) -> str:
    collapsed = re.sub(r"\s+", " ", text or "").strip()
    return collapsed if len(collapsed) <= limit else collapsed[: limit - 1].rstrip() + "…"


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Luftlinie in Kilometern (Haversine)."""
    radius = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)
    a = math.sin(delta_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


# --------------------------------------------------------------------------- #
# Quelle 1: Autobahn GmbH
# --------------------------------------------------------------------------- #


def _autobahn_items(road: str, service: str, origin: tuple[float, float]) -> list[TrafficItem]:
    data = _fetch_json(f"{AUTOBAHN_BASE}/{road}/services/{service}")
    entries = data.get(service) or []
    if not isinstance(entries, list):
        return []
    items: list[TrafficItem] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        point = entry.get("point")
        distance: float | None = None
        if isinstance(point, str) and "," in point:
            try:
                lat, lon = (float(part) for part in point.split(",")[:2])
            except ValueError:
                distance = None
            else:
                distance = distance_km(origin[0], origin[1], lat, lon)
        raw_impact = entry.get("impact")
        impact: dict = raw_impact if isinstance(raw_impact, dict) else {}
        raw_symbols = impact.get("symbols")
        symbols: list = raw_symbols if isinstance(raw_symbols, list) else []
        # ``isBlocked`` ist die Vollsperrung. Das Symbol ``CLOSED`` allein
        # bedeutet in der Autobahn-API nur, dass mindestens eine Spur zu ist.
        closed = str(entry.get("isBlocked", "")).lower() == "true"
        restricted = (not closed) and "CLOSED" in symbols
        lower, upper = impact.get("lower") or "", impact.get("upper") or ""
        section = f"{lower} – {upper}" if lower and upper else (lower or upper)
        starts, ends = parse_autobahn_period(entry.get("description"))
        title = entry.get("title") or f"{road} Baustelle"
        items.append(
            TrafficItem(
                source=f"Autobahn {road}",
                title=title,
                section=section,
                starts_at=starts,
                ends_at=ends,
                closed=closed,
                restricted=restricted,
                distance_km=distance,
                url=f"{AUTOBAHN_BASE}/{road}",
                detail=_short(
                    " ".join(entry.get("description") or [])
                    if isinstance(entry.get("description"), list)
                    else str(entry.get("description") or "")
                ),
            )
        )
    return items


def fetch_autobahn(
    origin: tuple[float, float],
    *,
    roads: tuple[str, ...],
    radius_km: float = DEFAULT_RADIUS_KM,
) -> list[TrafficItem]:
    """Baustellen und Sperrungen der angegebenen Autobahnen im Umkreis."""
    items: list[TrafficItem] = []
    for road in roads:
        if not ROAD_PATTERN.match(road):
            continue
        for service in ("closure", "roadworks"):
            try:
                items.extend(_autobahn_items(road, service, origin))
            except TrafficUnavailable:
                continue
    unique: dict[tuple, TrafficItem] = {}
    for item in items:
        if item.distance_km is not None and item.distance_km > radius_km:
            continue
        key = (item.title, item.section, item.starts_at, item.ends_at)
        unique.setdefault(key, item)
    return sorted(unique.values(), key=TrafficItem.sort_key)


# --------------------------------------------------------------------------- #
# Quelle 2 und 3: kommunale Seiten (HTML)
# --------------------------------------------------------------------------- #


class _BlockParser(HTMLParser):
    """Sammelt Überschriften und Absätze aus einem HTML-Ausschnitt.

    Bewusst tolerant: Die kommunalen Seiten ändern ihr Layout gelegentlich;
    gesucht wird nach ``h2``/``h3``-Überschriften mit folgendem Fließtext.
    """

    BLOCK_TAGS = {"h2", "h3", "h4", "p", "li"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[tuple[str, str]] = []
        self._tag: str | None = None
        self._buffer: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "nav", "footer"}:
            self._skip += 1
            return
        if tag in self.BLOCK_TAGS:
            self._flush()
            self._tag = tag
            self._buffer = []

    def handle_endtag(self, tag):
        if tag in {"script", "style", "nav", "footer"} and self._skip:
            self._skip -= 1
            return
        if tag in self.BLOCK_TAGS:
            self._flush()

    def handle_data(self, data):
        if self._skip:
            return
        if self._tag is not None:
            self._buffer.append(data)

    def _flush(self):
        if self._tag is not None:
            text = re.sub(r"\s+", " ", "".join(self._buffer)).strip()
            if text:
                self.blocks.append((self._tag, text))
        self._tag = None
        self._buffer = []

    def close(self):
        self._flush()
        super().close()


def _section_between(html_text: str, start_marker: str, end_marker: str | None) -> str:
    lowered = html_text.lower()
    start = lowered.find(start_marker.lower())
    if start < 0:
        return html_text
    if end_marker:
        end = lowered.find(end_marker.lower(), start + len(start_marker))
        if end > start:
            return html_text[start:end]
    return html_text[start:]


def fetch_steinhagen() -> list[TrafficItem]:
    """Baustellen der Gemeinde Steinhagen mit Zeitraum und Sperrart."""
    html_text = _fetch_html(STEINHAGEN_URL)
    content = _section_between(html_text, "id-content-first-column", "Soziale")
    parser = _BlockParser()
    parser.feed(content)
    parser.close()

    items: list[TrafficItem] = []
    current_title = ""
    collected: list[str] = []

    def flush() -> None:
        nonlocal current_title, collected
        if not current_title:
            collected = []
            return
        body = " ".join(collected)
        starts, ends = parse_german_period(body)
        if starts or ends or body:
            items.append(
                TrafficItem(
                    source="Gemeinde Steinhagen",
                    title=current_title,
                    section="",
                    starts_at=starts,
                    ends_at=ends,
                    closed=looks_closed(body),
                    url=STEINHAGEN_URL,
                    detail=_short(body),
                )
            )
        current_title, collected = "", []

    for tag, text in parser.blocks:
        if tag in {"h2", "h3", "h4"}:
            flush()
            current_title = text
        elif current_title:
            collected.append(text)
    flush()

    # Seitenmenü, Barrierefreiheitshinweise und leere Überschriften aussortieren.
    ignored = (
        "baustellen",
        "übersicht",
        "kontakt",
        "service",
        "öffnungszeiten",
        "hilfe zur barrierefreiheit",
        "barrierefreiheit",
        "leichte sprache",
    )
    usable = []
    for item in items:
        if item.title.lower().strip() in ignored:
            continue
        # Nur echte Bauhinweise: mit Zeitraum oder mit erkennbarer Sperraussage.
        if item.starts_at is None and not item.closed:
            continue
        usable.append(item)
    return usable


def fetch_kreis_guetersloh() -> list[TrafficItem]:
    """Laufende Bauabschnitte an Kreisstraßen im Kreis Gütersloh."""
    html_text = _fetch_html(KREIS_URL)
    parser = _BlockParser()
    parser.feed(html_text)
    parser.close()

    items: list[TrafficItem] = []
    current_title = ""
    collected: list[str] = []

    def flush() -> None:
        nonlocal current_title, collected
        if not current_title:
            collected = []
            return
        body = " ".join(collected)
        starts, ends = parse_german_period(current_title) or parse_german_period(body)
        items.append(
            TrafficItem(
                source="Kreis Gütersloh",
                title=current_title,
                starts_at=starts,
                ends_at=ends,
                closed=looks_closed(body) or looks_closed(current_title),
                url=KREIS_URL,
                detail=_short(body),
            )
        )
        current_title, collected = "", []

    for tag, text in parser.blocks:
        if tag in {"h2", "h3"}:
            flush()
            current_title = (
                text if re.match(r"^(ausbau|erneuerung|anlage|sanierung|neubau|brücke|bau)", text, re.I) else ""
            )
        elif current_title:
            collected.append(text)
    flush()
    return items


# --------------------------------------------------------------------------- #
# NINA-Warnungen (BBK)
# --------------------------------------------------------------------------- #


def fetch_nina_warnings(areas: tuple[str, ...] = (), limit: int = 5) -> list[dict]:
    """Bevölkerungswarnungen des BBK, gefiltert auf die übergebenen Gebiete.

    Ohne Gebiete wird nichts abgerufen. Meldungen ohne Gebietsangabe werden
    nicht angezeigt, weil sie keiner Wache zugeordnet werden können.
    """
    if not areas:
        return []
    try:
        raw = _guarded_request_nina()
    except TrafficUnavailable:
        return []
    wanted = [area.casefold() for area in areas]
    warnings: list[dict] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        title = (entry.get("i18nTitle") or {}).get("de") or entry.get("title") or ""
        area_text = " ".join(
            str(part)
            for part in (
                entry.get("regionName"),
                entry.get("areaName"),
                (entry.get("transKeys") or {}).get("area"),
            )
            if part
        ).casefold()
        if not area_text or not any(area in area_text for area in wanted):
            continue
        if not title:
            continue
        warnings.append(
            {
                "title": _short(title, 160),
                "severity": entry.get("severity") or "",
                "started_at": entry.get("startDate") or "",
                "url": "https://warnung.bund.de/meldungen",
            }
        )
        if len(warnings) >= limit:
            break
    return warnings


def _fetch_json_list(url: str) -> list:
    raw = _guarded_request(url, accept="application/json")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TrafficUnavailable("Ungültige Antwort der Warnquelle.") from exc
    if not isinstance(data, list):
        raise TrafficUnavailable("Unerwartetes Format der Warnquelle.")
    return data


def _guarded_request_nina() -> list:
    """NINA-Abruf über denselben abgesicherten Transport wie alle Quellen."""
    return _fetch_json_list(NINA_URL)


# --------------------------------------------------------------------------- #
# Zusammenführung
# --------------------------------------------------------------------------- #


def _origin(station) -> tuple[float, float] | None:
    """Koordinaten der Wache oder ``None`` – bewusst ohne festen Ersatzstandort."""
    latitude = getattr(station, "latitude", None)
    longitude = getattr(station, "longitude", None)
    if latitude is None or longitude is None:
        return None
    return (float(latitude), float(longitude))


def _radius_km(station) -> float:
    try:
        value = float(getattr(station, "traffic_radius_km", None) or DEFAULT_RADIUS_KM)
    except TypeError, ValueError:
        return DEFAULT_RADIUS_KM
    return min(max(value, MIN_RADIUS_KM), MAX_RADIUS_KM)


def _config_signature(origin, roads, radius, areas, local_sources, limit) -> str:
    """Kurzer Hash der wirksamen Konfiguration für den Cache-Schlüssel.

    Ändert eine Wache Straßen, Umkreis, Gebiete, Quellen oder Koordinaten,
    greift die neue Konfiguration sofort statt erst nach Ablauf des Caches.
    """
    raw = "|".join(
        [
            repr(origin),
            ",".join(roads),
            repr(radius),
            ",".join(area.casefold() for area in areas),
            str(bool(local_sources)),
            str(limit),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def traffic_payload(station, *, limit: int = 6) -> dict:
    """Aggregierte Verkehrslage für Anzeige und Display.

    Straßen, Umkreis, Warngebiete und kommunale Quellen kommen aus den
    Einstellungen der Wache. Das Ergebnis enthält niemals Personendaten. Jede
    Quelle wird einzeln abgesichert; ein Ausfall verkleinert die Liste, statt
    die Anzeige zu kippen, und wird in ``failed_sources`` genannt.
    """
    if station is None:
        return {"items": [], "warnings": [], "sources": [], "failed_sources": [], "updated_at": None}

    origin = _origin(station)
    try:
        roads = parse_roads(getattr(station, "traffic_roads", ""))
    except ValueError:
        roads = ()
    radius = _radius_km(station)
    areas = warning_areas_for(station)
    local_sources = bool(getattr(station, "traffic_local_sources", False))

    signature = _config_signature(origin, roads, radius, areas, local_sources, limit)
    cache_key = f"traffic:{getattr(station, 'pk', 0)}:{signature}"
    cached = cache.get(cache_key)
    if isinstance(cached, dict):
        return cached

    loaders = []
    if roads and origin is not None:
        loaders.append(
            (
                "Autobahn " + "/".join(roads),
                lambda: fetch_autobahn(origin, roads=roads, radius_km=radius),
            )
        )
    if local_sources:
        loaders.append(("Gemeinde Steinhagen", fetch_steinhagen))
        loaders.append(("Kreis Gütersloh", fetch_kreis_guetersloh))

    collected: list[TrafficItem] = []
    active_sources: list[str] = []
    failed_sources: list[str] = []
    for label, loader in loaders:
        try:
            found = loader()
        except TrafficUnavailable:
            failed_sources.append(label)
            continue
        if found:
            active_sources.append(label)
            collected.extend(found)

    collected.sort(key=TrafficItem.sort_key)
    payload = {
        "items": [item.as_dict() for item in collected[:limit]],
        "total": len(collected),
        "warnings": fetch_nina_warnings(areas),
        "sources": active_sources,
        "failed_sources": failed_sources,
        "updated_at": timezone.now().isoformat(timespec="seconds"),
    }
    cache.set(cache_key, payload, CACHE_SECONDS)
    return payload
