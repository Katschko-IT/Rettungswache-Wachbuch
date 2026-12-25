"""Lesestände beginnen mit dem Update: Bisherige Nachrichten zählen nicht als ungelesen.

Sonst stünde nach dem Update an jeder alten Unterhaltung „99“. In Abschnitten
und ohne gemeinsame Transaktion; ein zweiter Lauf überspringt Vorhandenes.
"""

from django.db import migrations
from django.db.models import OuterRef, Subquery

CONTENT_ROLES = ("member", "shift_lead", "cashier", "admin")
BATCH = 500


def _newest(model, field, value):
    rows = model.objects.filter(**{field: OuterRef(value)}).order_by("-created_at", "-pk")
    return Subquery(rows.values("created_at")[:1])


def mark_existing_messages_read(apps, schema_editor):
    def model(name):
        return apps.get_model("core", name)

    db, state = schema_editor.connection.alias, model("ChatReadState")
    pending = []

    def flush():
        state.objects.using(db).bulk_create(pending, ignore_conflicts=True)
        pending.clear()

    def add(newest, **fields):
        if newest is not None:
            pending.append(state(read_until=newest, **fields))
        if len(pending) >= BATCH:
            flush()

    members = model("Membership").objects.using(db).filter(is_active=True, role__in=CONTENT_ROLES)
    for user, station, newest in list(
        members.annotate(newest=_newest(model("ChatMessage"), "station", "station")).values_list(
            "user_id", "station_id", "newest"
        )
    ):
        add(newest, user_id=user, station_id=station)
    conversations = model("PrivateConversation").objects.using(db)
    for pk, station, low, high, newest in list(
        conversations.annotate(newest=_newest(model("PrivateMessage"), "conversation", "pk")).values_list(
            "pk", "station_id", "user_low_id", "user_high_id", "newest"
        )
    ):
        for user in (low, high):
            add(newest, user_id=user, station_id=station, conversation_id=pk)
    joined = model("ChatGroupMember").objects.using(db)
    for user, station, group, newest in list(
        joined.annotate(newest=_newest(model("GroupMessage"), "group", "group")).values_list(
            "user_id", "group__station_id", "group_id", "newest"
        )
    ):
        add(newest, user_id=user, station_id=station, group_id=group)
    flush()


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ("core", "0092_chat_schneller_und_bequemer"),
    ]

    operations = [
        migrations.RunPython(mark_existing_messages_read, migrations.RunPython.noop),
    ]
