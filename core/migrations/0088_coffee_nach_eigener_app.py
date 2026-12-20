# Umzug der Kaffeekasse aus core nach coffee (ADR-0001): State-only-Entfernung
# aus core (ohne Tabellenänderung) und Umhängen der django_content_type-Einträge.

from django.contrib.contenttypes.models import ContentType as LiveContentType
from django.db import migrations
from django.db.models import Q

COFFEE_MODEL_NAMES = ("coffeeentry", "coffeefund", "coffeeparticipant", "coffeecashmovement")


def _move_content_types(apps, schema_editor, *, from_app: str, to_app: str) -> None:
    ContentType = apps.get_model("contenttypes", "ContentType")
    alias = schema_editor.connection.alias
    manager = ContentType.objects.using(alias)
    for model_name in COFFEE_MODEL_NAMES:
        old_ct = manager.filter(app_label=from_app, model=model_name).first()
        if old_ct is None:
            # Bei einer Neuinstallation legt post_migrate den Typ erst danach an.
            continue
        target = manager.filter(app_label=to_app, model=model_name).first()
        if target is not None:
            # Nach "migrate core 0087" bleibt coffee.0001 angewandt. post_migrate
            # legt dann für den Zwischenstand einen zweiten Typ samt Rechten an.
            # Nur die neuere, unbenutzte Kopie darf dem Original Platz machen.
            permissions = apps.get_model("auth", "Permission").objects.using(alias)
            logs = apps.get_model("admin", "LogEntry").objects.using(alias)
            defaults = [f"{action}_{model_name}" for action in ("add", "change", "delete", "view")]
            if (
                target.pk < old_ct.pk
                or logs.filter(content_type=target).exists()
                or permissions.filter(content_type=target)
                .filter(Q(user__isnull=False) | Q(group__isnull=False) | ~Q(codename__in=defaults))
                .exists()
            ):
                raise RuntimeError(f"Konflikt der Content-Types für {model_name}: Zuordnungen prüfen.")
            target.delete(using=alias)
        # Rechte und Admin-Protokoll verweisen weiter auf dieselbe ID.
        manager.filter(pk=old_ct.pk).update(app_label=to_app)
    LiveContentType.objects.clear_cache()


def move_coffee_content_types(apps, schema_editor) -> None:
    _move_content_types(apps, schema_editor, from_app="core", to_app="coffee")


def reverse_coffee_content_types(apps, schema_editor) -> None:
    _move_content_types(apps, schema_editor, from_app="coffee", to_app="core")


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0087_remove_signal_messenger"),
        ("coffee", "0001_initial"),
        ("contenttypes", "0002_remove_content_type_name"),
        ("auth", "0001_initial"),
        ("admin", "0001_initial"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.DeleteModel(name="CoffeeCashMovement"),
                migrations.DeleteModel(name="CoffeeParticipant"),
                migrations.DeleteModel(name="CoffeeFund"),
                migrations.DeleteModel(name="CoffeeEntry"),
            ],
            database_operations=[],
        ),
        migrations.RunPython(
            move_coffee_content_types,
            reverse_coffee_content_types,
        ),
    ]
