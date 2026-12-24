"""Ein Formular, ein Eintrag: Schutz vor doppeltem Absenden (Doppeltipp am Touch-Bildschirm).

``{% form_key %}`` gibt jedem ausgelieferten Formular einen zufälligen Schlüssel
mit. ``once_per_form`` nimmt ihn je Konto genau einmal an, in derselben
Transaktion wie den Eintrag: Scheitert das Speichern oder zeigt die Ansicht das
Formular mit Fehlern erneut, gilt der Schlüssel weiter als unbenutzt. Formulare
ohne Schlüssel (ältere offene Seiten) laufen unverändert durch.
"""

from __future__ import annotations

import re
from functools import wraps

from django.contrib import messages
from django.db import transaction
from django.shortcuts import redirect
from django.utils.translation import gettext as _

from . import rate_limit

FIELD = "form_key"
_KEY = re.compile(r"[0-9a-f]{32}")
_VALID_SECONDS = 24 * 60 * 60


def once_per_form(duplicate_url: str):
    """Zweites Absenden desselben Formulars: Hinweis und weiter zu ``duplicate_url``."""

    def decorator(view_func):
        @wraps(view_func)
        def wrapped(request, *args, **kwargs):
            key = request.POST.get(FIELD, "") if request.method == "POST" else ""
            if not _KEY.fullmatch(key):
                return view_func(request, *args, **kwargs)
            with transaction.atomic():
                if not rate_limit.consume(
                    "form_once", f"{request.user.pk}:{key}", limit=1, window_seconds=_VALID_SECONDS
                ):
                    messages.info(request, _("Schon gespeichert. Der Eintrag wurde nicht doppelt angelegt."))
                    return redirect(duplicate_url)
                response = view_func(request, *args, **kwargs)
                if response.status_code != 302:
                    transaction.set_rollback(True)
            return response

        return wrapped

    return decorator
