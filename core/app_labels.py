"""Welche Django-Apps zu Staffeta gehören.

Bewusst ohne Abhängigkeiten zu Fachmodulen, damit Querschnittsmodule
(Audit-Labels, Datenkatalog) die Liste nutzen können, ohne über ``core.apps``
die Modell-Importe aus ``ready()`` mitzuziehen (Import-Vertrag ``layers``).
"""

from django.apps import apps

OWN_APP_LABELS = ("core", "wiki", "safety", "coffee")


def own_models():
    """Modelle aller Staffeta-Apps, ohne Django und Drittanbieter."""
    for label in OWN_APP_LABELS:
        yield from apps.get_app_config(label).get_models()
