"""Formulare für Checklisten-Vorlagen (Verwaltung → Checklisten)."""

from __future__ import annotations

from decimal import Decimal

from django import forms
from django.utils import formats
from django.utils.translation import gettext_lazy as _

from .checklists_service import number_text
from .models import Checklist, ChecklistItem

# Leere Zeilen, die das Formular zusätzlich anbietet, und Obergrenze je Liste.
EXTRA_ITEMS = 3
MAX_ITEMS = 100


class ChecklistForm(forms.ModelForm):
    class Meta:
        model = Checklist
        fields = ["title", "description", "is_active", "requires_personal_login"]
        labels = {
            "title": _("Titel"),
            "description": _("Beschreibung"),
            "is_active": _("In Gebrauch"),
            "requires_personal_login": _("Erfordert persönliche Anmeldung"),
        }
        help_texts = {
            "description": _("Ein Satz, der unter dem Titel steht. Keine Patienten- oder Einsatzdaten."),
            "is_active": _(
                "Nur Checklisten in Gebrauch lassen sich ausfüllen. Gelöscht wird nichts: Ausgefüllte Checklisten "
                "bleiben im Verlauf."
            ),
            "requires_personal_login": _(
                "Für Prüfungen mit Nachweischarakter. Am gemeinsamen Wachenterminal ist die Liste dann gesperrt."
            ),
        }


class LimitField(forms.DecimalField):
    """Grenzwert mit Komma oder Punkt; Textfeld, damit die Bildschirmtastatur beides annimmt."""

    widget = forms.TextInput

    def __init__(self, **kwargs):
        super().__init__(max_digits=8, decimal_places=2, required=False, **kwargs)
        self.widget.attrs["inputmode"] = "decimal"

    def prepare_value(self, value):
        if isinstance(value, Decimal):
            return number_text(value).replace(".", str(formats.get_format("DECIMAL_SEPARATOR")))
        return value

    def to_python(self, value):
        return super().to_python(value.replace(",", ".") if isinstance(value, str) else value)


class ChecklistItemForm(forms.ModelForm):
    position = forms.IntegerField(
        label=_("Reihenfolge"),
        min_value=0,
        max_value=100000,
        required=False,
        widget=forms.NumberInput(attrs={"inputmode": "numeric"}),
    )
    min_value = LimitField(label=_("Untergrenze"))
    max_value = LimitField(label=_("Obergrenze"))

    class Meta:
        model = ChecklistItem
        fields = ["text", "position", "is_required", "measurement_unit", "min_value", "max_value"]
        labels = {
            "text": _("Prüfpunkt"),
            "is_required": _("Pflichtpunkt"),
            "measurement_unit": _("Einheit (z. B. °C, bar)"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            # Leer heißt: ans Ende. Die 0 aus dem Modell stünde sonst in jeder leeren Zeile.
            self.initial.pop("position", None)

    def has_changed(self):
        # Eine neue Zeile ohne Text und Werte bleibt leer, auch wenn nur das Häkchen anders steht.
        if self.instance.pk is None and set(self.changed_data) <= {"is_required"}:
            return False
        return super().has_changed()

    def clean(self):
        cleaned = super().clean()
        low, high = cleaned.get("min_value"), cleaned.get("max_value")
        if low is not None and high is not None and low > high:
            self.add_error("max_value", _("Die Obergrenze darf nicht kleiner als die Untergrenze sein."))
        return cleaned

    def clean_position(self):
        # Das Modell verlangt eine Zahl; die endgültige vergibt das Speichern.
        value = self.cleaned_data.get("position")
        return (self.instance.position or 0) if value is None else value


class BaseChecklistItemFormSet(forms.BaseInlineFormSet):
    def add_fields(self, form, index):
        super().add_fields(form, index)
        if "DELETE" in form.fields:
            form.fields["DELETE"].label = _("Prüfpunkt entfernen")

    def clean(self):
        super().clean()
        # Fremde oder inzwischen gelöschte ID: nicht stillschweigend als neuen Punkt anlegen.
        if any(form.instance.pk is None for form in self.initial_forms):
            raise forms.ValidationError(
                _("Die Prüfpunkte haben sich inzwischen geändert. Bitte die Seite neu öffnen und noch einmal ändern.")
            )

    def removed(self) -> list[ChecklistItem]:
        return [form.instance for form in self.deleted_forms if form.instance.pk]

    def ordered_forms_to_save(self) -> list[forms.ModelForm]:
        """Ausgefüllte Zeilen nach „Reihenfolge“; ohne Zahl ans Ende, gleiche Zahl in Zeilenfolge."""
        deleted = set(self.deleted_forms)
        kept = [form for form in self.forms if form not in deleted and (form.instance.pk or form.has_changed())]

        def key(pair):
            index, form = pair
            raw = form["position"].value()
            blank = raw is None or not str(raw).strip()
            return (blank, 0 if blank else form.cleaned_data["position"], index)

        return [form for _index, form in sorted(enumerate(kept), key=key)]


ChecklistItemFormSet = forms.inlineformset_factory(
    Checklist,
    ChecklistItem,
    form=ChecklistItemForm,
    formset=BaseChecklistItemFormSet,
    extra=EXTRA_ITEMS,
    max_num=MAX_ITEMS,
    validate_max=True,
    can_delete=True,
    can_delete_extra=False,
)
