"""ADR-0001 – Kaffeekassen-Daten und Berechtigungen bleiben beim App-Wechsel erhalten."""

from datetime import date

from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.auth.models import Group, Permission, User
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class CoffeeMigrationTests(TransactionTestCase):
    before = [("core", "0087_remove_signal_messenger"), ("coffee", None)]
    after = [("core", "0088_coffee_nach_eigener_app")]

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_round_trip_keeps_tables_rows_and_permission_ids(self):
        names = ("coffeeentry", "coffeefund", "coffeeparticipant", "coffeecashmovement")
        types = ContentType.objects.filter(model__in=names)
        original = dict(types.values_list("model", "pk"))
        self.assertEqual(set(original), set(names))
        group = Group.objects.create(name="Coffee-Test")
        perm_user = User.objects.create(username="coffee-perm-user")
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
        station = old.get_model("core", "Station").objects.create(name="Wache", slug="coffee-test")
        user = old.get_model("auth", "User").objects.create(username="coffee-mig-user")
        fund = old.get_model("core", "CoffeeFund").objects.create(station=station, monthly_fee_cents=500)
        participant = old.get_model("core", "CoffeeParticipant").objects.create(
            station=station, user=user, since=date(2026, 6, 1), created_by=user
        )
        entry = old.get_model("core", "CoffeeEntry").objects.create(
            station=station,
            member=user,
            amount_cents=500,
            reason="Einzahlung",
            kind="payment",
            method="cash",
            created_by=user,
        )
        movement = old.get_model("core", "CoffeeCashMovement").objects.create(
            station=station,
            pot="cash",
            kind="count",
            amount_cents=0,
            counted_cents=500,
            expected_cents=500,
            reason="Kassensturz",
            created_by=user,
        )

        new = MigrationExecutor(connection).migrate(self.after).apps
        for name in names:
            with self.subTest(model=name):
                self.assertEqual(new.get_model("coffee", name)._meta.db_table, f"core_{name}")
                with self.assertRaises(LookupError):
                    new.get_model("core", name)
        self.assertEqual(new.get_model("coffee", "CoffeeFund").objects.get(pk=fund.pk).monthly_fee_cents, 500)
        self.assertEqual(
            new.get_model("coffee", "CoffeeParticipant").objects.get(pk=participant.pk).since, date(2026, 6, 1)
        )
        self.assertEqual(new.get_model("coffee", "CoffeeEntry").objects.get(pk=entry.pk).amount_cents, 500)
        self.assertEqual(new.get_model("coffee", "CoffeeCashMovement").objects.get(pk=movement.pk).counted_cents, 500)
        self.assertFalse(types.filter(app_label="core").exists())
        self.assertEqual(dict(types.filter(app_label="coffee").values_list("model", "pk")), original)
        self.assertEqual(set(group.permissions.values_list("pk", flat=True)), ids)
        self.assertEqual(set(perm_user.user_permissions.values_list("pk", flat=True)), ids)
        self.assertEqual(
            dict(LogEntry.objects.filter(pk__in=log_ids).values_list("pk", "content_type_id")),
            log_ids,
        )

        back = MigrationExecutor(connection).migrate(self.before).apps
        self.assertFalse(types.filter(app_label="coffee").exists())
        self.assertEqual(dict(types.filter(app_label="core").values_list("model", "pk")), original)
        self.assertEqual(set(group.permissions.values_list("pk", flat=True)), ids)
        self.assertEqual(set(perm_user.user_permissions.values_list("pk", flat=True)), ids)
        self.assertEqual(
            dict(LogEntry.objects.filter(pk__in=log_ids).values_list("pk", "content_type_id")),
            log_ids,
        )
        self.assertEqual(back.get_model("core", "CoffeeEntry").objects.get(pk=entry.pk).amount_cents, 500)
        self.assertEqual(back.get_model("core", "CoffeeCashMovement").objects.get(pk=movement.pk).counted_cents, 500)

    def test_intermediate_content_type_must_be_unused(self):
        old = ContentType.objects.get(app_label="coffee", model="coffeeentry")
        MigrationExecutor(connection).migrate([self.before[0]])
        duplicate = ContentType.objects.create(app_label="coffee", model="coffeeentry")
        right = Permission.objects.create(content_type=duplicate, codename="view_coffeeentry", name="Lesen")
        group = Group.objects.create(name="Coffee-Test")
        group.permissions.add(right)
        try:
            with self.assertRaisesMessage(RuntimeError, "Konflikt der Content-Types"):
                MigrationExecutor(connection).migrate(self.after)
            self.assertTrue(group.permissions.filter(pk=right.pk).exists())
        finally:
            group.permissions.remove(right)
        MigrationExecutor(connection).migrate(self.after)
        self.assertEqual(ContentType.objects.get(model="coffeeentry").pk, old.pk)

    def test_intermediate_content_type_rejects_custom_codename(self):
        old = ContentType.objects.get(app_label="coffee", model="coffeeentry")
        MigrationExecutor(connection).migrate([self.before[0]])
        duplicate = ContentType.objects.create(app_label="coffee", model="coffeeentry")
        custom_right = Permission.objects.create(
            content_type=duplicate, codename="custom_coffeeentry", name="Sonderrecht"
        )
        try:
            with self.assertRaisesMessage(RuntimeError, "Konflikt der Content-Types"):
                MigrationExecutor(connection).migrate(self.after)
            self.assertTrue(Permission.objects.filter(pk=custom_right.pk).exists())
            self.assertEqual(ContentType.objects.get(pk=old.pk).app_label, "core")
        finally:
            duplicate.delete()
        MigrationExecutor(connection).migrate(self.after)
        self.assertEqual(ContentType.objects.get(model="coffeeentry").pk, old.pk)

    def test_intermediate_content_type_rejects_lower_target_pk(self):
        MigrationExecutor(connection).migrate([self.before[0]])
        old = ContentType.objects.get(app_label="core", model="coffeeentry")
        Permission.objects.filter(content_type=old).delete()
        old.delete()
        target = ContentType.objects.create(app_label="coffee", model="coffeeentry")
        new_old = ContentType.objects.create(app_label="core", model="coffeeentry")
        self.assertLess(target.pk, new_old.pk)
        try:
            with self.assertRaisesMessage(RuntimeError, "Konflikt der Content-Types"):
                MigrationExecutor(connection).migrate(self.after)
            self.assertTrue(ContentType.objects.filter(pk=target.pk).exists())
            self.assertEqual(ContentType.objects.get(pk=new_old.pk).app_label, "core")
        finally:
            target.delete()
        MigrationExecutor(connection).migrate(self.after)
        self.assertEqual(ContentType.objects.get(model="coffeeentry").pk, new_old.pk)

    def test_conflict_on_second_model_rolls_back_first_model(self):
        first_old = ContentType.objects.get(app_label="coffee", model="coffeeentry")
        second_old = ContentType.objects.get(app_label="coffee", model="coffeefund")
        MigrationExecutor(connection).migrate([self.before[0]])
        first_dup = ContentType.objects.create(app_label="coffee", model="coffeeentry")
        first_right = Permission.objects.create(content_type=first_dup, codename="view_coffeeentry", name="Lesen")
        second_dup = ContentType.objects.create(app_label="coffee", model="coffeefund")
        log_user = User.objects.create(username="coffee-log-user")
        log_entry = LogEntry.objects.create(
            user=log_user,
            content_type=second_dup,
            object_id="1",
            object_repr="coffeefund",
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
            self.assertTrue(LogEntry.objects.filter(pk=log_entry.pk, content_type=second_dup).exists())
        finally:
            log_entry.delete()
            first_dup.delete()
            second_dup.delete()
        MigrationExecutor(connection).migrate(self.after)
        self.assertEqual(ContentType.objects.get(model="coffeeentry").pk, first_old.pk)
        self.assertEqual(ContentType.objects.get(model="coffeefund").pk, second_old.pk)

    def test_reverse_conflict_keeps_content_type_on_new_app(self):
        old = ContentType.objects.get(app_label="coffee", model="coffeeentry")
        duplicate = ContentType.objects.create(app_label="core", model="coffeeentry")
        right = Permission.objects.create(content_type=duplicate, codename="view_coffeeentry", name="Lesen")
        perm_user = User.objects.create(username="coffee-reverse-user")
        perm_user.user_permissions.add(right)
        try:
            with self.assertRaisesMessage(RuntimeError, "Konflikt der Content-Types"):
                MigrationExecutor(connection).migrate(self.before)
            self.assertEqual(ContentType.objects.get(pk=old.pk).app_label, "coffee")
            self.assertTrue(ContentType.objects.filter(pk=duplicate.pk).exists())
            self.assertTrue(perm_user.user_permissions.filter(pk=right.pk).exists())
        finally:
            perm_user.user_permissions.remove(right)
            duplicate.delete()
        MigrationExecutor(connection).migrate(self.before)
        self.assertEqual(ContentType.objects.get(model="coffeeentry").pk, old.pk)
