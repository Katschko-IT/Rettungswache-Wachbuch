# Arbeitssicherheit Schritt 1 (Kern, Schalter, Unterweisungen) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ein je Wache schaltbares Modul „Arbeitssicherheit“ mit Formularvorlagen, unveränderbaren Nachweisen und Fristen, erster Unterpunkt „Unterweisungen“.

**Architecture:** Neue Dateien `core/safety_*.py` in der bestehenden Django-App `core`, nach dem Muster von `core/orga_*.py` (Dienstanweisungen). Ein kleiner Kern (Vorlage, Version, Termin, Nachweis) trägt die Regeln; Ansichten und Vorlagen-Texte liegen darüber. Schalter sind Felder an `Station` wie bei den anderen Modulen.

**Tech Stack:** Django 6.1, serverseitige Templates, SQLite in Tests (PostgreSQL in der CI), keine neue Abhängigkeit, kein neues JavaScript.

**Spec:** `docs/superpowers/specs/2026-12-18-arbeitssicherheit-design.md`

## Global Constraints

- `AGENTS.md` gilt vollständig. Jede Abfrage ist an `request.membership.station` gebunden; fremde Objekte ergeben 404.
- Nachweis-Modelle: alle Fremdschlüssel `on_delete=models.PROTECT`; `save()` verweigert Änderungen, `delete()` verweigert immer (Muster `SOPReceipt` in `core/orga_models.py`).
- Templates: keine Inline-Skripte, keine `on…=`-Handler, keine `style`-Attribute. Kein neues JavaScript.
- Neue sichtbare Texte auf Deutsch mit echten Umlauten, markiert mit `gettext`/`{% translate %}`. Gesperrte Wörter: Cockpit, Desk, Asset, Poolbestand, Logbuch, SOP, Display-Token, Push-Mitteilung, Fahrzeugstatus, Lesequittierung.
- Begriffe in der Oberfläche: „Arbeitssicherheit“, „Unterweisung“, „Formularvorlage“, „Nachweis“, „Termin“, „offen“, „bald fällig“, „erledigt“, „In Kraft“, „Entwurf“, „Außer Kraft“.
- Jedes Freitextfeld trägt den Hilfetext: `Keine Gesundheits-, Patienten- oder Einsatzdaten eintragen.`
- Keine Testpunkte, keine Verweildauer, keine Gründe für fehlende Teilnahme speichern oder anzeigen.
- Feste Werte: höchstens 30 Felder je Version; Text-Antwort höchstens 200 Zeichen; Inhalt höchstens 20 000 Zeichen; Intervall 1 bis 60 Monate oder leer; Termin 14 Tage offen; „bald fällig“ ab 30 Tagen vor Ablauf.
- Python-Umgebung: `/home/claude/venv-dj313/bin/python`. Testaufruf:
  `DJANGO_SECRET_KEY=ci-only-secret DJANGO_DEBUG=false REDIS_URL= REDIS_HOST= DATABASE_URL=sqlite:////tmp/safety-test.sqlite3 /home/claude/venv-dj313/bin/python manage.py test <module> --settings=config.test_settings`
- Lint: `/home/claude/venv/bin/ruff check config core --select E4,E7,E9,F --output-format=concise` muss ohne Befund sein.
- Commits auf dem Branch `feature/arbeitssicherheit-unterweisungen` im Verzeichnis `/home/claude/wt-safety`. Nicht pushen. Commit-Betreff deutsch, Präfix `Arbeitssicherheit:`.
- In Tests nie gegen die echte Uhr rechnen, wenn ein Datum verglichen wird: `today`/`now` als Parameter übergeben.

## Review Focus

1. Konto einer anderen Wache ruft Vorlage, Termin oder Bestätigung per ID auf: 404, kein Nachweis (Task 3).
2. Wachenterminal oder Auditor bestätigt: abgelehnt, kein Nachweis (Task 1 Regel, Task 3 Ansicht).
3. Vorlage wird nach Bestätigungen geändert: alte Nachweise behalten Version und Antwort-Abbild unverändert (Task 1).
4. Monatsende bei der Frist: 31. Januar plus 1 Monat ist der letzte Februartag; 29. Februar plus 12 Monate ist der 28. Februar (Task 1).
5. Deaktivierte Mitgliedschaft zählt nicht in „n von m“ und erscheint nicht in der Namensliste (Task 1).
6. Antwort mit HTML in einem Textfeld wird in jeder Ansicht maskiert ausgegeben (Task 3).
7. Doppelte Bestätigung desselben Termins: zweiter Versuch abgelehnt, ein Nachweis (Task 1).

---

### Task 1: Datenmodell und Regeln

**Files:**
- Create: `core/safety_models.py`, `core/test_safety_models.py`, `core/migrations/0082_*.py` (per `makemigrations`, Name `safety_module`)
- Modify: `core/models.py` (drei Felder an `Station` neben `orga_enabled`; Import der neuen Modelle am Dateiende wie `orga_models`), `core/evidence.py` (`EVIDENCE_MODELS`), `core/data_catalog.py` (neues Modul „safety“ nach dem Eintrag „orga“), `docs/DATENKATALOG.md` (über `manage.py data_catalog --write`)

**Interfaces (Produces):**

```python
# core/models.py, class Station
safety_enabled = models.BooleanField(default=False, verbose_name="Arbeitssicherheit aktiviert")
safety_trainings_enabled = models.BooleanField(default=True, verbose_name="Unterweisungen aktiviert")
safety_names_agreed = models.BooleanField(default=False, verbose_name="Namen offener Unterweisungen anzeigen")

# core/safety_models.py
FIELD_TYPES = ("confirm", "yes_no", "choice", "text")
MAX_FIELDS = 30
TEXT_MAX = 200
CONTENT_MAX = 20000
DUE_SOON_DAYS = 30

class SafetyForm(models.Model):
    class Kind(models.TextChoices): TRAINING = "training", "Unterweisung"
    class Status(models.TextChoices): DRAFT = "draft", "Entwurf"; ACTIVE = "active", "In Kraft"; ARCHIVED = "archived", "Außer Kraft"
    station  # FK Station, PROTECT, related_name="safety_forms"
    kind     # CharField(20), default TRAINING
    title    # CharField(120); UniqueConstraint(station, title) name="unique_safety_form_title"
    legal_basis          # CharField(200, blank=True)
    interval_months      # PositiveSmallIntegerField(null=True, blank=True), 1..60
    requires_oral_part   # BooleanField(default=False)
    status               # CharField(20), default DRAFT
    created_by, created_at
    @property
    def latest_revision(self) -> "SafetyFormRevision | None"   # höchste version

class SafetyFormRevision(models.Model):      # append-only
    form      # FK SafetyForm, PROTECT, related_name="revisions"
    version   # PositiveIntegerField; UniqueConstraint(form, version)
    content   # TextField(max_length=CONTENT_MAX)
    fields    # JSONField(default=list): [{"key": "f1", "label": str, "type": one of FIELD_TYPES, "options": [str], "required": bool}]
    created_by, created_at

class SafetySession(models.Model):           # append-only
    CONFIRM_WINDOW_DAYS = 14
    station, form, revision   # PROTECT
    held_on                   # DateField
    instructor                # FK User, PROTECT, related_name="safety_sessions_held"
    created_by, created_at
    def is_open(self, today: date) -> bool    # held_on <= today <= held_on + 14 Tage

class SafetyRecord(models.Model):            # append-only
    station, form, revision   # PROTECT
    user                      # FK User, PROTECT, related_name="safety_records"
    session                   # FK SafetySession, PROTECT, null=True, blank=True, related_name="records"
    answers                   # JSONField: [{"label": str, "type": str, "value": bool | str}]
    confirmed_at              # DateTimeField(default=timezone.now)
    # Index (station, form, user, -confirmed_at); UniqueConstraint(session, user) wo session nicht NULL

@dataclass(frozen=True)
class DueState:
    state: str                 # "open" | "due_soon" | "done"
    last_confirmed: date | None
    due_on: date | None

def validate_fields(fields: list) -> None                 # ValidationError bei Verstoß
def publish_revision(form: SafetyForm, *, content: str, fields: list, user) -> SafetyFormRevision
def can_manage(membership) -> bool                        # ADMIN, SHIFT_LEAD oder is_safety_lead
def trainees(station) -> QuerySet                         # aktive Membership mit CONTENT_ROLES, ohne Wachenterminal
def add_months(day: date, months: int) -> date
def due_state(form: SafetyForm, user, today: date) -> DueState
def own_open(station, user, today: date) -> list[SafetyForm]          # aktive Unterweisungen mit state != "done"
def open_counts(station, today: date) -> dict[int, tuple[int, int]]   # form.pk -> (offen, gesamt)
def open_names(form: SafetyForm, today: date) -> list[str]            # Anzeigenamen der offenen Personen, sortiert
def confirmation_refusal(form, membership, *, session=None, today: date) -> tuple[str, str] | None
def record_confirmation(form, user, answers: dict, *, session=None, now=None) -> SafetyRecord
```

Regeln, die die Signaturen nicht festlegen:

- `validate_fields`: Liste mit höchstens `MAX_FIELDS` Einträgen; jeder Eintrag hat genau die Schlüssel `key`, `label`, `type`, `options`, `required`; `key` eindeutig, `label` 1 bis 200 Zeichen, `type` aus `FIELD_TYPES`; `options` ist bei `choice` eine Liste von 2 bis 10 nicht leeren Zeichenketten und sonst leer.
- `publish_revision` vergibt `version` = höchste vorhandene plus 1 (erste Version 1) und ruft `validate_fields`.
- `due_state` zählt Nachweise jeder Version der Vorlage. Ohne Nachweis `open`. Mit Nachweis und `interval_months is None`: `done`, `due_on=None`. Sonst `due_on = add_months(lokales Datum des letzten Nachweises, interval_months)`; `today > due_on` ist `open`; `(due_on - today).days <= DUE_SOON_DAYS` ist `due_soon`; sonst `done`.
- `own_open` und `open_counts` betrachten nur Vorlagen mit `status == ACTIVE` und `kind == TRAINING`. `open_counts` zählt `state == "open"` je Person aus `trainees(station)`.
- `confirmation_refusal` liefert in dieser Reihenfolge: `("forbidden", …)` wenn keine Mitgliedschaft, Rolle nicht in `CONTENT_ROLES` oder `is_service_user`; `("not_active", …)` wenn `status != ACTIVE`; `("no_revision", …)` wenn keine Version; `("oral_required", …)` wenn `requires_oral_part` und `session is None`; `("session_closed", …)` wenn Termin nicht zur Vorlage gehört oder `not session.is_open(today)`; `("already_confirmed", …)` wenn zu diesem Termin schon ein Nachweis der Person besteht, oder ohne Termin heute schon ein Nachweis der Person zu dieser Vorlage besteht.
- `record_confirmation` prüft die Antworten gegen `form.latest_revision.fields` (bei Termin gegen `session.revision.fields`): unbekannte Schlüssel werden verworfen; `confirm` muss `True` sein; `yes_no` ist `True`/`False`; `choice` muss in `options` liegen; `text` wird beschnitten geprüft, höchstens `TEXT_MAX`, sonst `ValidationError`; fehlende Pflichtfelder ergeben `ValidationError`. Gespeichert wird das Abbild `[{label, type, value}]` in Feldreihenfolge.
- Datenkatalog: Modul-Schlüssel `safety`, Titel „Arbeitssicherheit“, `flag="safety_enabled"`, `web_prefixes=("/arbeitssicherheit/",)`, `entry_url="safety_dashboard"`. `SafetyRecord` und `SafetySession` sind Nachweise (`evidence=True`); `SafetyRecord` lesen: die Person selbst und Verwaltende. Zugriffswege nur `("web",)`. Frist-Angabe: „5 Jahre empfohlen, vom Betreiber festzulegen“.

- [ ] **Step 1: Tests schreiben** in `core/test_safety_models.py` (Klasse `SafetyModelTests(TestCase)`, Station plus Mitglied, Schichtleitung, deaktiviertes Mitglied, Auditor):

```python
def test_add_months_clamps_month_end(self):
    self.assertEqual(add_months(date(2026, 1, 31), 1), date(2026, 2, 28))
    self.assertEqual(add_months(date(2028, 2, 29), 12), date(2029, 2, 28))
    self.assertEqual(add_months(date(2026, 11, 30), 3), date(2027, 2, 28))

def test_due_state_open_due_soon_done(self):
    # interval 12, Nachweis am 2026-01-15 12:00 Europe/Berlin
    self.assertEqual(due_state(form, user, date(2026, 12, 1)).state, "done")
    self.assertEqual(due_state(form, user, date(2026, 12, 16)).state, "due_soon")   # 30 Tage vor 2027-01-15
    self.assertEqual(due_state(form, user, date(2027, 1, 15)).state, "due_soon")
    self.assertEqual(due_state(form, user, date(2027, 1, 16)).state, "open")
    self.assertEqual(due_state(form, other_user, date(2026, 12, 1)).state, "open")

def test_one_time_form_stays_done(self)            # interval None: state "done", due_on None
def test_revision_and_record_are_append_only(self) # save() auf bestehender Zeile und delete() -> ValidationError
def test_new_revision_keeps_old_records(self)      # Nachweis auf v1, publish v2: record.revision.version == 1, answers unverändert
def test_validate_fields_rejects(self)             # 31 Felder; doppelter key; type "number"; choice mit 1 Option; leeres label
def test_refusal_codes(self)                       # forbidden (Auditor), not_active (Entwurf), no_revision, oral_required, session_closed (Tag 15), already_confirmed
def test_service_user_is_refused(self)             # Wachenterminal-Konto: "forbidden"
def test_record_confirmation_validates_answers(self)  # confirm False -> ValidationError; choice außerhalb -> ValidationError; Text 201 Zeichen -> ValidationError; unbekannter Schlüssel verworfen
def test_session_confirmation_is_unique(self)      # zweite Bestätigung: refusal "already_confirmed", SafetyRecord.objects.count() == 1
def test_open_counts_ignore_inactive_and_auditor(self)  # (offen, gesamt) zählt nur aktive Inhaltsrollen
def test_open_names_sorted(self)
```

- [ ] **Step 2: Tests laufen lassen**, erwartet: ImportError bzw. Fehlschläge.
- [ ] **Step 3: `core/safety_models.py`, Felder an `Station`, Import in `core/models.py`, `makemigrations core --name safety_module`.**
- [ ] **Step 4: `core/evidence.py` und `core/data_catalog.py` ergänzen, `manage.py data_catalog --write`.**
- [ ] **Step 5: Prüfen:** `core.test_safety_models core.test_evidence_protection core.test_data_catalog` grün; `makemigrations --check --dry-run` ohne Änderung; Ruff ohne Befund.
- [ ] **Step 6: Commit** `Arbeitssicherheit: Datenmodell, Regeln und Migration`.

---

### Task 2: Schalter, Navigation, Modulseite, Karte

**Files:**
- Create: `core/safety_views.py`, `templates/core/safety_dashboard.html`, `core/test_safety_module.py`
- Modify: `core/forms.py` (`StationSettingsForm`: Felder und Beschriftungen), `core/navigation.py` (`CATALOG`, `MORE_ITEMS`, `FUNCTION_AREAS`), `core/urls.py`, `core/module_overview.py`, `templates/core/more.html`, das Template der Wachen-Einstellungen (dort, wo `orga_enabled` erscheint)

**Interfaces:**
- Consumes: `Station.safety_enabled`, `safety_trainings_enabled`, `safety_names_agreed`; `own_open`, `open_counts`, `can_manage` aus Task 1.
- Produces: URL-Name `safety_dashboard` unter `arbeitssicherheit/`; Ansicht `safety_views.safety_dashboard` mit `@membership_required(allowed_roles=CONTENT_ROLES)` und `@station_module_required("safety_enabled")`; Navigationsschlüssel `safety`; Karte mit `key="safety"`.

Festlegungen:

- Beschriftungen im Einstellungsformular: `safety_enabled` „Arbeitssicherheit“, `safety_trainings_enabled` „Unterweisungen (Arbeitssicherheit)“, `safety_names_agreed` „Namen offener Unterweisungen für die Leitung anzeigen“. Die drei Felder stehen im selben Block wie `orga_enabled`.
- `CATALOG["safety"] = (_("Arbeitssicherheit"), "safety_dashboard", "safety_enabled", ("safety",))`; `MORE_ITEMS` bekommt `("safety", _("Arbeitssicherheit"))` direkt nach `orga`; in `FUNCTION_AREAS` wird der Eintrag zu `("is_safety_lead", ("safety", "defects", "checklists"))`.
- `safety_dashboard.html` nach dem Aufbau von `templates/core/orga_dashboard.html`: Überschrift „Arbeitssicherheit“, darunter die Unterpunkte als Kacheln. In diesem Schritt gibt es eine Kachel „Unterweisungen“ (nur wenn `safety_trainings_enabled`) mit der Zahl der eigenen offenen Unterweisungen; für Verwaltende zusätzlich die Summe der offenen Unterweisungen der Wache. Ist kein Unterpunkt eingeschaltet, steht dort der Hinweis „Kein Unterpunkt eingeschaltet. Die Schalter stehen unter Einstellungen.“
- Die Kachel verlinkt auf den URL-Namen `safety_trainings` (entsteht in Task 3). Task 2 legt dafür eine Platzhalter-Route auf eine Ansicht an, die 404 liefert, solange Task 3 fehlt; Task 3 ersetzt sie.
- Karte in `module_attention_cards`: nur wenn beide Schalter an sind und die Person eine Inhaltsrolle hat. Titel „Unterweisung“ (1) bzw. „Unterweisungen“, Untertitel „offen“, Wert = `len(own_open(...))`, Verweis auf `safety_trainings`. Bei 0 keine Karte.

- [ ] **Step 1: Tests schreiben** in `core/test_safety_module.py`:

```python
def test_dashboard_404_when_module_off(self)            # safety_enabled False -> 404
def test_dashboard_ok_when_on_and_lists_trainings(self)  # 200, enthält "Unterweisungen"
def test_dashboard_hint_when_no_subarea(self)            # safety_trainings_enabled False -> Hinweistext, keine Kachel
def test_auditor_gets_no_access(self)                    # Rolle Auditor -> kein 200
def test_settings_form_saves_switches(self)              # POST der Wachen-Einstellungen setzt die drei Felder
def test_nav_entry_only_when_enabled(self)               # nav_config(station): "safety" nur verfügbar, wenn an
def test_overview_card_counts_own_open(self)             # 2 aktive Unterweisungen, 1 bestätigt -> Karte value == 1
def test_no_card_when_nothing_open(self)
def test_safety_lead_gets_area_first(self)               # function_areas(membership)[0] == "safety"
```

- [ ] **Step 2: Fehlschlag bestätigen.**
- [ ] **Step 3: Umsetzen.**
- [ ] **Step 4: Prüfen:** `core.test_safety_module core.test_csp_templates core.test_glossary core.test_ui_umlauts_regressions` grün, dazu die vorhandenen Tests zu Navigation und Einstellungen (`grep -l "nav_config\|StationSettingsForm" core/test*.py`); Ruff ohne Befund.
- [ ] **Step 5: Commit** `Arbeitssicherheit: Schalter, Navigation und Modulseite`.

---

### Task 3: Unterweisungen in der Oberfläche

**Files:**
- Create: `core/safety_forms.py`, `templates/core/safety_trainings.html`, `templates/core/safety_training_detail.html`, `templates/core/safety_form_edit.html`, `templates/core/safety_session_form.html`, `templates/core/safety_training_status.html`, `core/test_safety_views.py`
- Modify: `core/safety_views.py`, `core/urls.py`

**Interfaces:**
- Consumes: alles aus Task 1; Dekoratoren und Muster aus Task 2.
- Produces (URL-Namen, alle unter `arbeitssicherheit/unterweisungen/`, alle mit `@station_module_required("safety_enabled")` und zusätzlich 404, wenn `safety_trainings_enabled` aus ist):

| URL | Name | Methode | Wer |
| --- | --- | --- | --- |
| `` | `safety_trainings` | GET | Inhaltsrollen |
| `neu/` | `safety_form_create` | GET, POST | Verwaltende |
| `<int:pk>/` | `safety_training_detail` | GET | Inhaltsrollen |
| `<int:pk>/bestaetigen/` | `safety_training_confirm` | POST | Inhaltsrollen |
| `<int:pk>/bearbeiten/` | `safety_form_edit` | GET, POST | Verwaltende |
| `<int:pk>/termin/` | `safety_session_create` | GET, POST | Verwaltende |
| `<int:pk>/stand/` | `safety_training_status` | GET | Verwaltende |

```python
# core/safety_forms.py
class SafetyFormMetaForm(forms.ModelForm)     # title, legal_basis, interval_months, requires_oral_part, status
class SafetyRevisionForm(forms.Form)          # content (Textarea, max CONTENT_MAX, mit Pflicht-Hilfetext)
class SafetyFieldForm(forms.Form)             # label, type (FIELD_TYPES), options (eine Option je Zeile), required
SafetyFieldFormSet = formset_factory(SafetyFieldForm, extra=3, max_num=MAX_FIELDS, validate_max=True)
def fields_from_formset(formset) -> list      # leere Zeilen überspringen, keys "f1", "f2", … vergeben
def build_answer_form(revision, data=None) -> forms.Form   # ein Feld je Eintrag, Feldname = key
class SafetySessionForm(forms.Form)           # held_on (heute oder bis 14 Tage zurück, nie Zukunft), instructor (aus trainees(station))
```

Festlegungen:

- Liste (`safety_trainings`): Mitglieder sehen nur Vorlagen „In Kraft“ mit eigenem Zustand (offen, bald fällig, erledigt), Fälligkeitsdatum und Rechtsgrundlage. Verwaltende sehen zusätzlich Entwürfe und „Außer Kraft“, je Vorlage „n von m unterwiesen“ und die Verweise Bearbeiten, Termin, Stand sowie „Neue Formularvorlage“.
- Detail: Titel, Rechtsgrundlage, Inhalt der aktuellen Version als Klartext mit Zeilenumbrüchen (`linebreaks`, nie `safe`), darunter das Formular. Bei `requires_oral_part` ohne offenen Termin steht statt des Formulars: „Diese Unterweisung findet mündlich statt. Bestätigen kannst du sie nach einem Termin.“ Offene Termine der Vorlage erscheinen mit Datum und unterweisender Person und je einem eigenen Bestätigen-Formular (verstecktes Feld `session`). Darunter die eigenen bisherigen Nachweise mit Datum und Version.
- Bestätigen: prüft `confirmation_refusal`, dann `record_confirmation`; schreibt einen Audit-Eintrag über `core.services.audit` (Muster in `core/orga_views.py`, `sop_acknowledge`) ohne Antworten im Audit-Text; danach Weiterleitung auf die Detailseite mit Erfolgsmeldung „Unterweisung bestätigt.“ Bei Ablehnung die Fehlermeldung aus `confirmation_refusal`, kein Nachweis.
- Anlegen und Bearbeiten: Metadaten, Inhalt und Felder in einer Maske. Speichern mit geändertem Inhalt oder geänderten Feldern veröffentlicht eine neue Version über `publish_revision`; ändern sich nur Metadaten, entsteht keine Version. „In Kraft“ setzen ohne Version ist ein Formularfehler.
- Termin anlegen: nur für Vorlagen „In Kraft“ mit Version; der Termin bindet die aktuelle Version.
- Stand: „n von m unterwiesen“ und Zahl der offenen. Die Namen der offenen Personen (`open_names`) nur, wenn `station.safety_names_agreed`; sonst der Satz „Namen sind ausgeblendet. Die Wache kann sie unter Einstellungen einschalten.“ Keine Zeitstempel, keine Reihenfolge nach Verzug.
- Nicht-Verwaltende erhalten auf den Verwaltungsrouten 403 (wie in `core/orga_views.py` gelöst).

- [ ] **Step 1: Tests schreiben** in `core/test_safety_views.py`:

```python
def test_member_confirms_simple_training(self)          # POST -> 302, 1 SafetyRecord, answers-Abbild mit label/type/value
def test_missing_required_confirm_is_rejected(self)     # 0 Nachweise, Fehlermeldung sichtbar
def test_oral_training_needs_open_session(self)         # ohne session: 0 Nachweise; mit offenem Termin: 1 Nachweis mit session
def test_closed_session_is_rejected(self)               # Termin 15 Tage alt
def test_other_station_gets_404_everywhere(self)        # detail, bestaetigen, bearbeiten, termin, stand mit fremder pk -> 404, 0 Nachweise
def test_terminal_account_cannot_confirm(self)          # Wachenterminal-Konto -> 0 Nachweise
def test_member_cannot_manage(self)                     # neu/, bearbeiten/, termin/, stand/ -> 403
def test_edit_content_creates_new_revision(self)        # Inhalt ändern -> version 2; nur Titel ändern -> weiter version 1
def test_activate_without_revision_fails(self)
def test_status_hides_names_until_agreed(self)          # Name fehlt im HTML; nach safety_names_agreed=True vorhanden
def test_text_answer_is_escaped(self)                   # Antwort "<script>x</script>" erscheint als &lt;script&gt;
def test_draft_hidden_from_members(self)                # Entwurf: nicht in der Liste, Detail 404 für Mitglied
def test_trainings_404_when_subarea_off(self)           # safety_trainings_enabled False -> 404
def test_formset_rejects_31_fields(self)
```

- [ ] **Step 2: Fehlschlag bestätigen.**
- [ ] **Step 3: Umsetzen.** Platzhalter-Route aus Task 2 ersetzen.
- [ ] **Step 4: Prüfen:** `core.test_safety_views core.test_safety_module core.test_safety_models core.test_csp_templates core.test_glossary core.test_ui_umlauts_regressions` grün; Ruff ohne Befund.
- [ ] **Step 5: Commit** `Arbeitssicherheit: Unterweisungen mit Formular, Termin und Stand`.

---

### Task 4: Mitgelieferte Vorlagen, Übersetzung, Doku

**Files:**
- Create: `core/safety_presets.py`, `core/test_safety_presets.py`, `docs/ARBEITSSICHERHEIT.md`
- Modify: `core/safety_views.py` und `core/urls.py` (Route `arbeitssicherheit/vorlagen/uebernehmen/`, Name `safety_presets_install`, nur POST, nur Verwaltende), `templates/core/safety_trainings.html` (Schaltfläche „Mitgelieferte Vorlagen übernehmen“ für Verwaltende), `locale/en/LC_MESSAGES/*.po` und `.mo` (über `scripts/i18n_catalog.py extract` und `compile`), `CHANGELOG.md` (Eintrag im Abschnitt „Unveröffentlicht“, vor dem Eintrag „**Python 3.15:**“)

**Interfaces:**
- Consumes: `SafetyForm`, `publish_revision` aus Task 1.
- Produces: `PRESETS: tuple[dict, ...]`; `install_presets(station, user) -> int` (Anzahl neu angelegter Vorlagen; vorhandene Titel werden übersprungen; jede neue Vorlage ist `DRAFT` mit Version 1).

Jede Vorlage beginnt im Inhalt mit der Zeile
`Entwurf: Inhalte mit Fachkraft für Arbeitssicherheit und Betriebsarzt an die Wache anpassen.`
und hat dieselben zwei Pflichtfelder vom Typ `confirm`: „Ich habe die Inhalte verstanden.“ und „Ich weiß, an wen ich mich bei Fragen wende.“ Intervall überall 12 Monate.

| Titel | Rechtsgrundlage | mündlich | Inhalt (Stichpunkte, je eine Zeile mit „- “) |
| --- | --- | --- | --- |
| Allgemeine Sicherheitsunterweisung | § 12 ArbSchG, § 4 DGUV Vorschrift 1 | nein | Gefahren am Arbeitsplatz und Schutzmaßnahmen laut Gefährdungsbeurteilung; Verhalten bei Unfällen und Meldewege; Ansprechpersonen: Sicherheitsbeauftragte, Fachkraft für Arbeitssicherheit, Betriebsarzt; Gefahren und Mängel sofort melden |
| Infektionsschutz und Biostoffe | § 14 BioStoffV, TRBA 250 | ja | Übertragungswege und Schutzstufen im Rettungsdienst; Händehygiene, Schutzkleidung und sichere Instrumente; Verhalten nach Stich- und Schnittverletzungen: Sofortmaßnahmen und Meldeweg; Hygieneplan, Hautschutzplan und Betriebsanweisung der Wache; Arbeitsmedizinische Vorsorge und Impfangebot |
| Gefahrstoffe und Desinfektionsmittel | § 14 GefStoffV | ja | Verwendete Mittel und ihre Kennzeichnung; Betriebsanweisungen und Sicherheitsdatenblätter: wo sie liegen; Dosierung, Einwirkzeit, Lüften, Schutzhandschuhe und Schutzbrille; Verhalten bei Verschütten, Haut- und Augenkontakt |
| Heben und Tragen | § 4 LasthandhabV | nein | Rückengerechtes Heben, Tragen und Umlagern; Tragestuhl, Trage und Treppentransport richtig einsetzen; Hilfsmittel nutzen und Unterstützung anfordern |
| Brandschutz, Flucht- und Rettungswege | § 6 Abs. 3 ArbStättV, ASR A2.2 | nein | Flucht- und Rettungsplan der Wache, Sammelstelle; Standorte und Bedienung der Feuerlöscher; Verhalten im Brandfall und Alarmierung; Brandschutzhelfer der Wache |
| Schutzausrüstung im Rettungsdienst | §§ 29 bis 31 DGUV Vorschrift 1, DGUV Regel 105-003 | nein | Welche Schutzausrüstung wann zu tragen ist; Anlegen, Ablegen und Kontrolle vor der Benutzung; Wäsche, Desinfektion und Aussonderung; Schäden melden |
| Fahrzeuge und Einsatzfahrten | DGUV Vorschrift „Fahrzeuge“ | nein | Kontrolle des Fahrzeugs vor Fahrtantritt; Sichern von Personen, Trage und Material; Einweisen und Rangieren, Fahrzeughalle und Tore; Verhalten bei Fahrten mit Sonderrechten |
| Übergriffe und belastende Einsätze | DGUV Information 205-027, DGUV Information 207-012 | nein | Eigenschutz, Rückzug und Nachalarmierung; Meldeweg nach einem Übergriff; Angebote nach belastenden Einsätzen und Ansprechpersonen |

`docs/ARBEITSSICHERHEIT.md` enthält genau diese Abschnitte, knapp:

1. **Zweck und Schalter:** die drei Schalter und ihre Wirkung.
2. **Was das Modul speichert und was nicht:** die Nicht-Ziele und Anti-Ziele aus der Spec.
3. **Unterweisungen:** Ablauf Selbst-Bestätigung und mündlicher Termin; Fristregel; wer verwaltet.
4. **Rechtlicher Rahmen (keine Rechtsberatung):** § 12 ArbSchG und § 4 DGUV Vorschrift 1 (vor Aufnahme der Tätigkeit, dann mindestens jährlich); § 14 BioStoffV und § 14 GefStoffV (mündlich, mindestens jährlich, Inhalt und Zeitpunkt festhalten, Bestätigung durch die unterwiesene Person; ob eine elektronische Bestätigung die Unterschrift erfüllt, ist nicht abschließend geklärt); Aufbewahrung der Nachweise gesetzlich nicht beziffert, üblich fünf Jahre, vom Betreiber festzulegen.
5. **Mitbestimmung und Datenschutz:** § 72 Abs. 3 und Abs. 4 Nr. 7 LPVG NRW, Dienstvereinbarung empfohlen; § 18 DSG NRW; Namen offener Personen nur mit dem Schalter.
6. **Ausbau:** Schritte 2 und 3 aus der Spec.

- [ ] **Step 1: Tests schreiben** in `core/test_safety_presets.py`:

```python
def test_presets_are_valid(self)                 # 8 Einträge, eindeutige Titel, validate_fields je Vorlage ok, Inhalt beginnt mit "Entwurf:"
def test_install_creates_drafts_once(self)       # erster Aufruf 8, zweiter 0; alle DRAFT, jede mit Version 1
def test_oral_flags(self)                        # genau "Infektionsschutz und Biostoffe" und "Gefahrstoffe und Desinfektionsmittel" haben requires_oral_part
def test_install_route_requires_manager(self)    # Mitglied 403; Schichtleitung POST -> 8 Vorlagen
def test_presets_stay_inside_station(self)       # zweite Wache bleibt bei 0
```

- [ ] **Step 2: Fehlschlag bestätigen.**
- [ ] **Step 3: Umsetzen.**
- [ ] **Step 4: Übersetzen:** `scripts/i18n_catalog.py extract`, jede neue Meldung in `locale/en` übersetzen (Unterweisung = „safety briefing“, Formularvorlage = „form template“, Nachweis = „record“, Termin = „session“, Arbeitssicherheit = „Occupational safety“), dann `compile` und `check`.
- [ ] **Step 5: Doku und Changelog schreiben.**
- [ ] **Step 6: Prüfen:** `core.test_safety_presets core.test_i18n_catalog core.test_glossary core.test_ui_umlauts_regressions` grün; `scripts/i18n_catalog.py check` ohne Befund; Ruff ohne Befund.
- [ ] **Step 7: Commit** `Arbeitssicherheit: mitgelieferte Vorlagen, Übersetzung und Doku`.
