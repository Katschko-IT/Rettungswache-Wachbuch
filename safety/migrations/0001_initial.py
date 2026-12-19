# Umzug der Arbeitssicherheit aus core nach safety (ADR-0001): State-only-Anlage
# auf den unveränderten Tabellen core_safetyform, core_safetyformrevision,
# core_safetysession und core_safetyrecord.

import django.core.validators
import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("core", "0084_wiki_nach_eigener_app"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="SafetyForm",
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
                            "kind",
                            models.CharField(
                                choices=[("training", "Unterweisung")],
                                default="training",
                                max_length=20,
                            ),
                        ),
                        (
                            "title",
                            models.CharField(
                                help_text="Keine Gesundheits-, Patienten- oder Einsatzdaten eintragen.",
                                max_length=120,
                                verbose_name="Titel",
                            ),
                        ),
                        (
                            "legal_basis",
                            models.CharField(
                                blank=True,
                                default="",
                                help_text="Keine Gesundheits-, Patienten- oder Einsatzdaten eintragen.",
                                max_length=200,
                                verbose_name="Rechtsgrundlage",
                            ),
                        ),
                        (
                            "interval_months",
                            models.PositiveSmallIntegerField(
                                blank=True,
                                help_text="1 bis 60 Monate; leer = einmalig",
                                null=True,
                                validators=[
                                    django.core.validators.MinValueValidator(1),
                                    django.core.validators.MaxValueValidator(60),
                                ],
                                verbose_name="Wiederholung nach Monaten",
                            ),
                        ),
                        (
                            "requires_oral_part",
                            models.BooleanField(
                                default=False,
                                verbose_name="Mündlicher Teil erforderlich",
                            ),
                        ),
                        (
                            "status",
                            models.CharField(
                                choices=[
                                    ("draft", "Entwurf"),
                                    ("active", "In Kraft"),
                                    ("archived", "Außer Kraft"),
                                ],
                                default="draft",
                                max_length=20,
                            ),
                        ),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        (
                            "created_by",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="safety_forms_created",
                                to=settings.AUTH_USER_MODEL,
                            ),
                        ),
                        (
                            "station",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="safety_forms",
                                to="core.station",
                            ),
                        ),
                    ],
                    options={
                        "db_table": "core_safetyform",
                        "ordering": ["title"],
                    },
                ),
                migrations.CreateModel(
                    name="SafetyFormRevision",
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
                        ("version", models.PositiveIntegerField()),
                        (
                            "content",
                            models.TextField(
                                help_text="Keine Gesundheits-, Patienten- oder Einsatzdaten eintragen.",
                                max_length=20000,
                            ),
                        ),
                        ("fields", models.JSONField(default=list)),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        (
                            "created_by",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="safety_revisions_created",
                                to=settings.AUTH_USER_MODEL,
                            ),
                        ),
                        (
                            "form",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="revisions",
                                to="safety.safetyform",
                            ),
                        ),
                    ],
                    options={
                        "db_table": "core_safetyformrevision",
                        "ordering": ["-version"],
                    },
                ),
                migrations.CreateModel(
                    name="SafetySession",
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
                        ("held_on", models.DateField(verbose_name="Durchgeführt am")),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        (
                            "created_by",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="safety_sessions_created",
                                to=settings.AUTH_USER_MODEL,
                            ),
                        ),
                        (
                            "form",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="sessions",
                                to="safety.safetyform",
                            ),
                        ),
                        (
                            "instructor",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="safety_sessions_held",
                                to=settings.AUTH_USER_MODEL,
                            ),
                        ),
                        (
                            "revision",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="sessions",
                                to="safety.safetyformrevision",
                            ),
                        ),
                        (
                            "station",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="safety_sessions",
                                to="core.station",
                            ),
                        ),
                    ],
                    options={
                        "db_table": "core_safetysession",
                        "ordering": ["-held_on", "-pk"],
                    },
                ),
                migrations.CreateModel(
                    name="SafetyRecord",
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
                        ("answers", models.JSONField(default=list)),
                        (
                            "confirmed_at",
                            models.DateTimeField(default=django.utils.timezone.now),
                        ),
                        (
                            "form",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="records",
                                to="safety.safetyform",
                            ),
                        ),
                        (
                            "revision",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="records",
                                to="safety.safetyformrevision",
                            ),
                        ),
                        (
                            "station",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="safety_records",
                                to="core.station",
                            ),
                        ),
                        (
                            "user",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="safety_records",
                                to=settings.AUTH_USER_MODEL,
                            ),
                        ),
                        (
                            "session",
                            models.ForeignKey(
                                blank=True,
                                null=True,
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="records",
                                to="safety.safetysession",
                            ),
                        ),
                    ],
                    options={
                        "db_table": "core_safetyrecord",
                        "ordering": ["-confirmed_at", "-pk"],
                    },
                ),
                migrations.AddIndex(
                    model_name="safetyform",
                    index=models.Index(
                        fields=["station", "kind", "status"],
                        name="safety_form_station_idx",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="safetyform",
                    constraint=models.UniqueConstraint(
                        fields=("station", "title"),
                        name="unique_safety_form_title",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="safetyform",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            ("interval_months__isnull", True),
                            models.Q(
                                ("interval_months__gte", 1),
                                ("interval_months__lte", 60),
                            ),
                            _connector="OR",
                        ),
                        name="safety_form_interval_range",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="safetyformrevision",
                    constraint=models.UniqueConstraint(
                        fields=("form", "version"),
                        name="unique_safety_form_version",
                    ),
                ),
                migrations.AddIndex(
                    model_name="safetysession",
                    index=models.Index(
                        fields=["station", "form", "-held_on"],
                        name="safety_session_idx",
                    ),
                ),
                migrations.AddIndex(
                    model_name="safetyrecord",
                    index=models.Index(
                        fields=["station", "form", "user", "-confirmed_at"],
                        name="safety_record_lookup_idx",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="safetyrecord",
                    constraint=models.UniqueConstraint(
                        condition=models.Q(("session__isnull", False)),
                        fields=("session", "user"),
                        name="unique_safety_session_user",
                    ),
                ),
            ],
            database_operations=[],
        ),
    ]
