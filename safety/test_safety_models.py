"""Arbeitssicherheit: Datenmodell und Regeln (Vorlagen, Termine, Nachweise, Fristen)."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase

from core.models import Membership, Station
from core.terminal_models import StationTerminalCode
from safety.models import (
    MAX_FIELDS,
    SafetyForm,
    SafetyFormRevision,
    SafetyRecord,
    SafetySession,
)
from safety.services import (
    add_months,
    can_manage,
    confirmation_refusal,
    due_state,
    open_counts,
    open_names,
    own_open,
    publish_revision,
    record_confirmation,
    trainees,
    validate_fields,
)

BERLIN = ZoneInfo("Europe/Berlin")

FIELDS = [
    {"key": "f1", "label": "Ich habe die Unterweisung verstanden.", "type": "confirm", "options": [], "required": True},
    {"key": "f2", "label": "Fragen geklärt?", "type": "yes_no", "options": [], "required": True},
    {"key": "f3", "label": "Schutzstufe", "type": "choice", "options": ["A", "B"], "required": True},
    {"key": "f4", "label": "Anmerkung", "type": "text", "options": [], "required": False},
]
ANSWERS = {"f1": True, "f2": False, "f3": "B", "f4": "alles klar"}


class SafetyModelTests(TestCase):
    def setUp(self):
        self.station = Station.objects.create(name="RW Sicherheit", slug="rw-sicherheit", safety_enabled=True)
        self.other_station = Station.objects.create(name="RW Fremd", slug="rw-fremd")
        self.lead = self.person("leitung", Membership.Role.SHIFT_LEAD, first_name="Zora", last_name="Zahn")
        self.member = self.person("mitglied", first_name="Anna", last_name="Adler")
        self.member2 = self.person("mitglied2", first_name="Bert", last_name="Bauer")
        self.inactive = self.person("inaktiv", first_name="Ina", last_name="Inaktiv", is_active=False)
        self.auditor = self.person("auditor", Membership.Role.AUDITOR)
        self.foreign = self.person("fremd", station=self.other_station)
        self.service = User.objects.create_user(username="terminal-dienst")
        Membership.objects.create(user=self.service, station=self.station, role=Membership.Role.MEMBER)
        StationTerminalCode.objects.create(station=self.station, code_hash="x", service_user=self.service)
        self.form = SafetyForm.objects.create(
            station=self.station,
            title="Brandschutz",
            interval_months=12,
            status=SafetyForm.Status.ACTIVE,
            created_by=self.lead,
        )
        self.rev = publish_revision(self.form, content="Inhalt", fields=FIELDS, user=self.lead)

    def person(self, username, role=Membership.Role.MEMBER, station=None, is_active=True, **names):
        user = User.objects.create_user(username=username, password="pw-123456789", **names)
        Membership.objects.create(user=user, station=station or self.station, role=role, is_active=is_active)
        return user

    def membership(self, user):
        return Membership.objects.get(user=user)

    def confirm_at(self, user, when, form=None):
        return record_confirmation(form or self.form, user, ANSWERS, now=when)

    # --- Fristen ---

    def test_add_months_clamps_month_end(self):
        self.assertEqual(add_months(date(2026, 1, 31), 1), date(2026, 2, 28))
        self.assertEqual(add_months(date(2028, 2, 29), 12), date(2029, 2, 28))
        self.assertEqual(add_months(date(2026, 11, 30), 3), date(2027, 2, 28))

    def test_due_state_open_due_soon_done(self):
        self.confirm_at(self.member, datetime(2026, 1, 15, 12, 0, tzinfo=BERLIN))
        self.assertEqual(due_state(self.form, self.member, date(2026, 12, 1)).state, "done")
        self.assertEqual(due_state(self.form, self.member, date(2026, 12, 16)).state, "due_soon")
        self.assertEqual(due_state(self.form, self.member, date(2027, 1, 15)).state, "due_soon")
        self.assertEqual(due_state(self.form, self.member, date(2027, 1, 16)).state, "open")
        self.assertEqual(due_state(self.form, self.member2, date(2026, 12, 1)).state, "open")
        state = due_state(self.form, self.member, date(2026, 12, 1))
        self.assertEqual(state.due_on, date(2027, 1, 15))
        self.assertEqual(state.last_confirmed, date(2026, 1, 15))

    def test_due_state_uses_local_date_of_confirmation(self):
        # 23:30 UTC am 31.12. ist in Berlin schon der 1.1.
        self.confirm_at(self.member, datetime(2026, 12, 31, 23, 30, tzinfo=ZoneInfo("UTC")))
        self.assertEqual(due_state(self.form, self.member, date(2027, 1, 2)).last_confirmed, date(2027, 1, 1))

    def test_one_time_form_stays_done(self):
        form = SafetyForm.objects.create(
            station=self.station, title="Einmalig", status=SafetyForm.Status.ACTIVE, created_by=self.lead
        )
        publish_revision(form, content="x", fields=FIELDS, user=self.lead)
        self.assertEqual(due_state(form, self.member, date(2026, 1, 1)).state, "open")
        self.confirm_at(self.member, datetime(2020, 1, 1, 8, 0, tzinfo=BERLIN), form=form)
        state = due_state(form, self.member, date(2030, 1, 1))
        self.assertEqual((state.state, state.due_on), ("done", None))

    # --- Unveränderbarkeit ---

    def test_revision_and_record_are_append_only(self):
        record = self.confirm_at(self.member, datetime(2026, 1, 15, 12, 0, tzinfo=BERLIN))
        session = SafetySession.objects.create(
            station=self.station,
            form=self.form,
            revision=self.rev,
            held_on=date(2026, 1, 1),
            instructor=self.lead,
            created_by=self.lead,
        )
        for obj in (self.rev, record, session):
            with self.assertRaises(ValidationError):
                obj.save()
            with self.assertRaises(ValidationError):
                obj.delete()

    def test_new_revision_keeps_old_records(self):
        record = self.confirm_at(self.member, datetime(2026, 1, 15, 12, 0, tzinfo=BERLIN))
        before = list(record.answers)
        rev2 = publish_revision(self.form, content="neu", fields=FIELDS[:1], user=self.lead)
        self.assertEqual(rev2.version, 2)
        record.refresh_from_db()
        self.assertEqual(record.revision.version, 1)
        self.assertEqual(record.answers, before)
        self.assertEqual(self.form.latest_revision, rev2)

    def test_first_version_is_one(self):
        self.assertEqual(self.rev.version, 1)

    def test_publish_revision_rejects_long_content(self):
        with self.assertRaises(ValidationError):
            publish_revision(self.form, content="x" * 20001, fields=FIELDS, user=self.lead)
        self.assertEqual(SafetyFormRevision.objects.filter(form=self.form).count(), 1)

    # --- Felder ---

    def test_validate_fields_rejects(self):
        base = {"key": "a", "label": "L", "type": "text", "options": [], "required": False}
        validate_fields([base])
        validate_fields([])
        bad = {
            "too many": [{**base, "key": f"k{i}"} for i in range(MAX_FIELDS + 1)],
            "duplicate key": [base, dict(base)],
            "unknown type": [{**base, "type": "number"}],
            "one option": [{**base, "type": "choice", "options": ["x"]}],
            "eleven options": [{**base, "type": "choice", "options": [str(i) for i in range(11)]}],
            "blank option": [{**base, "type": "choice", "options": ["x", " "]}],
            "options on text": [{**base, "options": ["x", "y"]}],
            "empty label": [{**base, "label": ""}],
            "long label": [{**base, "label": "x" * 201}],
            "extra key": [{**base, "extra": 1}],
            "missing key": [{k: v for k, v in base.items() if k != "required"}],
            "not a list": {"a": 1},
        }
        for name, fields in bad.items():
            with self.subTest(name), self.assertRaises(ValidationError):
                validate_fields(fields)
        validate_fields([{**base, "key": f"k{i}"} for i in range(MAX_FIELDS)])

    # --- Ablehnungen ---

    def test_refusal_codes(self):
        today = date(2026, 3, 1)

        def code(user, form=None, **kw):
            return (confirmation_refusal(form or self.form, self.membership(user), today=today, **kw) or ("ok",))[0]

        self.assertEqual(code(self.member), "ok")
        self.assertEqual(code(self.auditor), "forbidden")
        self.assertEqual((confirmation_refusal(self.form, None, today=today) or ("ok",))[0], "forbidden")
        draft = SafetyForm.objects.create(station=self.station, title="Entwurf", created_by=self.lead)
        self.assertEqual(code(self.member, draft), "not_active")
        draft.status = SafetyForm.Status.ACTIVE
        draft.save()
        self.assertEqual(code(self.member, draft), "no_revision")
        oral = SafetyForm.objects.create(
            station=self.station,
            title="Mündlich",
            requires_oral_part=True,
            status=SafetyForm.Status.ACTIVE,
            created_by=self.lead,
        )
        oral_rev = publish_revision(oral, content="x", fields=FIELDS, user=self.lead)
        self.assertEqual(code(self.member, oral), "oral_required")
        session = SafetySession.objects.create(
            station=self.station,
            form=oral,
            revision=oral_rev,
            held_on=date(2026, 3, 1),
            instructor=self.lead,
            created_by=self.lead,
        )
        self.assertEqual(code(self.member, oral, session=session), "ok")
        self.assertEqual(
            (
                confirmation_refusal(oral, self.membership(self.member), session=session, today=date(2026, 3, 15))
                or ("ok",)
            )[0],
            "ok",
        )
        self.assertEqual(
            (
                confirmation_refusal(oral, self.membership(self.member), session=session, today=date(2026, 3, 16))
                or ("ok",)
            )[0],
            "session_closed",
        )
        self.assertEqual(
            (
                confirmation_refusal(oral, self.membership(self.member), session=session, today=date(2026, 2, 28))
                or ("ok",)
            )[0],
            "session_closed",
        )
        # Termin einer anderen Vorlage
        self.assertEqual(code(self.member, self.form, session=session), "session_closed")
        # schon bestätigt (ohne Termin: heute)
        self.confirm_at(self.member, datetime(2026, 3, 1, 9, 0, tzinfo=BERLIN))
        self.assertEqual(code(self.member), "already_confirmed")
        self.assertEqual(code(self.member2), "ok")

    def test_refusal_without_session_only_blocks_same_day(self):
        self.confirm_at(self.member, datetime(2026, 3, 1, 9, 0, tzinfo=BERLIN))
        refusal = confirmation_refusal(self.form, self.membership(self.member), today=date(2026, 3, 2))
        self.assertIsNone(refusal)

    def test_service_user_is_refused(self):
        refusal = confirmation_refusal(self.form, self.membership(self.service), today=date(2026, 3, 1))
        self.assertEqual(refusal[0], "forbidden")

    # --- Bestätigung ---

    def test_record_confirmation_stores_snapshot_in_field_order(self):
        record = record_confirmation(
            self.form, self.member, {"f4": " alles klar ", "f3": "B", "f2": False, "f1": True, "zzz": "x"}
        )
        self.assertEqual(record.revision, self.rev)
        self.assertEqual(record.station, self.station)
        self.assertEqual(
            record.answers,
            [
                {"label": "Ich habe die Unterweisung verstanden.", "type": "confirm", "value": True},
                {"label": "Fragen geklärt?", "type": "yes_no", "value": False},
                {"label": "Schutzstufe", "type": "choice", "value": "B"},
                {"label": "Anmerkung", "type": "text", "value": "alles klar"},
            ],
        )

    def test_record_confirmation_validates_answers(self):
        def attempt(**changes):
            with self.assertRaises(ValidationError):
                record_confirmation(self.form, self.member, {**ANSWERS, **changes})

        attempt(f1=False)
        attempt(f2="ja")
        attempt(f3="C")
        attempt(f4="x" * 201)
        attempt(f4=5)
        with self.assertRaises(ValidationError):
            record_confirmation(self.form, self.member, {"f2": True, "f3": "A"})  # Pflichtfeld f1 fehlt
        self.assertEqual(SafetyRecord.objects.count(), 0)
        record = record_confirmation(self.form, self.member, {"f1": True, "f2": True, "f3": "A"})
        self.assertEqual(len(record.answers), 3)  # optionales Textfeld ohne Antwort entfällt
        record_confirmation(self.form, self.member2, {**ANSWERS, "f4": "x" * 200})

    def test_session_confirmation_is_unique(self):
        session = SafetySession.objects.create(
            station=self.station,
            form=self.form,
            revision=self.rev,
            held_on=date(2026, 3, 1),
            instructor=self.lead,
            created_by=self.lead,
        )
        record_confirmation(self.form, self.member, ANSWERS, session=session)
        refusal = confirmation_refusal(self.form, self.membership(self.member), session=session, today=date(2026, 3, 2))
        self.assertEqual(refusal[0], "already_confirmed")
        with self.assertRaises(ValidationError):
            record_confirmation(self.form, self.member, ANSWERS, session=session)
        self.assertEqual(SafetyRecord.objects.count(), 1)

    def test_session_confirmation_uses_session_revision(self):
        session = SafetySession.objects.create(
            station=self.station,
            form=self.form,
            revision=self.rev,
            held_on=date(2026, 3, 1),
            instructor=self.lead,
            created_by=self.lead,
        )
        publish_revision(self.form, content="neu", fields=FIELDS[:1], user=self.lead)
        record = record_confirmation(self.form, self.member, ANSWERS, session=session)
        self.assertEqual(record.revision, self.rev)
        self.assertEqual(len(record.answers), 4)
        self.assertEqual(record.session, session)

    def test_session_is_open_window(self):
        session = SafetySession(held_on=date(2026, 3, 1))
        self.assertFalse(session.is_open(date(2026, 2, 28)))
        self.assertTrue(session.is_open(date(2026, 3, 1)))
        self.assertTrue(session.is_open(date(2026, 3, 15)))
        self.assertFalse(session.is_open(date(2026, 3, 16)))

    # --- Zielgruppe ---

    def test_trainees_and_open_counts_ignore_inactive_auditor_service(self):
        ids = set(trainees(self.station).values_list("user_id", flat=True))
        self.assertEqual(ids, {self.lead.pk, self.member.pk, self.member2.pk})
        today = date(2026, 3, 1)
        self.assertEqual(open_counts(self.station, today), {self.form.pk: (3, 3)})
        self.confirm_at(self.member, datetime(2026, 2, 1, 9, 0, tzinfo=BERLIN))
        self.assertEqual(open_counts(self.station, today), {self.form.pk: (2, 3)})
        # Entwurf und fremde Wache zählen nicht
        SafetyForm.objects.create(station=self.station, title="Entwurf", created_by=self.lead)
        self.assertEqual(set(open_counts(self.station, today)), {self.form.pk})
        self.assertEqual(open_counts(self.other_station, today), {})

    def test_deactivated_user_account_is_not_counted(self):
        User.objects.filter(pk=self.member2.pk).update(is_active=False)
        self.assertEqual(open_counts(self.station, date(2026, 3, 1)), {self.form.pk: (2, 2)})

    def test_open_names_sorted(self):
        names = open_names(self.form, date(2026, 3, 1))
        self.assertEqual(names, ["Anna Adler", "Bert Bauer", "Zora Zahn"])
        self.confirm_at(self.member, datetime(2026, 2, 1, 9, 0, tzinfo=BERLIN))
        self.assertEqual(open_names(self.form, date(2026, 3, 1)), ["Bert Bauer", "Zora Zahn"])

    def test_open_names_fall_back_to_username(self):
        user = self.person("kurz")
        self.assertIn(user.username, open_names(self.form, date(2026, 3, 1)))

    def test_own_open(self):
        today = date(2026, 3, 1)
        self.assertEqual(own_open(self.station, self.member, today), [self.form])
        self.confirm_at(self.member, datetime(2026, 2, 1, 9, 0, tzinfo=BERLIN))
        self.assertEqual(own_open(self.station, self.member, today), [])  # "done"
        self.assertEqual(own_open(self.station, self.member, date(2027, 1, 20)), [self.form])
        self.assertEqual(own_open(self.station, self.member, date(2026, 6, 1)), [])
        self.assertEqual(own_open(self.other_station, self.member, today), [])

    # --- Rechte ---

    def test_can_manage(self):
        self.assertTrue(can_manage(self.membership(self.lead)))
        self.assertFalse(can_manage(self.membership(self.member)))
        self.assertFalse(can_manage(self.membership(self.auditor)))
        self.assertFalse(can_manage(None))
        Membership.objects.filter(user=self.member).update(is_safety_lead=True)
        self.assertTrue(can_manage(self.membership(self.member)))
        admin = self.person("admin", Membership.Role.ADMIN)
        self.assertTrue(can_manage(self.membership(admin)))
        cashier = self.person("kasse", Membership.Role.CASHIER)
        self.assertFalse(can_manage(self.membership(cashier)))
        Membership.objects.filter(user=cashier).update(is_safety_lead=True)
        self.assertTrue(can_manage(self.membership(cashier)))
        Membership.objects.filter(user=self.auditor).update(is_safety_lead=True)
        self.assertFalse(can_manage(self.membership(self.auditor)))

    def test_can_manage_needs_active_membership(self):
        for role in Membership.Role.values:
            with self.subTest(role=role):
                membership = Membership(role=role, is_safety_lead=True, is_active=False)
                self.assertFalse(can_manage(membership))
        Membership.objects.filter(user=self.lead).update(is_active=False)
        self.assertFalse(can_manage(self.membership(self.lead)))
        Membership.objects.filter(user=self.member).update(is_safety_lead=True, is_active=False)
        self.assertFalse(can_manage(self.membership(self.member)))

    def test_refusal_for_membership_of_another_station(self):
        refusal = confirmation_refusal(self.form, self.membership(self.foreign), today=date(2026, 3, 1))
        self.assertEqual(refusal[0], "forbidden")

    def test_record_must_match_its_session(self):
        session = SafetySession.objects.create(
            station=self.station,
            form=self.form,
            revision=self.rev,
            held_on=date(2026, 3, 1),
            instructor=self.lead,
            created_by=self.lead,
        )
        other_form = SafetyForm.objects.create(station=self.station, title="Anderes", created_by=self.lead)
        other_rev = publish_revision(other_form, content="x", fields=[], user=self.lead)
        new_rev = publish_revision(self.form, content="neu", fields=FIELDS, user=self.lead)
        base = {
            "station": self.station,
            "form": self.form,
            "revision": self.rev,
            "user": self.member,
            "session": session,
        }
        SafetyRecord(**{**base, "user": self.member2}).save()
        bad = {
            "other form": {"form": other_form, "revision": other_rev},
            "other revision": {"revision": new_rev},
            "other station": {"station": self.other_station},
        }
        for name, change in bad.items():
            with self.subTest(name), self.assertRaises(ValidationError):
                SafetyRecord(**{**base, **change}).save()
        self.assertEqual(SafetyRecord.objects.count(), 1)


class EmptyRevisionTests(TestCase):
    def test_publish_rejects_empty_content_without_fields(self):
        station = Station.objects.create(name="RW Leer", slug="rw-leer")
        user = User.objects.create_user("leer", password="pw-123456789")
        form = SafetyForm.objects.create(station=station, title="Leer", created_by=user)
        for content in ("", "   \n"):
            with self.assertRaisesMessage(ValidationError, "Eine Version braucht Inhalt oder mindestens ein Feld."):
                publish_revision(form, content=content, fields=[], user=user)
        self.assertEqual(form.revisions.count(), 0)
        publish_revision(form, content="", fields=FIELDS[:1], user=user)
        publish_revision(form, content="Text", fields=[], user=user)
        self.assertEqual(form.revisions.count(), 2)
