"""Arbeitssicherheit: Formularvorlagen, Versionen, Termine und Nachweise.

Kern des Moduls (Muster ``orga_models``): Eine Formularvorlage (``SafetyForm``)
hat unveränderliche Versionen (``SafetyFormRevision``) mit Text und Feldliste.
Ein Termin (``SafetySession``) hält eine mündliche Unterweisung fest, ein
Nachweis (``SafetyRecord``) die Bestätigung einer Person samt Abbild der
Antworten. Termin, Version und Nachweis sind append-only.

Nicht gespeichert werden Testpunkte, Verweildauer und Gründe fehlender Teilnahme.
"""
from __future__ import annotations

from datetime import date, timedelta

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy

from core.models import Station

FIELD_TYPES = ("confirm", "yes_no", "choice", "text")
MAX_FIELDS = 30
TEXT_MAX = 200
CONTENT_MAX = 20000
DUE_SOON_DAYS = 30
FREE_TEXT_HELP = gettext_lazy("Keine Gesundheits-, Patienten- oder Einsatzdaten eintragen.")


class SafetyForm(models.Model):
    """Formularvorlage (Stammdaten); der Wortlaut steht in den Versionen."""

    class Kind(models.TextChoices):
        TRAINING = "training", gettext_lazy("Unterweisung")

    class Status(models.TextChoices):
        DRAFT = "draft", gettext_lazy("Entwurf")
        ACTIVE = "active", gettext_lazy("In Kraft")
        ARCHIVED = "archived", gettext_lazy("Außer Kraft")

    station = models.ForeignKey(Station, on_delete=models.PROTECT, related_name="safety_forms")
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.TRAINING)
    title = models.CharField(max_length=120, verbose_name="Titel", help_text=FREE_TEXT_HELP)
    legal_basis = models.CharField(
        max_length=200, blank=True, default="", verbose_name="Rechtsgrundlage", help_text=FREE_TEXT_HELP
    )
    interval_months = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(60)],
        verbose_name="Wiederholung nach Monaten",
        help_text="1 bis 60 Monate; leer = einmalig",
    )
    requires_oral_part = models.BooleanField(default=False, verbose_name="Mündlicher Teil erforderlich")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="safety_forms_created")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "core_safetyform"
        ordering = ["title"]
        constraints = [
            models.UniqueConstraint(fields=["station", "title"], name="unique_safety_form_title"),
            models.CheckConstraint(
                condition=Q(interval_months__isnull=True) | Q(interval_months__gte=1, interval_months__lte=60),
                name="safety_form_interval_range",
            ),
        ]
        indexes = [models.Index(fields=["station", "kind", "status"], name="safety_form_station_idx")]

    def __str__(self) -> str:
        return self.title

    @property
    def latest_revision(self) -> SafetyFormRevision | None:
        if "revisions" in getattr(self, "_prefetched_objects_cache", {}):
            return max(self.revisions.all(), key=lambda rev: rev.version, default=None)
        return self.revisions.order_by("-version").first()


class SafetyFormRevision(models.Model):
    """Unveränderliche Version einer Formularvorlage."""

    form = models.ForeignKey(SafetyForm, on_delete=models.PROTECT, related_name="revisions")
    version = models.PositiveIntegerField()
    content = models.TextField(max_length=CONTENT_MAX, help_text=FREE_TEXT_HELP)
    fields = models.JSONField(default=list)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="safety_revisions_created")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "core_safetyformrevision"
        ordering = ["-version"]
        constraints = [models.UniqueConstraint(fields=["form", "version"], name="unique_safety_form_version")]

    def __str__(self) -> str:
        return f"{self.form.title} v{self.version}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Versionen von Formularvorlagen dürfen nicht verändert werden.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Versionen von Formularvorlagen dürfen nicht gelöscht werden.")


class SafetySession(models.Model):
    """Termin einer mündlichen Unterweisung; Bestätigung 14 Tage lang möglich."""

    CONFIRM_WINDOW_DAYS = 14

    station = models.ForeignKey(Station, on_delete=models.PROTECT, related_name="safety_sessions")
    form = models.ForeignKey(SafetyForm, on_delete=models.PROTECT, related_name="sessions")
    revision = models.ForeignKey(SafetyFormRevision, on_delete=models.PROTECT, related_name="sessions")
    held_on = models.DateField(verbose_name="Durchgeführt am")
    instructor = models.ForeignKey(User, on_delete=models.PROTECT, related_name="safety_sessions_held")
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="safety_sessions_created")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "core_safetysession"
        ordering = ["-held_on", "-pk"]
        indexes = [models.Index(fields=["station", "form", "-held_on"], name="safety_session_idx")]

    def __str__(self) -> str:
        return f"{self.form.title} am {self.held_on:%d.%m.%Y}"

    def is_open(self, today: date) -> bool:
        return self.held_on <= today <= self.held_on + timedelta(days=self.CONFIRM_WINDOW_DAYS)

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Termine dürfen nicht verändert werden.")
        if not (self.station_id == self.form.station_id and self.revision.form_id == self.form_id):
            raise ValidationError("Termin, Vorlage und Wache müssen zusammenpassen.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Termine dürfen nicht gelöscht werden.")


class SafetyRecord(models.Model):
    """Nachweis: Person, Version, Abbild der Antworten und Zeitpunkt."""

    station = models.ForeignKey(Station, on_delete=models.PROTECT, related_name="safety_records")
    form = models.ForeignKey(SafetyForm, on_delete=models.PROTECT, related_name="records")
    revision = models.ForeignKey(SafetyFormRevision, on_delete=models.PROTECT, related_name="records")
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="safety_records")
    session = models.ForeignKey(
        SafetySession, on_delete=models.PROTECT, null=True, blank=True, related_name="records"
    )
    answers = models.JSONField(default=list)
    confirmed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "core_safetyrecord"
        ordering = ["-confirmed_at", "-pk"]
        indexes = [models.Index(fields=["station", "form", "user", "-confirmed_at"], name="safety_record_lookup_idx")]
        constraints = [
            models.UniqueConstraint(
                fields=["session", "user"],
                condition=Q(session__isnull=False),
                name="unique_safety_session_user",
            )
        ]

    def __str__(self) -> str:
        return f"{self.user.username}: {self.form.title} v{self.revision.version}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Nachweise dürfen nicht verändert werden.")
        if not (self.station_id == self.form.station_id and self.revision.form_id == self.form_id):
            raise ValidationError("Nachweis, Vorlage und Wache müssen zusammenpassen.")
        if self.session_id is not None:
            session = self.session
            if not (
                session.form_id == self.form_id
                and session.revision_id == self.revision_id
                and session.station_id == self.station_id
            ):
                raise ValidationError("Nachweis und Termin müssen zusammenpassen.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Nachweise dürfen nicht gelöscht werden.")
