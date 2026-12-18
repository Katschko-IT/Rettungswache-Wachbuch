"""ADR-0001 – Wiki-Daten und Berechtigungen bleiben beim App-Wechsel erhalten."""

from django.contrib.auth.models import Group, Permission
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
        rights = Permission.objects.filter(content_type__in=types)
        group.permissions.set(rights)
        ids = set(rights.values_list("pk", flat=True))
        self.assertEqual(len(ids), 8)

        old = MigrationExecutor(connection).migrate(self.before).apps
        self.assertEqual(dict(types.filter(app_label="core").values_list("model", "pk")), original)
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
