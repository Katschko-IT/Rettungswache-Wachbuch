"""ADR-0001 – Arbeitssicherheits-Daten und Berechtigungen bleiben beim App-Wechsel erhalten."""

from datetime import date

from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class SafetyMigrationTests(TransactionTestCase):
    before = [("core", "0084_wiki_nach_eigener_app"), ("safety", None)]
    after = [("core", "0085_safety_nach_eigener_app")]

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_round_trip_keeps_tables_rows_and_permission_ids(self):
        names = ("safetyform", "safetyformrevision", "safetysession", "safetyrecord")
        types = ContentType.objects.filter(model__in=names)
        original = dict(types.values_list("model", "pk"))
        self.assertEqual(set(original), set(names))
        group = Group.objects.create(name="Safety-Test")
        rights = Permission.objects.filter(content_type__in=types)
        group.permissions.set(rights)
        ids = set(rights.values_list("pk", flat=True))
        self.assertEqual(len(ids), 16)

        old = MigrationExecutor(connection).migrate(self.before).apps
        self.assertEqual(dict(types.filter(app_label="core").values_list("model", "pk")), original)
        station = old.get_model("core", "Station").objects.create(name="Wache", slug="safety-test")
        user = old.get_model("auth", "User").objects.create(username="safety-mig-user")
        form = old.get_model("core", "SafetyForm").objects.create(
            station=station, title="Brandschutz", created_by=user
        )
        revision = old.get_model("core", "SafetyFormRevision").objects.create(
            form=form, version=1, content="Inhalt", fields=[], created_by=user
        )
        session = old.get_model("core", "SafetySession").objects.create(
            station=station,
            form=form,
            revision=revision,
            held_on=date(2026, 6, 15),
            instructor=user,
            created_by=user,
        )
        record = old.get_model("core", "SafetyRecord").objects.create(
            station=station,
            form=form,
            revision=revision,
            user=user,
            session=session,
            answers=[{"label": "Verstanden", "type": "confirm", "value": True}],
        )

        new = MigrationExecutor(connection).migrate(self.after).apps
        for name in names:
            with self.subTest(model=name):
                self.assertEqual(new.get_model("safety", name)._meta.db_table, f"core_{name}")
                with self.assertRaises(LookupError):
                    new.get_model("core", name)
        row = new.get_model("safety", "SafetyRecord").objects.get(pk=record.pk)
        self.assertEqual(
            (row.form_id, row.revision_id, row.session_id, row.form.title, row.revision.content),
            (form.pk, revision.pk, session.pk, "Brandschutz", "Inhalt"),
        )
        self.assertEqual(row.session.held_on, date(2026, 6, 15))
        self.assertFalse(types.filter(app_label="core").exists())
        self.assertEqual(dict(types.filter(app_label="safety").values_list("model", "pk")), original)
        self.assertEqual(set(group.permissions.values_list("pk", flat=True)), ids)

    def test_intermediate_content_type_must_be_unused(self):
        old = ContentType.objects.get(app_label="safety", model="safetyform")
        MigrationExecutor(connection).migrate([self.before[0]])
        # post_migrate erzeugt im Zwischenstand mit beiden Apps diesen zweiten Typ.
        duplicate = ContentType.objects.create(app_label="safety", model="safetyform")
        right = Permission.objects.create(content_type=duplicate, codename="view_safetyform", name="Lesen")
        group = Group.objects.create(name="Safety-Test")
        group.permissions.add(right)
        try:
            with self.assertRaisesMessage(RuntimeError, "Konflikt der Content-Types"):
                MigrationExecutor(connection).migrate(self.after)
            self.assertTrue(group.permissions.filter(pk=right.pk).exists())
        finally:
            group.permissions.remove(right)
        MigrationExecutor(connection).migrate(self.after)
        self.assertEqual(ContentType.objects.get(model="safetyform").pk, old.pk)
