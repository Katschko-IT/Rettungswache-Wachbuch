"""Arbeitssicherheit: Formularvorlagen, Termine, Nachweise und Fristen.

Kern des Moduls (Muster ``orga_models``): Eine Formularvorlage (``SafetyForm``)
hat unveränderliche Versionen (``SafetyFormRevision``) mit Text und Feldliste.
Ein Termin (``SafetySession``) hält eine mündliche Unterweisung fest, ein
Nachweis (``SafetyRecord``) die Bestätigung einer Person samt Abbild der
Antworten. Termin, Version und Nachweis sind append-only.

Nicht gespeichert werden Testpunkte, Verweildauer und Gründe fehlender Teilnahme.
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import IntegrityError, models, transaction
from django.db.models import Max, Q
from django.utils import timezone
from django.utils.translation import gettext, gettext_lazy

from .models import Membership, Station
from .orga_models import in_reading_audience, reading_audience

FIELD_TYPES = ("confirm", "yes_no", "choice", "text")
MAX_FIELDS = 30
TEXT_MAX = 200
CONTENT_MAX = 20000
DUE_SOON_DAYS = 30
FREE_TEXT_HELP = gettext_lazy("Keine Gesundheits-, Patienten- oder Einsatzdaten eintragen.")

_FIELD_KEYS = {"key", "label", "type", "options", "required"}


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


@dataclass(frozen=True)
class DueState:
    state: str  # "open" | "due_soon" | "done"
    last_confirmed: date | None
    due_on: date | None


# ---- Felder und Versionen ---------------------------------------------------


def validate_fields(fields) -> None:
    if not isinstance(fields, list):
        raise ValidationError(gettext("Die Feldliste ist ungültig."))
    if len(fields) > MAX_FIELDS:
        raise ValidationError(gettext("Höchstens %(n)s Felder je Version.") % {"n": MAX_FIELDS})
    seen = set()
    for item in fields:
        if not isinstance(item, dict) or set(item) != _FIELD_KEYS:
            raise ValidationError(gettext("Ein Feld ist unvollständig."))
        key, label, ftype, options, required = (item[k] for k in ("key", "label", "type", "options", "required"))
        if not isinstance(key, str) or not key or key in seen:
            raise ValidationError(gettext("Feldschlüssel müssen eindeutig sein."))
        seen.add(key)
        if not isinstance(label, str) or not 1 <= len(label) <= 200:
            raise ValidationError(gettext("Die Bezeichnung eines Felds braucht 1 bis 200 Zeichen."))
        if ftype not in FIELD_TYPES:
            raise ValidationError(gettext("Unbekannte Feldart."))
        if not isinstance(required, bool):
            raise ValidationError(gettext("Ein Feld ist unvollständig."))
        if not isinstance(options, list):
            raise ValidationError(gettext("Die Auswahl ist ungültig."))
        if ftype == "choice":
            ok = 2 <= len(options) <= 10 and all(isinstance(o, str) and o.strip() for o in options)
            if not ok:
                raise ValidationError(gettext("Eine Auswahl braucht 2 bis 10 nicht leere Antworten."))
        elif options:
            raise ValidationError(gettext("Nur Auswahlfelder haben Antworten zur Auswahl."))


@transaction.atomic
def publish_revision(form: SafetyForm, *, content: str, fields: list, user) -> SafetyFormRevision:
    if len(content) > CONTENT_MAX:
        raise ValidationError(gettext("Der Inhalt ist zu lang (höchstens %(n)s Zeichen).") % {"n": CONTENT_MAX})
    validate_fields(fields)
    if not content.strip() and not fields:
        raise ValidationError(gettext("Eine Version braucht Inhalt oder mindestens ein Feld."))
    latest = SafetyFormRevision.objects.filter(form=form).aggregate(top=Max("version"))["top"] or 0
    return SafetyFormRevision.objects.create(
        form=form, version=latest + 1, content=content, fields=fields, created_by=user
    )


# ---- Zielgruppe -------------------------------------------------------------


def can_manage(membership) -> bool:
    if membership is None or not membership.is_active:
        return False
    if membership.role in (Membership.Role.ADMIN, Membership.Role.SHIFT_LEAD):
        return True
    return bool(membership.is_safety_lead) and membership.role != Membership.Role.AUDITOR


def trainees(station):
    """Aktive Mitgliedschaften mit Inhaltsrolle, ohne Auditor und ohne Wachenterminal."""
    return reading_audience(station).select_related("user")


def _display_name(user) -> str:
    return user.get_full_name().strip() or user.get_username()


def display_name(user) -> str:
    return _display_name(user)


def trainee_names(station) -> list[str]:
    """Anzeigenamen aller Teilnehmenden einer Wache, alphabetisch (ohne Rücksicht auf Groß-/Kleinschreibung)."""
    names = [_display_name(m.user) for m in trainees(station)]
    return sorted(names, key=lambda name: (name.casefold(), name))


# ---- Fristen ----------------------------------------------------------------


def add_months(day: date, months: int) -> date:
    index = day.year * 12 + (day.month - 1) + months
    year, month = divmod(index, 12)
    month += 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def _state_for(form: SafetyForm, last: datetime | None, today: date) -> DueState:
    if last is None:
        return DueState("open", None, None)
    last_day = timezone.localtime(last).date()
    if form.interval_months is None:
        return DueState("done", last_day, None)
    due_on = add_months(last_day, form.interval_months)
    if today > due_on:
        return DueState("open", last_day, due_on)
    if (due_on - today).days <= DUE_SOON_DAYS:
        return DueState("due_soon", last_day, due_on)
    return DueState("done", last_day, due_on)


def due_state(form: SafetyForm, user, today: date) -> DueState:
    last = SafetyRecord.objects.filter(form=form, user=user).aggregate(last=Max("confirmed_at"))["last"]
    return _state_for(form, last, today)


def _active_trainings(station):
    return SafetyForm.objects.filter(
        station=station, status=SafetyForm.Status.ACTIVE, kind=SafetyForm.Kind.TRAINING
    )


def _last_map(forms, user_ids) -> dict[tuple[int, int], datetime]:
    rows = (
        SafetyRecord.objects.filter(form__in=forms, user_id__in=user_ids)
        .values("form_id", "user_id")
        .annotate(last=Max("confirmed_at"))
    )
    return {(row["form_id"], row["user_id"]): row["last"] for row in rows}


def own_open(station, user, today: date) -> list[SafetyForm]:
    """Aktive Unterweisungen, die für die Person offen oder bald fällig sind."""
    forms = list(_active_trainings(station))
    last = _last_map(forms, [user.pk])
    return [f for f in forms if _state_for(f, last.get((f.pk, user.pk)), today).state != "done"]


def open_counts(station, today: date) -> dict[int, tuple[int, int]]:
    forms = list(_active_trainings(station))
    user_ids = list(trainees(station).values_list("user_id", flat=True))
    last = _last_map(forms, user_ids)
    return {
        f.pk: (
            sum(_state_for(f, last.get((f.pk, uid)), today).state == "open" for uid in user_ids),
            len(user_ids),
        )
        for f in forms
    }


def open_names(form: SafetyForm, today: date) -> list[str]:
    memberships = list(trainees(form.station))
    last = _last_map([form], [m.user_id for m in memberships])
    names = [
        _display_name(m.user)
        for m in memberships
        if _state_for(form, last.get((form.pk, m.user_id)), today).state == "open"
    ]
    return sorted(names, key=lambda name: (name.casefold(), name))


# ---- Bestätigung ------------------------------------------------------------


def confirmation_refusal(form, membership, *, session=None, today: date) -> tuple[str, str] | None:
    """Warum die Person nicht bestätigen kann: (Code, Text), sonst ``None``."""
    if not in_reading_audience(membership) or membership.station_id != form.station_id:
        return "forbidden", gettext("Bestätigen ist nur mit dem eigenen Konto möglich.")
    if form.status != SafetyForm.Status.ACTIVE:
        return "not_active", gettext("Diese Formularvorlage ist nicht in Kraft.")
    if form.latest_revision is None:
        return "no_revision", gettext("Diese Formularvorlage hat noch keine Version.")
    if form.requires_oral_part and session is None:
        return "oral_required", gettext("Diese Unterweisung braucht einen Termin mit mündlichem Teil.")
    if session is not None and (session.form_id != form.pk or not session.is_open(today)):
        return "session_closed", gettext("Dieser Termin ist nicht mehr offen.")
    records = SafetyRecord.objects.filter(form=form, user=membership.user)
    if session is not None:
        exists = records.filter(session=session).exists()
    else:
        tz = timezone.get_current_timezone()
        start = timezone.make_aware(datetime.combine(today, datetime.min.time()), tz)
        exists = records.filter(confirmed_at__gte=start, confirmed_at__lt=start + timedelta(days=1)).exists()
    if exists:
        return "already_confirmed", gettext("Das ist bereits bestätigt.")
    return None


def _answer_image(fields: list, answers: dict) -> list[dict]:
    image = []
    for field in fields:
        key, ftype, label = field["key"], field["type"], field["label"]
        present = key in answers and answers[key] not in (None, "")
        if not present:
            if field["required"]:
                raise ValidationError(gettext("Bitte „%(label)s“ ausfüllen.") % {"label": label})
            continue
        value = answers[key]
        if ftype == "confirm":
            if value is not True:
                raise ValidationError(gettext("Bitte „%(label)s“ bestätigen.") % {"label": label})
        elif ftype == "yes_no":
            if not isinstance(value, bool):
                raise ValidationError(gettext("Bitte „%(label)s“ mit Ja oder Nein beantworten.") % {"label": label})
        elif ftype == "choice":
            if value not in field["options"]:
                raise ValidationError(gettext("Ungültige Auswahl bei „%(label)s“.") % {"label": label})
        else:
            if not isinstance(value, str):
                raise ValidationError(gettext("Ungültige Antwort bei „%(label)s“.") % {"label": label})
            value = value.strip()
            if len(value) > TEXT_MAX:
                raise ValidationError(
                    gettext("„%(label)s“ ist zu lang (höchstens %(n)s Zeichen).") % {"label": label, "n": TEXT_MAX}
                )
            if not value:
                if field["required"]:
                    raise ValidationError(gettext("Bitte „%(label)s“ ausfüllen.") % {"label": label})
                continue
        image.append({"label": label, "type": ftype, "value": value})
    return image


def record_confirmation(form, user, answers: dict, *, session=None, now=None) -> SafetyRecord:
    revision = session.revision if session is not None else form.latest_revision
    if revision is None:
        raise ValidationError(gettext("Diese Formularvorlage hat noch keine Version."))
    image = _answer_image(revision.fields, answers)
    try:
        with transaction.atomic():
            return SafetyRecord.objects.create(
                station=form.station,
                form=form,
                revision=revision,
                user=user,
                session=session,
                answers=image,
                confirmed_at=now or timezone.now(),
            )
    except IntegrityError as exc:
        raise ValidationError(gettext("Das ist bereits bestätigt.")) from exc
