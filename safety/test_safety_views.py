"""Arbeitssicherheit: Unterweisungen in der Oberfläche (Liste, Formular, Termin, Stand)."""

from datetime import date, datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from core.models import AuditEvent, Membership, Station
from core.terminal_models import StationTerminalCode
from safety.models import MAX_FIELDS, SafetyForm, SafetyRecord, SafetySession
from safety.services import publish_revision

NOW = datetime(2026, 6, 15, 10, 0, tzinfo=ZoneInfo("Europe/Berlin"))
TODAY = date(2026, 6, 15)
PASSWORD = "Test-Password-12345"

FIELDS = [
    {"key": "f1", "label": "Verstanden", "type": "confirm", "options": [], "required": True},
    {"key": "f2", "label": "Anmerkung", "type": "text", "options": [], "required": False},
]


def formset_data(rows, prefix="form"):
    """POST-Daten des Feldeditors; ``rows`` = Liste von Wörterbüchern."""
    data = {f"{prefix}-TOTAL_FORMS": str(len(rows)), f"{prefix}-INITIAL_FORMS": "0"}
    for i, row in enumerate(rows):
        for key, value in row.items():
            data[f"{prefix}-{i}-{key}"] = value
    return data


class SafetyViewBase(TestCase):
    def setUp(self):
        patcher = mock.patch("safety.views._now", return_value=NOW)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.station = Station.objects.create(name="Wache Sicher", slug="wache-sicher", safety_enabled=True)
        self.other = Station.objects.create(name="Wache Fremd", slug="wache-fremd", safety_enabled=True)
        self.admin = self.person("admin", Membership.Role.ADMIN, first_name="Ada", last_name="Leitung")
        self.member = self.person("member", Membership.Role.MEMBER, first_name="Max", last_name="Muster")
        self.form = self.training("Brandschutz")

    def person(self, name, role, station=None, **extra):
        user = User.objects.create_user(
            name, password=PASSWORD, **{k: v for k, v in extra.items() if k.endswith("name")}
        )
        Membership.objects.create(
            user=user,
            station=station or self.station,
            role=role,
            **{k: v for k, v in extra.items() if not k.endswith("name")},
        )
        return user

    def training(self, title, fields=None, station=None, status=SafetyForm.Status.ACTIVE, **extra):
        station = station or self.station
        owner = (
            self.admin
            if station == self.station
            else self.person(f"owner-{station.pk}-{title}", Membership.Role.ADMIN, station)
        )
        form = SafetyForm.objects.create(station=station, title=title, status=status, created_by=owner, **extra)
        publish_revision(
            form, content="Zeile eins\nZeile zwei", fields=FIELDS if fields is None else fields, user=owner
        )
        return form

    def url(self, name, pk=None):
        return reverse(name, args=[pk]) if pk is not None else reverse(name)

    def login(self, user):
        self.client.force_login(user)

    def data(self, form, **answers):
        """POST-Daten der Selbstbestätigung: Antworten plus die angezeigte Version."""
        return {"revision": str(form.latest_revision.pk), **answers}


class ConfirmTests(SafetyViewBase):
    def test_member_confirms_simple_training(self):
        self.login(self.member)
        response = self.client.post(
            self.url("safety_training_confirm", self.form.pk), self.data(self.form, f1="on", f2="alles klar")
        )
        self.assertRedirects(response, self.url("safety_training_detail", self.form.pk), fetch_redirect_response=False)
        record = SafetyRecord.objects.get()
        self.assertEqual(record.user, self.member)
        self.assertEqual(
            record.answers,
            [
                {"label": "Verstanden", "type": "confirm", "value": True},
                {"label": "Anmerkung", "type": "text", "value": "alles klar"},
            ],
        )
        event = AuditEvent.objects.get(action="safety.training_confirmed")
        self.assertNotIn("alles klar", str(event.metadata))
        page = self.client.get(response.url)
        self.assertContains(page, "Unterweisung bestätigt.")

    def test_detail_page_carries_displayed_revision(self):
        self.login(self.member)
        page = self.client.get(self.url("safety_training_detail", self.form.pk))
        self.assertContains(page, f'<input type="hidden" name="revision" value="{self.form.latest_revision.pk}">')

    def test_stale_revision_records_nothing(self):
        self.login(self.member)
        old = self.form.latest_revision
        publish_revision(self.form, content="Neu", fields=FIELDS, user=self.admin)
        response = self.client.post(
            self.url("safety_training_confirm", self.form.pk), {"revision": str(old.pk), "f1": "on"}, follow=True
        )
        self.assertRedirects(response, self.url("safety_training_detail", self.form.pk))
        self.assertContains(
            response, "Die Unterweisung wurde inzwischen geändert. Bitte lies die neue Version und bestätige dann."
        )
        self.assertEqual(SafetyRecord.objects.count(), 0)
        self.assertFalse(AuditEvent.objects.filter(action="safety.training_confirmed").exists())

    def test_missing_or_malformed_revision_records_nothing(self):
        self.login(self.member)
        url = self.url("safety_training_confirm", self.form.pk)
        for value in (None, "", "abc", "\u00b2", "-1", "1.0"):
            with self.subTest(value=value):
                data = {"f1": "on"} if value is None else {"f1": "on", "revision": value}
                response = self.client.post(url, data, follow=True)
                self.assertContains(response, "Die Unterweisung wurde inzwischen geändert.")
        self.assertEqual(SafetyRecord.objects.count(), 0)

    def test_current_revision_records_that_version(self):
        self.login(self.member)
        publish_revision(self.form, content="Neu", fields=FIELDS, user=self.admin)
        self.client.post(self.url("safety_training_confirm", self.form.pk), self.data(self.form, f1="on"))
        self.assertEqual(SafetyRecord.objects.get().revision.version, 2)

    def test_missing_required_confirm_is_rejected(self):
        self.login(self.member)
        response = self.client.post(self.url("safety_training_confirm", self.form.pk), self.data(self.form, f2="x"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(SafetyRecord.objects.count(), 0)
        self.assertContains(response, "Bitte Eingaben prüfen.")
        self.assertContains(response, "Dieses Feld ist zwingend erforderlich.")

    def test_second_confirmation_same_day_is_refused(self):
        self.login(self.member)
        url = self.url("safety_training_confirm", self.form.pk)
        self.client.post(url, self.data(self.form, f1="on"))
        response = self.client.post(url, self.data(self.form, f1="on"), follow=True)
        self.assertContains(response, "Das ist bereits bestätigt.")
        self.assertEqual(SafetyRecord.objects.count(), 1)

    def test_oral_training_needs_open_session(self):
        oral = self.training("Hygiene mündlich", fields=[], requires_oral_part=True)
        self.login(self.member)
        detail = self.client.get(self.url("safety_training_detail", oral.pk))
        self.assertContains(
            detail, "Diese Unterweisung findet mündlich statt. Bestätigen kannst du sie nach einem Termin."
        )
        url = self.url("safety_training_confirm", oral.pk)
        self.client.post(url, {})
        self.assertEqual(SafetyRecord.objects.count(), 0)
        session = SafetySession.objects.create(
            station=self.station,
            form=oral,
            revision=oral.latest_revision,
            held_on=TODAY,
            instructor=self.admin,
            created_by=self.admin,
        )
        detail = self.client.get(self.url("safety_training_detail", oral.pk))
        self.assertContains(detail, 'name="session"')
        self.assertContains(detail, "Ada Leitung")
        self.assertNotContains(detail, "findet mündlich statt")
        self.client.post(url, {"session": str(session.pk)})
        self.assertEqual(SafetyRecord.objects.get().session, session)

    def test_closed_session_is_rejected(self):
        oral = self.training("Hygiene mündlich", fields=[], requires_oral_part=True)
        session = SafetySession.objects.create(
            station=self.station,
            form=oral,
            revision=oral.latest_revision,
            held_on=TODAY - timedelta(days=15),
            instructor=self.admin,
            created_by=self.admin,
        )
        self.login(self.member)
        response = self.client.post(
            self.url("safety_training_confirm", oral.pk), {"session": str(session.pk)}, follow=True
        )
        self.assertContains(response, "Dieser Termin ist nicht mehr offen.")
        self.assertEqual(SafetyRecord.objects.count(), 0)

    def test_terminal_account_cannot_confirm(self):
        service = User.objects.create_user("terminal-dienst")
        Membership.objects.create(user=service, station=self.station, role=Membership.Role.MEMBER)
        StationTerminalCode.objects.create(station=self.station, code_hash="x", service_user=service)
        self.client.force_login(service)
        detail = self.client.get(self.url("safety_training_detail", self.form.pk))
        self.assertNotContains(detail, "Unterweisung bestätigen")
        with self.assertLogs("django.request", "WARNING"):
            response = self.client.post(self.url("safety_training_confirm", self.form.pk), {"f1": "on"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(SafetyRecord.objects.count(), 0)

    def test_text_answer_is_escaped(self):
        self.login(self.member)
        self.client.post(
            self.url("safety_training_confirm", self.form.pk), self.data(self.form, f1="on", f2="<script>x</script>")
        )
        page = self.client.get(self.url("safety_training_detail", self.form.pk))
        self.assertContains(page, "&lt;script&gt;x&lt;/script&gt;")
        self.assertNotContains(page, "<script>x</script>")

    def test_content_is_escaped(self):
        form = self.training("Mit HTML")
        rev = publish_revision(form, content="<b>fett</b>", fields=[], user=self.admin)
        self.assertEqual(rev.version, 2)
        self.login(self.member)
        page = self.client.get(self.url("safety_training_detail", form.pk))
        self.assertContains(page, "&lt;b&gt;fett&lt;/b&gt;")

    def test_choice_and_yes_no_fields(self):
        fields = [
            {"key": "f1", "label": "Sicher?", "type": "yes_no", "options": [], "required": True},
            {"key": "f2", "label": "Stufe", "type": "choice", "options": ["A", "B"], "required": True},
        ]
        form = self.training("Auswahl", fields=fields)
        self.login(self.member)
        url = self.url("safety_training_confirm", form.pk)
        self.client.post(url, self.data(form, f1="yes", f2="C"))
        self.assertEqual(SafetyRecord.objects.count(), 0)
        self.client.post(url, self.data(form, f1="no", f2="B"))
        self.assertEqual(
            SafetyRecord.objects.get().answers,
            [
                {"label": "Sicher?", "type": "yes_no", "value": False},
                {"label": "Stufe", "type": "choice", "value": "B"},
            ],
        )


class AccessTests(SafetyViewBase):
    def routes(self, pk):
        return [
            ("get", "safety_training_detail", pk),
            ("post", "safety_training_confirm", pk),
            ("get", "safety_form_edit", pk),
            ("get", "safety_session_create", pk),
            ("get", "safety_training_status", pk),
        ]

    def test_other_station_gets_404_everywhere(self):
        foreign = self.training("Fremd", station=self.other)
        for user in (self.admin, self.member):
            self.login(user)
            for method, name, pk in self.routes(foreign.pk):
                with self.subTest(user=user.username, route=name):
                    response = getattr(self.client, method)(
                        self.url(name, pk), {"f1": "on"} if method == "post" else None
                    )
                    self.assertEqual(response.status_code, 404)
        self.assertEqual(SafetyRecord.objects.count(), 0)

    def test_member_cannot_manage(self):
        session = SafetySession.objects.create(
            station=self.station,
            form=self.form,
            revision=self.form.latest_revision,
            held_on=TODAY,
            instructor=self.admin,
            created_by=self.admin,
        )
        cashier = self.person("kasse", Membership.Role.CASHIER)
        for user in (self.member, cashier):
            self.login(user)
            with self.subTest(user=user.username):
                for method, name, args, data in (
                    ("get", "safety_form_create", [], None),
                    ("post", "safety_form_create", [], {"title": "X"}),
                    ("post", "safety_presets_install", [], {}),
                    ("get", "safety_form_edit", [self.form.pk], None),
                    ("post", "safety_form_edit", [self.form.pk], {"title": "X"}),
                    ("get", "safety_session_create", [self.form.pk], None),
                    (
                        "post",
                        "safety_session_create",
                        [self.form.pk],
                        {"held_on": TODAY.isoformat(), "instructor": self.admin.pk},
                    ),
                    ("get", "safety_training_status", [self.form.pk], None),
                    ("get", "safety_session_signlist", [self.form.pk, session.pk], None),
                ):
                    with self.assertLogs("django.request", "WARNING"):
                        response = getattr(self.client, method)(reverse(name, args=args), data)
                        self.assertEqual(response.status_code, 403, f"{user.username}: {method} {name}")
        self.assertEqual(SafetyForm.objects.count(), 1)
        self.assertEqual(SafetySession.objects.count(), 1)

    def test_cashier_can_read_and_confirm(self):
        cashier = self.person("kasse", Membership.Role.CASHIER)
        self.login(cashier)
        for url in (
            self.url("safety_dashboard"),
            self.url("safety_trainings"),
            self.url("safety_training_detail", self.form.pk),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        response = self.client.post(self.url("safety_training_confirm", self.form.pk), self.data(self.form, f1="on"))
        self.assertRedirects(response, self.url("safety_training_detail", self.form.pk), fetch_redirect_response=False)
        self.assertTrue(SafetyRecord.objects.filter(form=self.form, user=cashier).exists())

    def test_safety_lead_member_can_manage(self):
        lead = self.person("sicherheit", Membership.Role.MEMBER, is_safety_lead=True)
        self.login(lead)
        self.assertEqual(self.client.get(self.url("safety_form_create")).status_code, 200)

    def test_draft_hidden_from_members(self):
        draft = self.training("Entwurf-Thema", status=SafetyForm.Status.DRAFT)
        self.login(self.member)
        self.assertNotContains(self.client.get(self.url("safety_trainings")), "Entwurf-Thema")
        self.assertEqual(self.client.get(self.url("safety_training_detail", draft.pk)).status_code, 404)
        self.assertEqual(self.client.post(self.url("safety_training_confirm", draft.pk), {"f1": "on"}).status_code, 404)
        self.login(self.admin)
        self.assertContains(self.client.get(self.url("safety_trainings")), "Entwurf-Thema")
        self.assertEqual(self.client.get(self.url("safety_training_detail", draft.pk)).status_code, 200)

    def test_trainings_404_when_subarea_off(self):
        Station.objects.filter(pk=self.station.pk).update(safety_trainings_enabled=False)
        self.login(self.admin)
        for name, pk in [
            ("safety_trainings", None),
            ("safety_form_create", None),
            ("safety_training_detail", self.form.pk),
            ("safety_training_confirm", self.form.pk),
            ("safety_form_edit", self.form.pk),
            ("safety_session_create", self.form.pk),
            ("safety_training_status", self.form.pk),
        ]:
            with self.subTest(name):
                self.assertEqual(
                    self.client.get(self.url(name, pk)).status_code
                    if name != "safety_training_confirm"
                    else self.client.post(self.url(name, pk)).status_code,
                    404,
                )

    def test_auditor_is_refused(self):
        auditor = self.person("pruefer", Membership.Role.AUDITOR)
        self.login(auditor)
        with self.assertLogs("django.request", "WARNING"):
            self.assertEqual(self.client.get(self.url("safety_trainings")).status_code, 403)


class ListTests(SafetyViewBase):
    def test_member_list_shows_own_state_and_no_management(self):
        self.login(self.member)
        page = self.client.get(self.url("safety_trainings"))
        self.assertContains(page, "offen")
        self.assertNotContains(page, "Neue Formularvorlage")
        self.assertNotContains(page, "von 2 unterwiesen")

    def test_manager_list_shows_counts_and_links(self):
        self.login(self.admin)
        page = self.client.get(self.url("safety_trainings"))
        self.assertContains(page, "0 von 2 unterwiesen")
        self.assertContains(page, "Neue Formularvorlage")
        self.assertContains(page, self.url("safety_training_status", self.form.pk))


class FormEditTests(SafetyViewBase):
    def post_form(self, *, title="Neu", content="Text", rows=(), status="draft", pk=None, **extra):
        data = {"title": title, "legal_basis": "", "interval_months": "", "status": status, "content": content}
        data.update(extra)
        data.update(formset_data(list(rows)))
        url = self.url("safety_form_edit", pk) if pk else self.url("safety_form_create")
        return self.client.post(url, data)

    def test_create_publishes_version_one_with_keys(self):
        self.login(self.admin)
        rows = [
            {"label": "Verstanden", "type": "confirm", "required": "on"},
            {"label": "", "type": "confirm"},
            {"label": "Stufe", "type": "choice", "options": "A\n\nB\n"},
        ]
        response = self.post_form(rows=rows, status="active", interval_months="12")
        form = SafetyForm.objects.get(title="Neu")
        self.assertRedirects(response, self.url("safety_training_detail", form.pk))
        revision = form.latest_revision
        self.assertEqual(revision.version, 1)
        self.assertEqual(
            revision.fields,
            [
                {"key": "f1", "label": "Verstanden", "type": "confirm", "options": [], "required": True},
                {"key": "f2", "label": "Stufe", "type": "choice", "options": ["A", "B"], "required": False},
            ],
        )
        self.assertEqual(form.interval_months, 12)
        self.assertEqual(form.created_by, self.admin)
        self.assertEqual(form.station, self.station)

    def test_edit_content_creates_new_revision(self):
        self.login(self.admin)
        pk = self.form.pk
        initial = [
            {"label": "Verstanden", "type": "confirm", "required": "on"},
            {"label": "Anmerkung", "type": "text"},
        ]

        def edit(**kw):
            data = {
                "title": kw.pop("title", "Brandschutz"),
                "legal_basis": "",
                "interval_months": "",
                "status": "active",
                "content": kw.pop("content", "Zeile eins\nZeile zwei"),
            }
            data.update(formset_data(initial, "form"))
            data["form-INITIAL_FORMS"] = "2"
            for i, row in enumerate(initial):
                data[f"form-{i}-label"] = row["label"]
            return self.client.post(self.url("safety_form_edit", pk), data)

        edit(title="Brandschutz neu")
        self.form.refresh_from_db()
        self.assertEqual(self.form.title, "Brandschutz neu")
        self.assertEqual(self.form.revisions.count(), 1, "Nur Metadaten: keine neue Version")
        edit(title="Brandschutz neu", content="Anderer Text")
        self.assertEqual(self.form.revisions.count(), 2)
        self.assertEqual(self.form.latest_revision.content, "Anderer Text")
        self.assertEqual(self.form.latest_revision.fields, FIELDS)
        old = self.form.revisions.get(version=1)
        self.assertEqual(old.content, "Zeile eins\nZeile zwei")

    def test_edit_fields_creates_new_revision(self):
        self.login(self.admin)
        data = {
            "title": "Brandschutz",
            "legal_basis": "",
            "interval_months": "",
            "status": "active",
            "content": "Zeile eins\nZeile zwei",
        }
        data.update(formset_data([{"label": "Nur noch eins", "type": "text"}]))
        data["form-INITIAL_FORMS"] = "2"
        data["form-TOTAL_FORMS"] = "2"
        data["form-1-label"] = ""
        self.client.post(self.url("safety_form_edit", self.form.pk), data)
        self.assertEqual(self.form.revisions.count(), 2)
        self.assertEqual([f["label"] for f in self.form.latest_revision.fields], ["Nur noch eins"])

    def test_activate_without_revision_fails(self):
        self.login(self.admin)
        response = self.post_form(title="Leer", content="", status="active")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Zum Inkraftsetzen braucht die Vorlage einen Inhalt oder Felder.")
        self.assertFalse(SafetyForm.objects.filter(title="Leer").exists())
        response = self.post_form(title="Leer", content="", status="draft")
        self.assertEqual(SafetyForm.objects.get(title="Leer").revisions.count(), 0)

    def test_duplicate_title_is_a_form_error(self):
        self.login(self.admin)
        response = self.post_form(title="Brandschutz")
        self.assertContains(response, "Eine Formularvorlage mit diesem Titel gibt es schon.")

    def test_choice_needs_two_options(self):
        self.login(self.admin)
        response = self.post_form(rows=[{"label": "Stufe", "type": "choice", "options": "A"}])
        self.assertContains(response, "Eine Auswahl braucht 2 bis 10 Antworten.")
        self.assertFalse(SafetyForm.objects.filter(title="Neu").exists())

    def test_formset_rejects_31_fields(self):
        self.login(self.admin)
        rows = [{"label": f"Feld {i}", "type": "confirm"} for i in range(MAX_FIELDS + 1)]
        response = self.post_form(rows=rows)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(SafetyForm.objects.filter(title="Neu").exists())
        rows = rows[:MAX_FIELDS]
        self.post_form(rows=rows)
        self.assertEqual(len(SafetyForm.objects.get(title="Neu").latest_revision.fields), MAX_FIELDS)

    def test_concurrent_publish_collision_is_not_a_500(self):
        from django.db import IntegrityError

        self.login(self.admin)
        with mock.patch("safety.views.publish_revision", side_effect=IntegrityError("unique")):
            response = self.post_form(title="Brandschutz", pk=self.form.pk, content="Neu", rows=[])
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "gleichzeitig geändert")
        self.assertEqual(self.form.revisions.count(), 1)

    def test_edit_form_shows_existing_fields_and_help_text(self):
        self.login(self.admin)
        page = self.client.get(self.url("safety_form_edit", self.form.pk))
        self.assertContains(page, "Verstanden")
        self.assertContains(page, "Keine Gesundheits-, Patienten- oder Einsatzdaten eintragen.")


class SessionAndStatusTests(SafetyViewBase):
    def test_create_session_binds_current_revision(self):
        self.login(self.admin)
        response = self.client.post(
            self.url("safety_session_create", self.form.pk),
            {"held_on": TODAY.isoformat(), "instructor": self.admin.pk},
        )
        self.assertRedirects(response, self.url("safety_training_detail", self.form.pk))
        session = SafetySession.objects.get()
        self.assertEqual(session.revision, self.form.latest_revision)
        self.assertEqual(session.station, self.station)

    def test_session_date_limits(self):
        self.login(self.admin)
        url = self.url("safety_session_create", self.form.pk)
        for day in (TODAY + timedelta(days=1), TODAY - timedelta(days=15)):
            self.client.post(url, {"held_on": day.isoformat(), "instructor": self.admin.pk})
        self.assertEqual(SafetySession.objects.count(), 0)
        self.client.post(url, {"held_on": (TODAY - timedelta(days=14)).isoformat(), "instructor": self.admin.pk})
        self.assertEqual(SafetySession.objects.count(), 1)

    def test_instructor_must_belong_to_station(self):
        foreign = self.person("fremd", Membership.Role.MEMBER, station=self.other)
        self.login(self.admin)
        self.client.post(
            self.url("safety_session_create", self.form.pk), {"held_on": TODAY.isoformat(), "instructor": foreign.pk}
        )
        self.assertEqual(SafetySession.objects.count(), 0)

    def test_session_needs_active_form(self):
        draft = self.training("Entwurf", status=SafetyForm.Status.DRAFT)
        self.login(self.admin)
        response = self.client.get(self.url("safety_session_create", draft.pk), follow=True)
        self.assertContains(response, "Einen Termin gibt es nur für Formularvorlagen")

    def test_status_hides_names_until_agreed(self):
        self.login(self.admin)
        url = self.url("safety_training_status", self.form.pk)
        page = self.client.get(url)
        self.assertContains(page, "0 von 2 unterwiesen")
        self.assertContains(page, "2 offen")
        self.assertContains(page, "Namen sind ausgeblendet. Die Wache kann sie unter Einstellungen einschalten.")
        self.assertNotContains(page, "Max Muster")
        Station.objects.filter(pk=self.station.pk).update(safety_names_agreed=True)
        page = self.client.get(url)
        self.assertContains(page, "Max Muster")
        self.assertNotContains(page, "Namen sind ausgeblendet")

    def test_status_counts_after_confirmation(self):
        self.login(self.member)
        self.client.post(self.url("safety_training_confirm", self.form.pk), self.data(self.form, f1="on"))
        self.login(self.admin)
        page = self.client.get(self.url("safety_training_status", self.form.pk))
        self.assertContains(page, "1 von 2 unterwiesen")


class ReviewFixTests(SafetyViewBase):
    def oral_session(self, station=None, **kw):
        station = station or self.station
        oral = self.training("Mündlich", fields=[], requires_oral_part=True, station=station)
        owner = oral.created_by
        return oral, SafetySession.objects.create(
            station=station,
            form=oral,
            revision=oral.latest_revision,
            held_on=TODAY,
            instructor=owner,
            created_by=owner,
        )

    def test_foreign_station_session_id_is_404(self):
        _foreign_form, foreign_session = self.oral_session(station=self.other)
        own_oral, _own_session = self.oral_session()
        self.login(self.member)
        response = self.client.post(
            self.url("safety_training_confirm", own_oral.pk), {"session": str(foreign_session.pk)}
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(SafetyRecord.objects.count(), 0)

    def test_session_of_another_form_is_404(self):
        _oral, session = self.oral_session()
        self.login(self.member)
        response = self.client.post(
            self.url("safety_training_confirm", self.form.pk), {"session": str(session.pk), "f1": "on"}
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(SafetyRecord.objects.count(), 0)

    def test_auditor_cannot_confirm_or_view(self):
        _oral, session = self.oral_session()
        auditor = self.person("pruefer", Membership.Role.AUDITOR)
        self.login(auditor)
        url = self.url("safety_training_confirm", self.form.pk)
        for data in ({"f1": "on"}, {"f1": "on", "session": str(session.pk)}):
            with self.assertLogs("django.request", "WARNING"):
                self.assertEqual(self.client.post(url, data).status_code, 403)
        with self.assertLogs("django.request", "WARNING"):
            self.assertEqual(self.client.get(self.url("safety_training_detail", self.form.pk)).status_code, 403)
        self.assertEqual(SafetyRecord.objects.count(), 0)

    def test_non_ascii_digit_session_is_404(self):
        self.login(self.member)
        response = self.client.post(
            self.url("safety_training_confirm", self.form.pk), {"session": "\u00b2", "f1": "on"}
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(SafetyRecord.objects.count(), 0)

    def test_required_choice_needs_a_choice(self):
        fields = [{"key": "f1", "label": "Stufe", "type": "choice", "options": ["A", "B"], "required": True}]
        form = self.training("Pflichtauswahl", fields=fields)
        self.login(self.member)
        page = self.client.get(self.url("safety_training_detail", form.pk))
        self.assertContains(page, '<option value="" selected>')
        response = self.client.post(self.url("safety_training_confirm", form.pk), self.data(form, f1=""))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(SafetyRecord.objects.count(), 0)
        self.assertContains(response, "Dieses Feld ist zwingend erforderlich.")

    def test_edit_cannot_publish_empty_version(self):
        self.login(self.admin)
        data = {"title": "Brandschutz", "legal_basis": "", "interval_months": "", "status": "active", "content": ""}
        data.update(formset_data([{"label": "", "type": "confirm"}, {"label": "", "type": "text"}]))
        data["form-INITIAL_FORMS"] = "2"
        response = self.client.post(self.url("safety_form_edit", self.form.pk), data)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Eine Version braucht Inhalt oder mindestens ein Feld.")
        self.assertEqual(self.form.revisions.count(), 1)


class AuditEventTests(SafetyViewBase):
    def payload(self, action):
        event = AuditEvent.objects.get(action=action)
        return event.metadata

    def test_create_audits_status_and_revision(self):
        self.login(self.admin)
        rows = [{"label": "Verstanden", "type": "confirm", "required": "on"}]
        FormEditTests.post_form(self, title="Geheimer Titel", content="Geheimer Inhalt", rows=rows, status="active")
        form = SafetyForm.objects.get(title="Geheimer Titel")
        self.assertEqual(self.payload("safety.revision_published"), {"form_id": form.pk, "version": 1})
        self.assertEqual(self.payload("safety.form_status_changed"), {"form_id": form.pk, "from": "", "to": "active"})
        for event in AuditEvent.objects.filter(action__startswith="safety."):
            self.assertNotIn("Geheim", str(event.metadata))

    def test_edit_audits_status_only_when_it_changes(self):
        self.login(self.admin)
        initial = [{"label": "Verstanden", "type": "confirm", "required": "on"}, {"label": "Anmerkung", "type": "text"}]

        def edit(status, content="Zeile eins\nZeile zwei"):
            data = {
                "title": "Brandschutz",
                "legal_basis": "",
                "interval_months": "",
                "status": status,
                "content": content,
            }
            data.update(formset_data(initial))
            data["form-INITIAL_FORMS"] = "2"
            return self.client.post(self.url("safety_form_edit", self.form.pk), data)

        edit("active")
        self.assertFalse(AuditEvent.objects.filter(action__startswith="safety.").exists())
        edit("archived", content="Neuer Text")
        self.assertEqual(
            self.payload("safety.form_status_changed"), {"form_id": self.form.pk, "from": "active", "to": "archived"}
        )
        self.assertEqual(self.payload("safety.revision_published"), {"form_id": self.form.pk, "version": 2})

    def test_session_created_audit(self):
        self.login(self.admin)
        self.client.post(
            self.url("safety_session_create", self.form.pk), {"held_on": TODAY.isoformat(), "instructor": self.admin.pk}
        )
        session = SafetySession.objects.get()
        self.assertEqual(
            self.payload("safety.session_created"),
            {"form_id": self.form.pk, "version": 1, "session_id": session.pk, "held_on": "2026-06-15"},
        )

    def test_presets_installed_audit(self):
        self.login(self.admin)
        self.client.post(self.url("safety_presets_install"))
        self.assertEqual(self.payload("safety.presets_installed"), {"count": 8})
        self.client.post(self.url("safety_presets_install"))
        self.assertEqual(AuditEvent.objects.filter(action="safety.presets_installed").count(), 1)


class SessionRowTests(SafetyViewBase):
    def setUp(self):
        super().setUp()
        self.oral = self.training("Mündlich", fields=[], requires_oral_part=True)

    def session(self, form=None, revision=None):
        form = form or self.oral
        return SafetySession.objects.create(
            station=self.station,
            form=form,
            revision=revision or form.latest_revision,
            held_on=TODAY,
            instructor=self.admin,
            created_by=self.admin,
        )

    def test_session_of_latest_version_has_no_note(self):
        self.session()
        self.login(self.member)
        page = self.client.get(self.url("safety_training_detail", self.oral.pk))
        self.assertContains(page, "Version 1")
        self.assertNotContains(page, "Dieser Termin gilt für Version")

    def test_session_of_older_version_gets_note(self):
        self.session()
        publish_revision(self.oral, content="Neu", fields=[], user=self.admin)
        self.login(self.member)
        page = self.client.get(self.url("safety_training_detail", self.oral.pk))
        self.assertContains(page, "Dieser Termin gilt für Version 1.")
        self.assertContains(page, "Unterweisende Person: Ada Leitung &middot; Version 1")

    def test_signlist_link_only_for_managers(self):
        session = self.session()
        link = f"/arbeitssicherheit/unterweisungen/{self.oral.pk}/termine/{session.pk}/liste/"
        self.login(self.admin)
        page = self.client.get(self.url("safety_training_detail", self.oral.pk))
        self.assertContains(page, link)
        self.assertContains(page, "Liste zum Unterschreiben")
        self.login(self.member)
        page = self.client.get(self.url("safety_training_detail", self.oral.pk))
        self.assertNotContains(page, "Liste zum Unterschreiben")


class SignListTests(SafetyViewBase):
    def setUp(self):
        super().setUp()
        self.form.legal_basis = "§ 12 ArbSchG"
        self.form.save()
        self.session = SafetySession.objects.create(
            station=self.station,
            form=self.form,
            revision=self.form.latest_revision,
            held_on=TODAY,
            instructor=self.admin,
            created_by=self.admin,
        )

    def link(self, form=None, session=None):
        form, session = form or self.form, session or self.session
        return reverse("safety_session_signlist", args=[form.pk, session.pk])

    def test_route_path(self):
        self.assertEqual(
            self.link(),
            f"/arbeitssicherheit/unterweisungen/{self.form.pk}/termine/{self.session.pk}/liste/",
        )

    def test_manager_sees_sorted_names_and_header(self):
        self.person("zeta", Membership.Role.MEMBER, first_name="zora", last_name="Zeta")
        self.person("anna", Membership.Role.MEMBER, first_name="Anna", last_name="Adler")
        self.login(self.admin)
        response = self.client.get(self.link())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Teilnehmerliste")
        self.assertContains(response, "Brandschutz")
        self.assertContains(response, "Version 1")
        self.assertContains(response, "15.06.2026")
        self.assertContains(response, "§ 12 ArbSchG")
        self.assertContains(response, "Unterweisende Person")
        self.assertContains(response, "Unterschrift")
        content = response.content.decode()
        order = [content.index(name) for name in ("Ada Leitung", "Anna Adler", "Max Muster", "zora Zeta")]
        self.assertEqual(order, sorted(order))
        self.assertEqual(content.count('class="paper-row"'), 5)

    def test_excluded_accounts_are_not_listed(self):
        inactive = self.person("inaktiv", Membership.Role.MEMBER, first_name="Ina", last_name="Inaktiv")
        Membership.objects.filter(user=inactive).update(is_active=False)
        self.person("pruefer", Membership.Role.AUDITOR, first_name="Paul", last_name="Pruefer")
        service = User.objects.create_user("terminal-dienst", first_name="Dienst", last_name="Konto")
        Membership.objects.create(user=service, station=self.station, role=Membership.Role.MEMBER)
        StationTerminalCode.objects.create(station=self.station, code_hash="x", service_user=service)
        self.login(self.admin)
        response = self.client.get(self.link())
        for name in ("Ina Inaktiv", "Paul Pruefer", "Dienst Konto"):
            self.assertNotContains(response, name)
        self.assertContains(response, "Max Muster")

    def test_names_shown_regardless_of_names_agreed_and_nothing_stored(self):
        self.assertFalse(self.station.safety_names_agreed)
        self.login(self.admin)
        before = (SafetyRecord.objects.count(), AuditEvent.objects.count())
        self.assertContains(self.client.get(self.link()), "Max Muster")
        self.assertEqual(before, (SafetyRecord.objects.count(), AuditEvent.objects.count()))

    def test_member_gets_403(self):
        self.login(self.member)
        with self.assertLogs("django.request", "WARNING"):
            self.assertEqual(self.client.get(self.link()).status_code, 403)

    def test_post_not_allowed(self):
        self.login(self.admin)
        self.assertEqual(self.client.post(self.link()).status_code, 405)

    def test_foreign_station_is_404(self):
        foreign = self.training("Fremd", station=self.other)
        foreign_session = SafetySession.objects.create(
            station=self.other,
            form=foreign,
            revision=foreign.latest_revision,
            held_on=TODAY,
            instructor=foreign.created_by,
            created_by=foreign.created_by,
        )
        for user in (self.admin, self.member):
            self.login(user)
            self.assertEqual(self.client.get(self.link(foreign, foreign_session)).status_code, 404)
        self.login(self.admin)
        self.assertEqual(
            self.client.get(reverse("safety_session_signlist", args=[self.form.pk, foreign_session.pk])).status_code,
            404,
        )

    def test_session_of_another_form_is_404(self):
        other_form = self.training("Anderes")
        other_session = SafetySession.objects.create(
            station=self.station,
            form=other_form,
            revision=other_form.latest_revision,
            held_on=TODAY,
            instructor=self.admin,
            created_by=self.admin,
        )
        self.login(self.admin)
        self.assertEqual(
            self.client.get(reverse("safety_session_signlist", args=[self.form.pk, other_session.pk])).status_code, 404
        )

    def test_names_are_escaped(self):
        self.person("xss", Membership.Role.MEMBER, first_name="<b>Fett</b>", last_name="<script>x</script>")
        self.login(self.admin)
        response = self.client.get(self.link())
        self.assertContains(response, "&lt;b&gt;Fett&lt;/b&gt;")
        self.assertNotContains(response, "<script>x</script>")

    def test_module_off_is_404(self):
        Station.objects.filter(pk=self.station.pk).update(safety_enabled=False)
        self.login(self.admin)
        self.assertEqual(self.client.get(self.link()).status_code, 404)
        Station.objects.filter(pk=self.station.pk).update(safety_enabled=True, safety_trainings_enabled=False)
        self.assertEqual(self.client.get(self.link()).status_code, 404)


class SmallFixTests(SafetyViewBase):
    def test_dashboard_uses_module_clock(self):
        form = self.training("Kurz", interval_months=2)
        from safety.services import record_confirmation

        record_confirmation(form, self.member, {"f1": True}, now=NOW)
        self.login(self.member)
        page = self.client.get(self.url("safety_dashboard"))
        # „Kurz“ ist am Stichtag erledigt; nur „Brandschutz“ bleibt offen (mit der echten Uhr wären es beide).
        self.assertEqual(page.context["trainings"]["own_open"], 1)

    def test_session_form_error_rendered_once(self):
        self.login(self.admin)
        with mock.patch.object(SafetySession.objects, "create", side_effect=ValidationError("Doppelt-Fehler")):
            response = self.client.post(
                self.url("safety_session_create", self.form.pk),
                {"held_on": TODAY.isoformat(), "instructor": self.admin.pk},
            )
        self.assertContains(response, "Doppelt-Fehler", count=1)


class OversizedIdTests(SafetyViewBase):
    def test_oversized_revision_value_is_a_normal_redirect(self):
        self.login(self.member)
        response = self.client.post(
            self.url("safety_training_confirm", self.form.pk), {"revision": "9" * 5000, "f1": "on"}, follow=True
        )
        self.assertRedirects(response, self.url("safety_training_detail", self.form.pk))
        self.assertContains(response, "Die Unterweisung wurde inzwischen geändert.")
        self.assertEqual(SafetyRecord.objects.count(), 0)

    def test_oversized_session_value_is_404(self):
        self.login(self.member)
        response = self.client.post(
            self.url("safety_training_confirm", self.form.pk), self.data(self.form, session="9" * 5000, f1="on")
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(SafetyRecord.objects.count(), 0)


class TrainingQueryCountTests(SafetyViewBase):
    def test_safety_trainings_query_count_is_constant(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self.login(self.member)
        url = self.url("safety_trainings")
        # Aufwärm-Abfrage (Sitzung/Caches), danach mit 1 vs. 6 Vorlagen vergleichen.
        self.client.get(url)
        with CaptureQueriesContext(connection) as base_ctx:
            response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        for index in range(5):
            self.training(f"Zusatz-{index}", interval_months=12)
        with CaptureQueriesContext(connection) as more_ctx:
            response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(more_ctx), len(base_ctx))
