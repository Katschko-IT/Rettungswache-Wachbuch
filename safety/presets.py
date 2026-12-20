"""Mitgelieferte Unterweisungen der Arbeitssicherheit: Entwürfe, die eine Wache anpasst.

Die Vorlagen stehen als Daten hier und werden nur auf Wunsch einer verwaltenden
Person angelegt (``install_presets``). Sie entstehen als Entwurf mit Version 1 und
gelten erst, wenn die Wache sie in Kraft setzt. Die Texte sind Stationsdaten wie
jede eigene Vorlage und deshalb nicht übersetzt.
"""

from __future__ import annotations

from django.db import IntegrityError, transaction

from safety.models import SafetyForm
from safety.services import publish_revision

DRAFT_NOTE = "Entwurf: Inhalte mit Fachkraft für Arbeitssicherheit und Betriebsarzt an die Wache anpassen."
PRESET_INTERVAL_MONTHS = 12

_CONFIRM_FIELDS = (
    {
        "key": "verstanden",
        "label": "Ich habe die Inhalte verstanden.",
        "type": "confirm",
        "options": [],
        "required": True,
    },
    {
        "key": "ansprechpartner",
        "label": "Ich weiß, an wen ich mich bei Fragen wende.",
        "type": "confirm",
        "options": [],
        "required": True,
    },
)


def _preset(title: str, legal_basis: str, oral: bool, items: tuple[str, ...]) -> dict:
    content = "\n".join([DRAFT_NOTE, *(f"- {item}" for item in items)])
    return {
        "title": title,
        "legal_basis": legal_basis,
        "interval_months": PRESET_INTERVAL_MONTHS,
        "requires_oral_part": oral,
        "content": content,
        "fields": [dict(field) for field in _CONFIRM_FIELDS],
    }


PRESETS: tuple[dict, ...] = (
    _preset(
        "Allgemeine Sicherheitsunterweisung",
        "§ 12 ArbSchG, § 4 DGUV Vorschrift 1",
        False,
        (
            "Gefahren am Arbeitsplatz und Schutzmaßnahmen laut Gefährdungsbeurteilung",
            "Verhalten bei Unfällen und Meldewege",
            "Ansprechpersonen: Sicherheitsbeauftragte, Fachkraft für Arbeitssicherheit, Betriebsarzt",
            "Gefahren und Mängel sofort melden",
        ),
    ),
    _preset(
        "Infektionsschutz und Biostoffe",
        "§ 14 BioStoffV, TRBA 250",
        True,
        (
            "Übertragungswege und Schutzstufen im Rettungsdienst",
            "Händehygiene, Schutzkleidung und sichere Instrumente",
            "Verhalten nach Stich- und Schnittverletzungen: Sofortmaßnahmen und Meldeweg",
            "Hygieneplan, Hautschutzplan und Betriebsanweisung der Wache",
            "Arbeitsmedizinische Vorsorge und Impfangebot",
        ),
    ),
    _preset(
        "Gefahrstoffe und Desinfektionsmittel",
        "§ 14 GefStoffV",
        True,
        (
            "Verwendete Mittel und ihre Kennzeichnung",
            "Betriebsanweisungen und Sicherheitsdatenblätter: wo sie liegen",
            "Dosierung, Einwirkzeit, Lüften, Schutzhandschuhe und Schutzbrille",
            "Verhalten bei Verschütten, Haut- und Augenkontakt",
        ),
    ),
    _preset(
        "Heben und Tragen",
        "§ 4 LasthandhabV",
        False,
        (
            "Rückengerechtes Heben, Tragen und Umlagern",
            "Tragestuhl, Trage und Treppentransport richtig einsetzen",
            "Hilfsmittel nutzen und Unterstützung anfordern",
        ),
    ),
    _preset(
        "Brandschutz, Flucht- und Rettungswege",
        "§ 6 Abs. 3 ArbStättV, ASR A2.2",
        False,
        (
            "Flucht- und Rettungsplan der Wache, Sammelstelle",
            "Standorte und Bedienung der Feuerlöscher",
            "Verhalten im Brandfall und Alarmierung",
            "Brandschutzhelfer der Wache",
        ),
    ),
    _preset(
        "Schutzausrüstung im Rettungsdienst",
        "§§ 29 bis 31 DGUV Vorschrift 1, DGUV Regel 105-003",
        False,
        (
            "Welche Schutzausrüstung wann zu tragen ist",
            "Anlegen, Ablegen und Kontrolle vor der Benutzung",
            "Wäsche, Desinfektion und Aussonderung",
            "Schäden melden",
        ),
    ),
    _preset(
        "Fahrzeuge und Einsatzfahrten",
        "DGUV Vorschrift „Fahrzeuge“",
        False,
        (
            "Kontrolle des Fahrzeugs vor Fahrtantritt",
            "Sichern von Personen, Trage und Material",
            "Einweisen und Rangieren, Fahrzeughalle und Tore",
            "Verhalten bei Fahrten mit Sonderrechten",
        ),
    ),
    _preset(
        "Übergriffe und belastende Einsätze",
        "DGUV Information 205-027, DGUV Information 207-012",
        False,
        (
            "Eigenschutz, Rückzug und Nachalarmierung",
            "Meldeweg nach einem Übergriff",
            "Angebote nach belastenden Einsätzen und Ansprechpersonen",
        ),
    ),
)


def _existing_titles(station) -> set[str]:
    return set(SafetyForm.objects.filter(station=station).values_list("title", flat=True))


def _create_preset(station, preset: dict, user) -> None:
    form = SafetyForm.objects.create(
        station=station,
        kind=SafetyForm.Kind.TRAINING,
        title=preset["title"],
        legal_basis=preset["legal_basis"],
        interval_months=preset["interval_months"],
        requires_oral_part=preset["requires_oral_part"],
        status=SafetyForm.Status.DRAFT,
        created_by=user,
    )
    publish_revision(form, content=preset["content"], fields=preset["fields"], user=user)


@transaction.atomic
def install_presets(station, user) -> int:
    """Legt die fehlenden Vorlagen der Wache als Entwurf mit Version 1 an; Rückgabe: Anzahl.

    Jede Vorlage hat einen eigenen Savepoint. Legt eine parallele Anfrage denselben Titel
    zuerst an, zählt die Vorlage als vorhanden, statt die Anfrage mit einem 500 abzubrechen.
    """
    existing = _existing_titles(station)
    created = 0
    for preset in PRESETS:
        if preset["title"] in existing:
            continue
        try:
            with transaction.atomic():
                _create_preset(station, preset, user)
        except IntegrityError:
            # Nur der Wettlauf um denselben Titel ist harmlos; jeder andere Fehler bleibt einer.
            if not SafetyForm.objects.filter(station=station, title=preset["title"]).exists():
                raise
            continue
        created += 1
    return created
