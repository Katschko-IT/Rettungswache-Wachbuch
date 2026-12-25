"""Mitgelieferte Hintergrundbilder für den Chat im Web (ADR-0005, Punkt 8).

Neues Bild: ``<name>-hell.webp`` und ``<name>-dunkel.webp`` nach
``core/static/core/chat/`` legen und hier eine Zeile ergänzen. „Ohne“ steht im
Template und bleibt der Standard. Die Auswahl merkt sich nur der Browser
(``core/static/core/chat_background.js``).
"""

from __future__ import annotations

from django.templatetags.static import static
from django.utils.translation import gettext
from django.utils.translation import gettext_noop as _

# (name, Bezeichnung); die Bezeichnung mit ``gettext_noop`` als ``_`` markieren.
CHAT_BACKGROUNDS: tuple[tuple[str, str], ...] = (
    ("nebel", _("Nebel")),
    ("papier", _("Papier")),
    ("hoehenlinien", _("Höhenlinien")),
    ("wasser", _("Wasser")),
    ("blaetter", _("Blätter")),
    ("duenen", _("Dünen")),
)


def background_files(name: str) -> tuple[str, str]:
    return f"core/chat/{name}-hell.webp", f"core/chat/{name}-dunkel.webp"


def background_choices() -> list[dict[str, str]]:
    choices = []
    for name, label in CHAT_BACKGROUNDS:
        light, dark = background_files(name)
        choices.append({"name": name, "label": gettext(label), "light": static(light), "dark": static(dark)})
    return choices
