# Umzug des Wachen-Wikis aus core nach wiki (ADR-0001): State-only-Anlage
# auf den unveränderten Tabellen core_wikiarticle und core_wikirevision.

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("core", "0083_safety_module"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="WikiArticle",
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
                        ("slug", models.SlugField(max_length=80, verbose_name="Slug")),
                        ("title", models.CharField(max_length=160, verbose_name="Titel")),
                        ("body", models.TextField(max_length=8000, verbose_name="Text")),
                        (
                            "is_archived",
                            models.BooleanField(default=False, verbose_name="Archiviert"),
                        ),
                        (
                            "current_revision_number",
                            models.PositiveIntegerField(
                                default=1, verbose_name="Aktuelle Revisionsnummer"
                            ),
                        ),
                        (
                            "created_at",
                            models.DateTimeField(
                                auto_now_add=True, verbose_name="Erstellt am"
                            ),
                        ),
                        (
                            "updated_at",
                            models.DateTimeField(
                                auto_now=True, verbose_name="Aktualisiert am"
                            ),
                        ),
                        (
                            "created_by",
                            models.ForeignKey(
                                blank=True,
                                null=True,
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="created_wiki_articles",
                                to=settings.AUTH_USER_MODEL,
                                verbose_name="Erstellt von",
                            ),
                        ),
                        (
                            "station",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="wiki_articles",
                                to="core.station",
                                verbose_name="Wache",
                            ),
                        ),
                    ],
                    options={
                        "verbose_name": "Wiki-Artikel",
                        "verbose_name_plural": "Wiki-Artikel",
                        "db_table": "core_wikiarticle",
                        "ordering": ["title"],
                    },
                ),
                migrations.CreateModel(
                    name="WikiRevision",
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
                            "number",
                            models.PositiveIntegerField(verbose_name="Revisionsnummer"),
                        ),
                        ("title", models.CharField(max_length=160, verbose_name="Titel")),
                        ("body", models.TextField(max_length=8000, verbose_name="Text")),
                        (
                            "created_at",
                            models.DateTimeField(
                                default=django.utils.timezone.now,
                                verbose_name="Erstellt am",
                            ),
                        ),
                        (
                            "app_version",
                            models.CharField(
                                max_length=20, verbose_name="Softwareversion"
                            ),
                        ),
                        (
                            "article",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="revisions",
                                to="wiki.wikiarticle",
                                verbose_name="Artikel",
                            ),
                        ),
                        (
                            "edited_by",
                            models.ForeignKey(
                                blank=True,
                                null=True,
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="wiki_revisions",
                                to=settings.AUTH_USER_MODEL,
                                verbose_name="Bearbeitet von",
                            ),
                        ),
                    ],
                    options={
                        "verbose_name": "Wiki-Revision",
                        "verbose_name_plural": "Wiki-Revisionen",
                        "db_table": "core_wikirevision",
                        "ordering": ["-number"],
                    },
                ),
                migrations.AddIndex(
                    model_name="wikiarticle",
                    index=models.Index(
                        fields=["station", "is_archived", "title"],
                        name="wiki_article_station_idx",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="wikiarticle",
                    constraint=models.UniqueConstraint(
                        fields=("station", "slug"),
                        name="unique_wiki_slug_per_station",
                    ),
                ),
                migrations.AddIndex(
                    model_name="wikirevision",
                    index=models.Index(
                        fields=["article", "-number"],
                        name="wiki_revision_art_num_idx",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="wikirevision",
                    constraint=models.UniqueConstraint(
                        fields=("article", "number"),
                        name="unique_wiki_revision_number",
                    ),
                ),
            ],
            database_operations=[],
        ),
    ]
