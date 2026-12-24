"""Öffentliche Adresse für Links und QR-Codes, die ein anderes Gerät öffnet.

Am Bildschirm des Servers selbst (Kiosk unter ``http://localhost:<Port>``)
zeigte ein Link aus dem Anfrage-Host auf dem Handy oder Tablet ins Leere.
Deshalb gilt ``SITE_URL``, wenn der Betreiber sie gesetzt hat; sonst der von
``ALLOWED_HOSTS`` geprüfte Host der Anfrage.
"""

from __future__ import annotations

from urllib.parse import urlparse

from django.conf import settings


def public_origin(request) -> str:
    configured = (getattr(settings, "SITE_URL", "") or "").strip().rstrip("/")
    parsed = urlparse(configured)
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return configured
    return request.build_absolute_uri("/").rstrip("/")


def public_url(request, path: str) -> str:
    """Absolute Adresse zu ``path`` (aus ``reverse()``, beginnt mit „/“)."""
    return public_origin(request) + path
