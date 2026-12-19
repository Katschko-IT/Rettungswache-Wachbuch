"""Persistente Wachalltag-Modelle für die Mobile-/Web-API.

Die Modelle halten die Produktgrenze bewusst ein: keine Patienten-, Einsatz-,
Alarmierungs- oder Vorgangsdaten. Statusänderungen und Bewegungen werden in
append-only Ereignistabellen nachvollziehbar gemacht.
"""

from __future__ import annotations

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.db.models.expressions import Combinable
from django.utils.translation import gettext_lazy

from .models import Checklist, HandoverEntry, Station


def _require_same_station(parent, station_id, label):
    if parent is not None and station_id and parent.station_id != station_id:
        raise ValidationError(f"{label} und Wache müssen übereinstimmen.")


# Fachliche Rangfolge statt alphabetischer Sortierung der Schlüssel:
# offen → in Bearbeitung → wartend → erledigt, darin dringend → wichtig → normal.
# Abfragen mit GROUP BY (z. B. Anhangszählung) ignorieren Meta.ordering und
# müssen ``order_by(*DEFECT_WORKFLOW_ORDERING)`` selbst setzen.
DEFECT_WORKFLOW_ORDERING: list[str | Combinable] = [
    models.Case(
        models.When(status="open", then=0),
        models.When(status="in_progress", then=1),
        models.When(status="waiting", then=2),
        default=3,
        output_field=models.IntegerField(),
    ).asc(),
    models.Case(
        models.When(priority="urgent", then=0),
        models.When(priority="important", then=1),
        default=2,
        output_field=models.IntegerField(),
    ).asc(),
    models.F("due_at").asc(nulls_last=True),
    "-updated_at",
    "-id",
]


class Defect(models.Model):
    class Priority(models.TextChoices):
        NORMAL = "normal", gettext_lazy("Normal")
        IMPORTANT = "important", gettext_lazy("Wichtig")
        URGENT = "urgent", gettext_lazy("Dringend")

    class Status(models.TextChoices):
        OPEN = "open", gettext_lazy("Offen")
        IN_PROGRESS = "in_progress", gettext_lazy("In Bearbeitung")
        WAITING = "waiting", gettext_lazy("Wartend")
        DONE = "done", gettext_lazy("Erledigt")

    class Category(models.TextChoices):
        VEHICLE = "vehicle", gettext_lazy("Fahrzeug")
        MATERIAL = "material", gettext_lazy("Material")
        SAFETY = "safety", gettext_lazy("Sicherheit")
        FACILITY = "facility", gettext_lazy("Gebäude")
        KEY = "key", gettext_lazy("Schlüssel")
        DEVICE = "device", gettext_lazy("Gerät")
        TASK = "task", gettext_lazy("Aufgabe")

    station = models.ForeignKey(Station, on_delete=models.PROTECT, related_name="defects")
    title = models.CharField(max_length=160)
    description = models.TextField(max_length=3000, blank=True, default="")
    asset_ref = models.CharField(max_length=160, blank=True, default="")
    priority = models.CharField(max_length=20, choices=Priority.choices, default=Priority.NORMAL)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    owner = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="owned_station_defects",
        null=True,
        blank=True,
    )
    due_at = models.DateTimeField(null=True, blank=True)
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.TASK)
    created_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="created_station_defects",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    # Fahrzeug aus dem Fuhrpark, wenn der Bezug in der Auswahl gewählt wurde
    # (0.28). Der Text in asset_ref bleibt die lesbare Form. PROTECT wie bei
    # medical_device: Fahrzeuge werden außer Betrieb genommen, nicht gelöscht.
    vehicle = models.ForeignKey(
        "core.Vehicle",
        on_delete=models.PROTECT,
        related_name="defects",
        null=True,
        blank=True,
    )
    # Gesperrtes Medizinprodukt: Solange der Mangel offen ist, bleibt das Gerät
    # gesperrt (siehe core/device_status.py). PROTECT: Ein gerätebezogener Mangel
    # ist eine Funktionsstörung im Medizinproduktebuch und bleibt mit dem Gerät
    # verbunden (core/evidence.py).
    medical_device = models.ForeignKey(
        "core.MedicalDevice",
        on_delete=models.PROTECT,
        related_name="defects",
        null=True,
        blank=True,
    )
    # Rückverweis auf den Checklisten-Lauf, der den Mangel angelegt hat (0.28).
    # Kennung und Text des Prüfpunkts sind eine Kopie zum Zeitpunkt des Laufs:
    # Prüfpunkte bleiben im Django-Admin bearbeitbar.
    source_checklist_run = models.ForeignKey(
        "core.ChecklistCompletion",
        on_delete=models.PROTECT,
        related_name="source_defects",
        null=True,
        blank=True,
        verbose_name="Aus Checklisten-Lauf",
    )
    source_item_id = models.PositiveIntegerField("Prüfpunkt (Kennung)", null=True, blank=True)
    source_item_text = models.CharField("Prüfpunkt (Text zum Zeitpunkt des Laufs)", max_length=200, blank=True, default="")

    class Meta:
        ordering = DEFECT_WORKFLOW_ORDERING
        indexes = [
            models.Index(fields=["station", "status", "due_at"], name="defect_station_status_idx"),
            models.Index(fields=["station", "priority"], name="defect_station_prio_idx"),
            models.Index(fields=["station", "source_item_id"], name="defect_station_source_idx"),
        ]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        if self.source_checklist_run_id:
            _require_same_station(self.source_checklist_run, self.station_id, "Checklisten-Lauf")
        super().save(*args, **kwargs)

    @property
    def due_date(self):
        from django.utils import timezone

        if self.due_at:
            return timezone.localtime(self.due_at).date()
        return None


class DefectEvent(models.Model):
    class Kind(models.TextChoices):
        CREATED = "created", "Angelegt"
        UPDATED = "updated", "Bearbeitet"
        STATUS = "status", "Status"
        ATTACHMENT = "attachment", "Anhang"

    defect = models.ForeignKey(Defect, on_delete=models.PROTECT, related_name="events")
    station = models.ForeignKey(Station, on_delete=models.PROTECT, related_name="defect_events")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    from_status = models.CharField(max_length=20, blank=True, default="")
    to_status = models.CharField(max_length=20, blank=True, default="")
    actor = models.ForeignKey(User, on_delete=models.PROTECT, related_name="defect_events")
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["station", "-created_at"], name="defect_event_station_idx")]

    def __init__(self, *args, note: str | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        if note is not None:
            self.metadata.setdefault("note", note)

    @property
    def note(self) -> str:
        return self.metadata.get("note", "")

    @note.setter
    def note(self, value: str):
        self.metadata["note"] = value

    @staticmethod
    def _status_label(value):
        return Defect.Status(value).label if value in Defect.Status.values else value

    @property
    def from_status_label(self):
        return self._status_label(self.from_status)

    @property
    def to_status_label(self):
        return self._status_label(self.to_status)

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Mangel-Ereignisse dürfen nicht verändert werden.")
        if not self.station_id and self.defect_id:
            self.station = self.defect.station
        _require_same_station(self.defect if self.defect_id else None, self.station_id, "Mangel-Ereignis")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Mangel-Ereignisse dürfen nicht gelöscht werden.")


class StationAsset(models.Model):
    class Kind(models.TextChoices):
        VEHICLE = "vehicle", "Fahrzeug"
        DEVICE = "device", "Gerät"
        KEY = "key", "Schlüssel"

    class Status(models.TextChoices):
        READY = "ready", "Einsatzklar"
        LIMITED = "limited", "Eingeschränkt"
        OOB = "oob", "Außer Betrieb"
        WORKSHOP = "workshop", "Werkstatt"

    station = models.ForeignKey(Station, on_delete=models.PROTECT, related_name="station_assets")
    asset_id = models.SlugField(max_length=64)
    label = models.CharField(max_length=160)
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.DEVICE)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.READY)
    note = models.CharField(max_length=300, blank=True, default="")
    updated_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="updated_station_assets",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["kind", "label"]
        constraints = [
            models.UniqueConstraint(fields=["station", "asset_id"], name="unique_station_asset_id"),
        ]
        indexes = [models.Index(fields=["station", "status"], name="asset_station_status_idx")]

    def __str__(self):
        return self.label

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        update_fields = kwargs.get("update_fields")
        if update_fields is None or "status" in update_fields:
            from .device_status import mirror_to_device

            mirror_to_device(self)


class AssetEvent(models.Model):
    asset = models.ForeignKey(StationAsset, on_delete=models.PROTECT, related_name="events")
    station = models.ForeignKey(Station, on_delete=models.PROTECT, related_name="asset_events")
    from_status = models.CharField(max_length=20, blank=True, default="")
    to_status = models.CharField(max_length=20)
    note = models.CharField(max_length=300, blank=True, default="")
    actor = models.ForeignKey(User, on_delete=models.PROTECT, related_name="asset_events")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Asset-Ereignisse dürfen nicht verändert werden.")
        _require_same_station(self.asset if self.asset_id else None, self.station_id, "Asset-Ereignis")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Asset-Ereignisse dürfen nicht gelöscht werden.")


class HandoverAck(models.Model):
    station = models.ForeignKey(Station, on_delete=models.PROTECT, related_name="handover_acks")
    handover = models.ForeignKey(HandoverEntry, on_delete=models.PROTECT, related_name="acknowledgements")
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="handover_acknowledgements")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(fields=["handover", "user"], name="unique_handover_user_ack"),
        ]
        indexes = [models.Index(fields=["station", "handover"], name="ack_station_handover_idx")]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Quittierungen dürfen nicht verändert werden.")
        _require_same_station(self.handover if self.handover_id else None, self.station_id, "Quittierung")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Quittierungen dürfen nicht gelöscht werden.")


class HandoverResponse(models.Model):
    """Rückbestätigung einer Übergabe durch die Folgeschicht (append-only)."""

    class Kind(models.TextChoices):
        UNDERSTOOD = "understood", gettext_lazy("Verstanden")
        QUESTION = "question", gettext_lazy("Rückfrage")

    station = models.ForeignKey(Station, on_delete=models.PROTECT, related_name="handover_responses")
    handover = models.ForeignKey(HandoverEntry, on_delete=models.PROTECT, related_name="responses")
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="handover_responses")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    note = models.CharField(max_length=500, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [
            models.Index(fields=["station", "handover"], name="resp_station_handover_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=(
                    (Q(kind="understood") & Q(note=""))
                    | (Q(kind="question") & ~Q(note=""))
                ),
                name="handover_response_note_matches_kind",
            ),
        ]

    def __str__(self):
        return f"{self.handover_id} – {self.get_kind_display()}"

    def clean(self):
        super().clean()
        self.note = (self.note or "").strip()
        if self.kind == self.Kind.QUESTION and not self.note:
            raise ValidationError({"note": gettext_lazy("Bitte die Rückfrage kurz formulieren.")})
        if self.kind == self.Kind.UNDERSTOOD and self.note:
            raise ValidationError({"note": gettext_lazy("Bei „Verstanden“ wird kein Text gespeichert.")})
        _require_same_station(self.handover if self.handover_id else None, self.station_id, "Rückbestätigung")

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Rückbestätigungen dürfen nicht verändert werden.")
        self.note = (self.note or "").strip()
        if self.kind not in self.Kind.values:
            raise ValidationError("Art der Rückbestätigung ist ungültig.")
        if self.kind == self.Kind.QUESTION and not self.note:
            raise ValidationError("Bitte die Rückfrage kurz formulieren.")
        if self.kind == self.Kind.UNDERSTOOD and self.note:
            raise ValidationError("Bei „Verstanden“ wird kein Text gespeichert.")
        _require_same_station(self.handover if self.handover_id else None, self.station_id, "Rückbestätigung")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Rückbestätigungen dürfen nicht gelöscht werden.")


class InventoryItem(models.Model):
    class Kind(models.TextChoices):
        KEY = "key", "Schlüssel"
        DEVICE = "device", "Gerät"
        VEHICLE = "vehicle", "Fahrzeug"

    station = models.ForeignKey(Station, on_delete=models.PROTECT, related_name="inventory_items")
    item_id = models.SlugField(max_length=64)
    label = models.CharField(max_length=160)
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.DEVICE)
    holder = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="checked_out_station_items",
        null=True,
        blank=True,
    )
    checked_out_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(max_length=300, blank=True, default="")
    updated_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="updated_inventory_items",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["kind", "label"]
        constraints = [
            models.UniqueConstraint(fields=["station", "item_id"], name="unique_station_inventory_id"),
            models.CheckConstraint(
                condition=(
                    (Q(holder__isnull=True) & Q(checked_out_at__isnull=True))
                    | (Q(holder__isnull=False) & Q(checked_out_at__isnull=False))
                ),
                name="inventory_holder_time_match",
            ),
        ]

    def __str__(self):
        return self.label


class InventoryEvent(models.Model):
    class Action(models.TextChoices):
        CHECKOUT = "checkout", "Ausgabe"
        CHECKIN = "checkin", "Rückgabe"

    item = models.ForeignKey(InventoryItem, on_delete=models.PROTECT, related_name="events")
    station = models.ForeignKey(Station, on_delete=models.PROTECT, related_name="inventory_events")
    action = models.CharField(max_length=20, choices=Action.choices)
    actor = models.ForeignKey(User, on_delete=models.PROTECT, related_name="inventory_events")
    holder = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="inventory_event_holdings",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["station", "-created_at"], name="inventory_event_station_idx")]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Inventar-Ereignisse dürfen nicht verändert werden.")
        _require_same_station(self.item if self.item_id else None, self.station_id, "Inventar-Ereignis")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Inventar-Ereignisse dürfen nicht gelöscht werden.")


class ChecklistSchedule(models.Model):
    class Interval(models.TextChoices):
        DAILY = "daily", "Täglich"
        WEEKLY = "weekly", "Wöchentlich"
        MONTHLY = "monthly", "Monatlich"

    checklist = models.OneToOneField(Checklist, on_delete=models.PROTECT, related_name="schedule")
    station = models.ForeignKey(Station, on_delete=models.PROTECT, related_name="checklist_schedules")
    interval = models.CharField(max_length=20, choices=Interval.choices)
    due_next = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["due_next", "checklist_id"]

    def clean(self):
        super().clean()
        _require_same_station(self.checklist if self.checklist_id else None, self.station_id, "Checklistenplan")

    def save(self, *args, **kwargs):
        _require_same_station(self.checklist if self.checklist_id else None, self.station_id, "Checklistenplan")
        super().save(*args, **kwargs)


class DefectAttachment(models.Model):
    """Kleiner Bildanhang im DB-Backend; bewusst kein allgemeines Dateiarchiv."""

    defect = models.ForeignKey(Defect, on_delete=models.PROTECT, related_name="attachments")
    station = models.ForeignKey(Station, on_delete=models.PROTECT, related_name="defect_attachments")
    filename = models.CharField(max_length=180)
    content_type = models.CharField(max_length=40)
    data = models.BinaryField(editable=False)
    size = models.PositiveIntegerField()
    uploaded_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="defect_attachments")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        indexes = [models.Index(fields=["station", "defect"], name="attachment_station_def_idx")]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Mangel-Anhänge dürfen nicht verändert werden.")
        _require_same_station(self.defect if self.defect_id else None, self.station_id, "Anhang")
        # Endung folgt dem Inhaltstyp: Bilder als JPEG, PDFs als PDF.
        stem = (self.filename or "anhang").rsplit(".", 1)[0].strip(" .") or "anhang"
        # Bilder werden beim Speichern immer zu JPEG normalisiert; ohne diese
        # Regel bliebe eine irreführende Endung wie .png stehen.
        suffix = ".pdf" if self.content_type == "application/pdf" else ".jpg"
        self.filename = f"{stem[:170]}{suffix}"
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Mangel-Anhänge dürfen nicht gelöscht werden.")
