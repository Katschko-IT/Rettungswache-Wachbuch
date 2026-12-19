"""ADR-0001 – Arbeitssicherheits-Daten und Berechtigungen bleiben beim App-Wechsel erhalten."""

from datetime import date

from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.auth.models import Group, Permission, User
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
        perm_user = User.objects.create(username="safety-perm-user")
        rights = Permission.objects.filter(content_type__in=types)
        group.permissions.set(rights)
        perm_user.user_permissions.set(rights)
        ids = set(rights.values_list("pk", flat=True))
        self.assertEqual(len(ids), 16)
        log_ids = {
            LogEntry.objects.create(
                user=perm_user,
                content_type_id=pk,
                object_id="1",
                object_repr=model_name,
                action_flag=CHANGE,
                change_message="Migrationstest",
            ).pk: pk
            for model_name, pk in original.items()
        }

        old = MigrationExecutor(connection).migrate(self.before).apps
        self.assertEqual(dict(types.filter(app_label="core").values_list("model", "pk")), original)
        self.assertEqual(set(group.permissions.values_list("pk", flat=True)), ids)
        self.assertEqual(set(perm_user.user_permissions.values_list("pk", flat=True)), ids)
        self.assertEqual(
            dict(LogEntry.objects.filter(pk__in=log_ids).values_list("pk", "content_type_id")),
            log_ids,
        )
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
        self.assertEqual(set(perm_user.user_permissions.values_list("pk", flat=True)), ids)
        self.assertEqual(
            dict(LogEntry.objects.filter(pk__in=log_ids).values_list("pk", "content_type_id")),
            log_ids,
        )

        back = MigrationExecutor(connection).migrate(self.before).apps
        self.assertFalse(types.filter(app_label="safety").exists())
        self.assertEqual(dict(types.filter(app_label="core").values_list("model", "pk")), original)
        self.assertEqual(set(group.permissions.values_list("pk", flat=True)), ids)
        self.assertEqual(set(perm_user.user_permissions.values_list("pk", flat=True)), ids)
        self.assertEqual(
            dict(LogEntry.objects.filter(pk__in=log_ids).values_list("pk", "content_type_id")),
            log_ids,
        )
        old_row = back.get_model("core", "SafetyRecord").objects.get(pk=record.pk)
        self.assertEqual(
            (
                old_row.form_id,
                old_row.revision_id,
                old_row.session_id,
                old_row.form.title,
                old_row.revision.content,
            ),
            (form.pk, revision.pk, session.pk, "Brandschutz", "Inhalt"),
        )
        self.assertEqual(old_row.session.held_on, date(2026, 6, 15))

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

    def test_intermediate_content_type_rejects_custom_codename(self):
        old = ContentType.objects.get(app_label="safety", model="safetyform")
        MigrationExecutor(connection).migrate([self.before[0]])
        duplicate = ContentType.objects.create(app_label="safety", model="safetyform")
        custom_right = Permission.objects.create(
            content_type=duplicate, codename="custom_safetyform", name="Sonderrecht"
        )
        try:
            with self.assertRaisesMessage(RuntimeError, "Konflikt der Content-Types"):
                MigrationExecutor(connection).migrate(self.after)
            self.assertTrue(Permission.objects.filter(pk=custom_right.pk).exists())
            self.assertEqual(ContentType.objects.get(pk=old.pk).app_label, "core")
        finally:
            duplicate.delete()
        MigrationExecutor(connection).migrate(self.after)
        self.assertEqual(ContentType.objects.get(model="safetyform").pk, old.pk)

    def test_intermediate_content_type_rejects_lower_target_pk(self):
        MigrationExecutor(connection).migrate([self.before[0]])
        old = ContentType.objects.get(app_label="core", model="safetyform")
        Permission.objects.filter(content_type=old).delete()
        old.delete()
        target = ContentType.objects.create(app_label="safety", model="safetyform")
        new_old = ContentType.objects.create(app_label="core", model="safetyform")
        self.assertLess(target.pk, new_old.pk)
        try:
            with self.assertRaisesMessage(RuntimeError, "Konflikt der Content-Types"):
                MigrationExecutor(connection).migrate(self.after)
            self.assertTrue(ContentType.objects.filter(pk=target.pk).exists())
            self.assertEqual(ContentType.objects.get(pk=new_old.pk).app_label, "core")
        finally:
            target.delete()
        MigrationExecutor(connection).migrate(self.after)
        self.assertEqual(ContentType.objects.get(model="safetyform").pk, new_old.pk)

    def test_conflict_on_second_model_rolls_back_first_model(self):
        first_old = ContentType.objects.get(app_label="safety", model="safetyform")
        second_old = ContentType.objects.get(app_label="safety", model="safetyformrevision")
        MigrationExecutor(connection).migrate([self.before[0]])
        first_dup = ContentType.objects.create(app_label="safety", model="safetyform")
        first_right = Permission.objects.create(
            content_type=first_dup, codename="view_safetyform", name="Lesen"
        )
        second_dup = ContentType.objects.create(app_label="safety", model="safetyformrevision")
        log_user = User.objects.create(username="safety-log-user")
        log_entry = LogEntry.objects.create(
            user=log_user,
            content_type=second_dup,
            object_id="1",
            object_repr="safetyformrevision",
            action_flag=CHANGE,
            change_message="Konflikt",
        )
        try:
            with self.assertRaisesMessage(RuntimeError, "Konflikt der Content-Types"):
                MigrationExecutor(connection).migrate(self.after)
            self.assertEqual(ContentType.objects.get(pk=first_old.pk).app_label, "core")
            self.assertTrue(ContentType.objects.filter(pk=first_dup.pk).exists())
            self.assertTrue(Permission.objects.filter(pk=first_right.pk).exists())
            self.assertEqual(ContentType.objects.get(pk=second_old.pk).app_label, "core")
            self.assertTrue(ContentType.objects.filter(pk=second_dup.pk).exists())
            self.assertTrue(
                LogEntry.objects.filter(pk=log_entry.pk, content_type=second_dup).exists()
            )
        finally:
            log_entry.delete()
            first_dup.delete()
            second_dup.delete()
        MigrationExecutor(connection).migrate(self.after)
        self.assertEqual(ContentType.objects.get(model="safetyform").pk, first_old.pk)
        self.assertEqual(ContentType.objects.get(model="safetyformrevision").pk, second_old.pk)

    def test_reverse_conflict_keeps_content_type_on_new_app(self):
        old = ContentType.objects.get(app_label="safety", model="safetyform")
        duplicate = ContentType.objects.create(app_label="core", model="safetyform")
        right = Permission.objects.create(
            content_type=duplicate, codename="view_safetyform", name="Lesen"
        )
        perm_user = User.objects.create(username="safety-reverse-user")
        perm_user.user_permissions.add(right)
        try:
            with self.assertRaisesMessage(RuntimeError, "Konflikt der Content-Types"):
                MigrationExecutor(connection).migrate(self.before)
            self.assertEqual(ContentType.objects.get(pk=old.pk).app_label, "safety")
            self.assertTrue(ContentType.objects.filter(pk=duplicate.pk).exists())
            self.assertTrue(perm_user.user_permissions.filter(pk=right.pk).exists())
        finally:
            perm_user.user_permissions.remove(right)
            duplicate.delete()
        MigrationExecutor(connection).migrate(self.before)
        self.assertEqual(ContentType.objects.get(model="safetyform").pk, old.pk)
