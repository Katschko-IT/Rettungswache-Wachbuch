"""Formulare für Arbeitssicherheit: Formularvorlage, Felder, Antworten und Termine."""

from __future__ import annotations

from datetime import date, timedelta

from django import forms
from django.contrib.auth.models import User
from django.forms import formset_factory
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from safety.models import (
    CONTENT_MAX,
    FIELD_TYPES,
    FREE_TEXT_HELP,
    MAX_FIELDS,
    TEXT_MAX,
    SafetyForm,
    SafetySession,
)
from safety.services import trainees

FIELD_TYPE_LABELS = {
    "confirm": _("Bestätigung (Kästchen)"),
    "yes_no": _("Ja oder Nein"),
    "choice": _("Auswahl"),
    "text": _("Kurzer Text"),
}
MAX_OPTIONS = 10


class SafetyFormMetaForm(forms.ModelForm):
    class Meta:
        model = SafetyForm
        fields = ["title", "legal_basis", "interval_months", "requires_oral_part", "status"]
        labels = {"status": _("Status")}

    def __init__(self, *args, station=None, **kwargs):
        self.station = station
        super().__init__(*args, **kwargs)
        self.fields["interval_months"].widget.attrs.update({"min": 1, "max": 60})

    def clean_title(self):
        title = self.cleaned_data["title"].strip()
        taken = SafetyForm.objects.filter(station=self.station, title=title).exclude(pk=self.instance.pk)
        if self.station is not None and taken.exists():
            raise forms.ValidationError(gettext("Eine Formularvorlage mit diesem Titel gibt es schon."))
        return title


class SafetyRevisionForm(forms.Form):
    content = forms.CharField(
        label=_("Inhalt der Unterweisung"),
        required=False,
        max_length=CONTENT_MAX,
        widget=forms.Textarea(attrs={"rows": 14}),
        help_text=FREE_TEXT_HELP,
    )


class SafetyFieldForm(forms.Form):
    label = forms.CharField(label=_("Bezeichnung"), required=False, max_length=200, help_text=FREE_TEXT_HELP)
    type = forms.ChoiceField(
        label=_("Art"),
        required=False,
        choices=[(key, FIELD_TYPE_LABELS[key]) for key in FIELD_TYPES],
        initial="confirm",
    )
    options = forms.CharField(
        label=_("Antworten zur Auswahl"),
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text=_("Nur bei „Auswahl“: eine Antwort je Zeile, 2 bis 10."),
    )
    required = forms.BooleanField(label=_("Pflichtfeld"), required=False)

    def clean(self):
        data = super().clean()
        label = (data.get("label") or "").strip()
        ftype = data.get("type") or "confirm"
        options = [line.strip() for line in (data.get("options") or "").splitlines() if line.strip()]
        data.update(label=label, type=ftype, options=options)
        if not label:
            if options or data.get("required"):
                self.add_error("label", gettext("Bitte eine Bezeichnung angeben."))
            return data
        if ftype == "choice":
            if not 2 <= len(options) <= MAX_OPTIONS:
                self.add_error("options", gettext("Eine Auswahl braucht 2 bis 10 Antworten."))
        elif options:
            self.add_error("options", gettext("Nur Auswahlfelder haben Antworten zur Auswahl."))
        return data


SafetyFieldFormSet = formset_factory(SafetyFieldForm, extra=3, max_num=MAX_FIELDS, validate_max=True)


def formset_initial(fields: list) -> list[dict]:
    return [
        {
            "label": f["label"],
            "type": f["type"],
            "options": "\n".join(f["options"]),
            "required": f["required"],
        }
        for f in fields
    ]


def fields_from_formset(formset) -> list:
    """Gültige Zeilen in Feldliste umsetzen; leere Zeilen entfallen, Schlüssel f1, f2, …"""
    fields: list[dict] = []
    for form in formset.forms:
        data = form.cleaned_data
        if not data or not data.get("label"):
            continue
        fields.append(
            {
                "key": f"f{len(fields) + 1}",
                "label": data["label"],
                "type": data["type"],
                "options": data["options"] if data["type"] == "choice" else [],
                "required": bool(data.get("required")),
            }
        )
    return fields


def build_answer_form(revision, data=None, *, auto_id="id_%s") -> forms.Form:
    """Ein Formularfeld je Eintrag der Version; Feldname = Schlüssel des Eintrags."""
    attrs: dict = {}
    for field in revision.fields:
        key, label, ftype, required = field["key"], field["label"], field["type"], field["required"]
        if ftype == "confirm":
            attrs[key] = forms.BooleanField(label=label, required=required)
        elif ftype == "yes_no":
            attrs[key] = forms.TypedChoiceField(
                label=label,
                required=required,
                choices=[("yes", _("Ja")), ("no", _("Nein"))],
                coerce=lambda value: value == "yes",
                empty_value=None,
                widget=forms.RadioSelect,
            )
        elif ftype == "choice":
            attrs[key] = forms.ChoiceField(
                label=label,
                required=required,
                choices=[("", "–")] + [(o, o) for o in field["options"]],
            )
        else:
            attrs[key] = forms.CharField(
                label=label, required=required, max_length=TEXT_MAX, strip=True, help_text=FREE_TEXT_HELP
            )
    form_class = type("SafetyAnswerForm", (forms.Form,), attrs)
    return form_class(data, auto_id=auto_id)


def answers_from_cleaned(revision, cleaned: dict) -> dict:
    """Antworten für ``record_confirmation``; ein nicht gesetztes Kästchen zählt als unbeantwortet."""
    answers = {}
    for field in revision.fields:
        value = cleaned.get(field["key"])
        if field["type"] == "confirm" and value is False:
            value = None
        answers[field["key"]] = value
    return answers


class _InstructorField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return obj.get_full_name().strip() or obj.get_username()


class SafetySessionForm(forms.Form):
    held_on = forms.DateField(
        label=_("Durchgeführt am"),
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        help_text=_("Heute oder bis zu 14 Tage zurück. Bestätigen können die Mitglieder 14 Tage lang."),
    )

    def __init__(self, *args, station, today: date, **kwargs):
        super().__init__(*args, **kwargs)
        self.today = today
        self.fields["instructor"] = _InstructorField(
            label=_("Unterweisende Person"),
            queryset=User.objects.filter(pk__in=trainees(station).values("user_id")).order_by(
                "first_name", "last_name", "username"
            ),
        )
        self.fields["held_on"].initial = today

    def clean_held_on(self):
        held_on = self.cleaned_data["held_on"]
        if held_on > self.today:
            raise forms.ValidationError(gettext("Das Datum darf nicht in der Zukunft liegen."))
        if held_on < self.today - timedelta(days=SafetySession.CONFIRM_WINDOW_DAYS):
            raise forms.ValidationError(gettext("Der Termin darf höchstens 14 Tage zurückliegen."))
        return held_on
