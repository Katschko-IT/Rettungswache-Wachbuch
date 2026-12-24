"""``{% form_key %}``: Einmal-Schlüssel eines Formulars (core/form_once.py)."""

import secrets

from django import template
from django.utils.html import format_html

from core.form_once import FIELD

register = template.Library()


@register.simple_tag
def form_key():
    return format_html('<input type="hidden" name="{}" value="{}">', FIELD, secrets.token_hex(16))
