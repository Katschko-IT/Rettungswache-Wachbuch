"""Öffentliche Adresse für Links und QR-Codes, die ein anderes Gerät öffnet.

Am Bildschirm des Servers selbst (Kiosk unter ``http://localhost:<Port>``)
zeigte ein Link aus dem Anfrage-Host auf dem Handy oder Tablet ins Leere.
Deshalb gilt ``SITE_URL``, wenn der Betreiber sie gesetzt hat; sonst der von
``ALLOWED_HOSTS`` geprüfte Host der Anfrage.
"""

from __future__ import annotations

from ipaddress import ip_address
from urllib.parse import urlparse

from django.conf import settings


def _site_url():
    configured = (getattr(settings, "SITE_URL", "") or "").strip().rstrip("/")
    parsed = urlparse(configured)
    return (configured, parsed) if parsed.scheme in {"http", "https"} and parsed.netloc else ("", parsed)


def configured_origin() -> str:
    """``SITE_URL``, wenn ein anderes Gerät sie öffnen kann; sonst leer (fehlt, localhost)."""
    configured, parsed = _site_url()
    host = (parsed.hostname or "") if configured else ""
    if not host or host == "localhost" or host.endswith(".localhost"):
        return ""
    try:
        address = ip_address(host)
    except ValueError:
        return configured
    return "" if address.is_loopback or address.is_unspecified else configured


def public_origin(request) -> str:
    configured, _parsed = _site_url()
    if configured:
        return configured
    return request.build_absolute_uri("/").rstrip("/")


def public_url(request, path: str) -> str:
    """Absolute Adresse zu ``path`` (aus ``reverse()``, beginnt mit „/“)."""
    return public_origin(request) + path
