# Umzug der Kaffeekasse aus core nach coffee (ADR-0001): State-only-Anlage
# auf den unveränderten Tabellen core_coffeeentry, core_coffeefund,
# core_coffeeparticipant und core_coffeecashmovement.

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("core", "0087_remove_signal_messenger"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="CoffeeEntry",
                    fields=[
                        (
                            "id",
                            models.BigAutoField(
                                auto_created=True,
                                primary_key=True,
                                serialize=False,
                                verbose_name="ID",
                            ),
                        ),
                        ("amount_cents", models.IntegerField()),
                        ("reason", models.CharField(max_length=200)),
                        (
                            "kind",
                            models.CharField(
                                choices=[
                                    ("manual", "Sonstige Buchung"),
                                    ("fee", "Monatsbeitrag"),
                                    ("payment", "Einzahlung"),
                                    ("waiver", "Befreiung"),
                                ],
                                default="manual",
                                max_length=10,
                            ),
                        ),
                        (
                            "method",
                            models.CharField(
                                blank=True,
                                choices=[
                                    ("cash", "Bar in die Kasse"),
                                    ("transfer", "Überweisung"),
                                    ("paypal", "PayPal"),
                                    ("wero", "Wero"),
                                ],
                                default="",
                                max_length=10,
                            ),
                        ),
                        ("period", models.DateField(blank=True, null=True)),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        (
                            "correction_of",
                            models.ForeignKey(
                                blank=True,
                                null=True,
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="corrections",
                                to="coffee.coffeeentry",
                            ),
                        ),
                        (
                            "created_by",
                            models.ForeignKey(
                                blank=True,
                                null=True,
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="recorded_coffee_entries",
                                to=settings.AUTH_USER_MODEL,
                            ),
                        ),
                        (
                            "member",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="coffee_entries",
                                to=settings.AUTH_USER_MODEL,
                            ),
                        ),
                        (
                            "station",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="coffee_entries",
                                to="core.station",
                            ),
                        ),
                    ],
                    options={
                        "db_table": "core_coffeeentry",
                        "ordering": ["-created_at"],
                    },
                ),
                migrations.CreateModel(
                    name="CoffeeFund",
                    fields=[
                        (
                            "station",
                            models.OneToOneField(
                                on_delete=django.db.models.deletion.CASCADE,
                                primary_key=True,
                                related_name="coffee_fund",
                                serialize=False,
                                to="core.station",
                            ),
                        ),
                        (
                            "monthly_fee_cents",
                            models.PositiveIntegerField(
                                default=0,
                                help_text="0 = kein Monatsbeitrag, die Kasse führt dann nur Einzahlungen und Buchungen.",
                                verbose_name="Monatsbeitrag in Cent",
                            ),
                        ),
                        (
                            "reminder_day",
                            models.PositiveSmallIntegerField(
                                default=10,
                                help_text="Ab diesem Tag des Monats erinnert Staffeta an einen offenen Beitrag. 0 = keine Erinnerung.",
                                verbose_name="Erinnerung ab Tag",
                            ),
                        ),
                        (
                            "account_holder",
                            models.CharField(
                                blank=True,
                                default="",
                                help_text="Name für den Überweisungs-QR (GiroCode). Am besten ein eigenes Konto der Kasse.",
                                max_length=70,
                                verbose_name="Kontoinhaber für Überweisungen",
                            ),
                        ),
                        (
                            "email_reminder",
                            models.BooleanField(
                                default=False,
                                help_text="Bei offenem Beitrag an die E-Mail-Adresse im Konto – mit Überweisungs-QR (GiroCode), IBAN und Betrag.",
                                verbose_name="Monatliche Erinnerung per E-Mail",
                            ),
                        ),
                        (
                            "notify_counts",
                            models.BooleanField(
                                default=False,
                                help_text="Nach einem Kassensturz eine kurze Meldung ohne Namen an aktive Teilnehmende der Kaffeekasse senden.",
                                verbose_name="Kassensturz-Ergebnis an Teilnehmende melden",
                            ),
                        ),
                        ("updated_at", models.DateTimeField(auto_now=True)),
                        (
                            "updated_by",
                            models.ForeignKey(
                                blank=True,
                                null=True,
                                on_delete=django.db.models.deletion.SET_NULL,
                                related_name="+",
                                to=settings.AUTH_USER_MODEL,
                            ),
                        ),
                    ],
                    options={
                        "verbose_name": "Kaffeekasse",
                        "verbose_name_plural": "Kaffeekassen",
                        "db_table": "core_coffeefund",
                    },
                ),
                migrations.CreateModel(
                    name="CoffeeParticipant",
                    fields=[
                        (
                            "id",
                            models.BigAutoField(
                                auto_created=True,
                                primary_key=True,
                                serialize=False,
                                verbose_name="ID",
                            ),
                        ),
                        ("since", models.DateField(verbose_name="Beitrag ab Monat")),
                        (
                            "until",
                            models.DateField(
                                blank=True,
                                null=True,
                                verbose_name="Beitrag bis Monat",
                            ),
                        ),
                        (
                            "email_reminders",
                            models.BooleanField(
                                default=True,
                                verbose_name="Erinnerung per E-Mail",
                            ),
                        ),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        (
                            "created_by",
                            models.ForeignKey(
                                null=True,
                                on_delete=django.db.models.deletion.SET_NULL,
                                related_name="+",
                                to=settings.AUTH_USER_MODEL,
                            ),
                        ),
                        (
                            "station",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="coffee_participants",
                                to="core.station",
                            ),
                        ),
                        (
                            "user",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="coffee_participations",
                                to=settings.AUTH_USER_MODEL,
                            ),
                        ),
                    ],
                    options={
                        "db_table": "core_coffeeparticipant",
                    },
                ),
                migrations.CreateModel(
                    name="CoffeeCashMovement",
                    fields=[
                        (
                            "id",
                            models.BigAutoField(
                                auto_created=True,
                                primary_key=True,
                                serialize=False,
                                verbose_name="ID",
                            ),
                        ),
                        (
                            "pot",
                            models.CharField(
                                choices=[
                                    ("cash", "Kasse (Bargeld)"),
                                    ("bank", "Konto"),
                                ],
                                default="cash",
                                max_length=4,
                            ),
                        ),
                        (
                            "kind",
                            models.CharField(
                                choices=[
                                    ("purchase", "Einkauf"),
                                    ("deposit", "Bargeld aufs Konto eingezahlt"),
                                    ("count", "Kassensturz"),
                                    ("other", "Sonstige Ein- oder Auszahlung"),
                                ],
                                max_length=10,
                            ),
                        ),
                        ("amount_cents", models.IntegerField()),
                        ("reason", models.CharField(max_length=200)),
                        ("counted_cents", models.IntegerField(blank=True, null=True)),
                        ("expected_cents", models.IntegerField(blank=True, null=True)),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        (
                            "correction_of",
                            models.ForeignKey(
                                blank=True,
                                null=True,
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="corrections",
                                to="coffee.coffeecashmovement",
                            ),
                        ),
                        (
                            "created_by",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="recorded_coffee_movements",
                                to=settings.AUTH_USER_MODEL,
                            ),
                        ),
                        (
                            "station",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="coffee_movements",
                                to="core.station",
                            ),
                        ),
                        (
                            "witness",
                            models.ForeignKey(
                                blank=True,
                                null=True,
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="+",
                                to=settings.AUTH_USER_MODEL,
                            ),
                        ),
                    ],
                    options={
                        "db_table": "core_coffeecashmovement",
                        "ordering": ["-created_at"],
                    },
                ),
                migrations.AddIndex(
                    model_name="coffeeentry",
                    index=models.Index(
                        fields=["station", "member"],
                        name="coffee_station_member_idx",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="coffeeentry",
                    constraint=models.CheckConstraint(
                        condition=models.Q(("amount_cents", 0), _negated=True),
                        name="coffee_amount_nonzero",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="coffeeentry",
                    constraint=models.UniqueConstraint(
                        condition=models.Q(("correction_of__isnull", False)),
                        fields=("correction_of",),
                        name="unique_coffee_correction",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="coffeeentry",
                    constraint=models.UniqueConstraint(
                        condition=models.Q(
                            ("correction_of__isnull", True),
                            ("kind__in", ["fee", "waiver"]),
                        ),
                        fields=("station", "member", "kind", "period"),
                        name="unique_coffee_month_entry",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="coffeeparticipant",
                    constraint=models.UniqueConstraint(
                        fields=("station", "user"),
                        name="unique_coffee_participant",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="coffeecashmovement",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            models.Q(("amount_cents", 0), _negated=True),
                            ("kind", "count"),
                            _connector="OR",
                        ),
                        name="coffee_movement_nonzero",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="coffeecashmovement",
                    constraint=models.UniqueConstraint(
                        condition=models.Q(("correction_of__isnull", False)),
                        fields=("correction_of",),
                        name="unique_coffee_movement_correction",
                    ),
                ),
            ],
            database_operations=[],
        ),
    ]
