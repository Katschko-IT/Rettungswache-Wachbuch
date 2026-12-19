"""ADR-0001 – Wiki-Daten und Berechtigungen bleiben beim App-Wechsel erhalten."""

from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.auth.models import Group, Permission, User
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class WikiMigrationTests(TransactionTestCase):
    before = [("core", "0083_safety_module"), ("wiki", None)]
    after = [("core", "0084_wiki_nach_eigener_app")]

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_round_trip_keeps_tables_rows_and_permission_ids(self):
        names = ("wikiarticle", "wikirevision")
        types = ContentType.objects.filter(model__in=names)
        original = dict(types.values_list("model", "pk"))
        self.assertEqual(set(original), set(names))
        group = Group.objects.create(name="Wiki-Test")
        perm_user = User.objects.create(username="wiki-perm-user")
        rights = Permission.objects.filter(content_type__in=types)
        group.permissions.set(rights)
        perm_user.user_permissions.set(rights)
        ids = set(rights.values_list("pk", flat=True))
        self.assertEqual(len(ids), 8)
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
        station = old.get_model("core", "Station").objects.create(name="Wache", slug="wiki-test")
        article = old.get_model("core", "WikiArticle").objects.create(
            station=station, slug="test", title="Titel", body="Text"
        )
        revision = old.get_model("core", "WikiRevision").objects.create(
            article=article, number=1, title="Titel", body="Text", app_version="test"
        )
        new = MigrationExecutor(connection).migrate(self.after).apps
        for name in names:
            with self.subTest(model=name):
                self.assertEqual(new.get_model("wiki", name)._meta.db_table, f"core_{name}")
                with self.assertRaises(LookupError):
                    new.get_model("core", name)
        row = new.get_model("wiki", "WikiRevision").objects.get(pk=revision.pk)
        self.assertEqual((row.article_id, row.article.body, row.body), (article.pk, "Text", "Text"))
        self.assertFalse(types.filter(app_label="core").exists())
        self.assertEqual(dict(types.filter(app_label="wiki").values_list("model", "pk")), original)
        self.assertEqual(set(group.permissions.values_list("pk", flat=True)), ids)
        self.assertEqual(set(perm_user.user_permissions.values_list("pk", flat=True)), ids)
        self.assertEqual(
            dict(LogEntry.objects.filter(pk__in=log_ids).values_list("pk", "content_type_id")),
            log_ids,
        )

        back = MigrationExecutor(connection).migrate(self.before).apps
        self.assertFalse(types.filter(app_label="wiki").exists())
        self.assertEqual(dict(types.filter(app_label="core").values_list("model", "pk")), original)
        self.assertEqual(set(group.permissions.values_list("pk", flat=True)), ids)
        self.assertEqual(set(perm_user.user_permissions.values_list("pk", flat=True)), ids)
        self.assertEqual(
            dict(LogEntry.objects.filter(pk__in=log_ids).values_list("pk", "content_type_id")),
            log_ids,
        )
        old_row = back.get_model("core", "WikiRevision").objects.get(pk=revision.pk)
        self.assertEqual(
            (old_row.article_id, old_row.article.body, old_row.body),
            (article.pk, "Text", "Text"),
        )

    def test_intermediate_content_type_must_be_unused(self):
        old = ContentType.objects.get(app_label="wiki", model="wikiarticle")
        MigrationExecutor(connection).migrate([self.before[0]])
        # post_migrate erzeugt im Zwischenstand mit beiden Apps diesen zweiten Typ.
        duplicate = ContentType.objects.create(app_label="wiki", model="wikiarticle")
        right = Permission.objects.create(content_type=duplicate, codename="view_wikiarticle", name="Lesen")
        group = Group.objects.create(name="Wiki-Test")
        group.permissions.add(right)
        try:
            with self.assertRaisesMessage(RuntimeError, "Konflikt der Content-Types"):
                MigrationExecutor(connection).migrate(self.after)
            self.assertTrue(group.permissions.filter(pk=right.pk).exists())
        finally:
            group.permissions.remove(right)
        MigrationExecutor(connection).migrate(self.after)
        self.assertEqual(ContentType.objects.get(model="wikiarticle").pk, old.pk)

    def test_intermediate_content_type_rejects_custom_codename(self):
        old = ContentType.objects.get(app_label="wiki", model="wikiarticle")
        MigrationExecutor(connection).migrate([self.before[0]])
        duplicate = ContentType.objects.create(app_label="wiki", model="wikiarticle")
        custom_right = Permission.objects.create(
            content_type=duplicate, codename="custom_wikiarticle", name="Sonderrecht"
        )
        try:
            with self.assertRaisesMessage(RuntimeError, "Konflikt der Content-Types"):
                MigrationExecutor(connection).migrate(self.after)
            self.assertTrue(Permission.objects.filter(pk=custom_right.pk).exists())
            self.assertEqual(ContentType.objects.get(pk=old.pk).app_label, "core")
        finally:
            duplicate.delete()
        MigrationExecutor(connection).migrate(self.after)
        self.assertEqual(ContentType.objects.get(model="wikiarticle").pk, old.pk)

    def test_intermediate_content_type_rejects_lower_target_pk(self):
        MigrationExecutor(connection).migrate([self.before[0]])
        old = ContentType.objects.get(app_label="core", model="wikiarticle")
        Permission.objects.filter(content_type=old).delete()
        old.delete()
        target = ContentType.objects.create(app_label="wiki", model="wikiarticle")
        new_old = ContentType.objects.create(app_label="core", model="wikiarticle")
        self.assertLess(target.pk, new_old.pk)
        try:
            with self.assertRaisesMessage(RuntimeError, "Konflikt der Content-Types"):
                MigrationExecutor(connection).migrate(self.after)
            self.assertTrue(ContentType.objects.filter(pk=target.pk).exists())
            self.assertEqual(ContentType.objects.get(pk=new_old.pk).app_label, "core")
        finally:
            target.delete()
        MigrationExecutor(connection).migrate(self.after)
        self.assertEqual(ContentType.objects.get(model="wikiarticle").pk, new_old.pk)

    def test_conflict_on_second_model_rolls_back_first_model(self):
        first_old = ContentType.objects.get(app_label="wiki", model="wikiarticle")
        second_old = ContentType.objects.get(app_label="wiki", model="wikirevision")
        MigrationExecutor(connection).migrate([self.before[0]])
        first_dup = ContentType.objects.create(app_label="wiki", model="wikiarticle")
        first_right = Permission.objects.create(
            content_type=first_dup, codename="view_wikiarticle", name="Lesen"
        )
        second_dup = ContentType.objects.create(app_label="wiki", model="wikirevision")
        log_user = User.objects.create(username="wiki-log-user")
        log_entry = LogEntry.objects.create(
            user=log_user,
            content_type=second_dup,
            object_id="1",
            object_repr="wikirevision",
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
        self.assertEqual(ContentType.objects.get(model="wikiarticle").pk, first_old.pk)
        self.assertEqual(ContentType.objects.get(model="wikirevision").pk, second_old.pk)

    def test_reverse_conflict_keeps_content_type_on_new_app(self):
        old = ContentType.objects.get(app_label="wiki", model="wikiarticle")
        duplicate = ContentType.objects.create(app_label="core", model="wikiarticle")
        right = Permission.objects.create(
            content_type=duplicate, codename="view_wikiarticle", name="Lesen"
        )
        perm_user = User.objects.create(username="wiki-reverse-user")
        perm_user.user_permissions.add(right)
        try:
            with self.assertRaisesMessage(RuntimeError, "Konflikt der Content-Types"):
                MigrationExecutor(connection).migrate(self.before)
            self.assertEqual(ContentType.objects.get(pk=old.pk).app_label, "wiki")
            self.assertTrue(ContentType.objects.filter(pk=duplicate.pk).exists())
            self.assertTrue(perm_user.user_permissions.filter(pk=right.pk).exists())
        finally:
            perm_user.user_permissions.remove(right)
            duplicate.delete()
        MigrationExecutor(connection).migrate(self.before)
        self.assertEqual(ContentType.objects.get(model="wikiarticle").pk, old.pk)
