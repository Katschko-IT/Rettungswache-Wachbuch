"""Constrained profile-avatar processing (no general file uploads)."""

from __future__ import annotations

import struct
from io import BytesIO

from django.core.exceptions import ValidationError
from PIL import Image, ImageOps, UnidentifiedImageError

ALLOWED_CONTENT_TYPES = {
    "image/jpeg": "JPEG",
    "image/png": "PNG",
    "image/webp": "WEBP",
}
MAX_UPLOAD_BYTES = 2 * 1024 * 1024
# Obergrenze vor dem Dekodieren: ein kleines, stark komprimiertes Bild kann sonst
# mehrere hundert MB Arbeitsspeicher belegen (Raspberry Pi).
MAX_AVATAR_PIXELS = 25_000_000
AVATAR_SIZE = 192
OUTPUT_CONTENT_TYPE = "image/jpeg"


def _too_large():
    return ValidationError("Das Bild darf höchstens 2 MB groß sein.", code="too_large")


def process_avatar_upload(uploaded_file):
    """Validate and normalize an avatar to a small JPEG byte string."""
    if uploaded_file is None:
        raise ValidationError("Bitte ein Bild wählen.")
    size = getattr(uploaded_file, "size", None)
    if size is not None and size > MAX_UPLOAD_BYTES:
        raise _too_large()
    content_type = (getattr(uploaded_file, "content_type", "") or "").lower()
    if content_type and content_type not in ALLOWED_CONTENT_TYPES:
        raise ValidationError("Erlaubt sind JPEG, PNG oder WebP.", code="unsupported")
    raw = uploaded_file.read()
    if len(raw) > MAX_UPLOAD_BYTES:
        raise _too_large()
    try:
        # Nur die erlaubten Formate dekodieren, gleich was der Client angibt.
        image = Image.open(BytesIO(raw), formats=list(ALLOWED_CONTENT_TYPES.values()))
        width, height = image.size
        if width <= 0 or height <= 0 or width * height > MAX_AVATAR_PIXELS:
            raise ValidationError("Das Bild hat zu viele Bildpunkte. Bitte ein kleineres Bild wählen.")
        image.load()
        # Handys speichern Hochkant-Fotos gedreht und vermerken die Drehung in EXIF.
        image = ImageOps.exif_transpose(image)
    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
        # Beschädigte Dateien melden die Pillow-Leser auch so:
        SyntaxError,
        LookupError,
        TypeError,
        EOFError,
        struct.error,
        Image.DecompressionBombError,
    ) as exc:
        raise ValidationError("Die Datei ist kein gültiges Bild.", code="unsupported") from exc
    if image.mode not in {"RGB", "L"}:
        image = image.convert("RGBA")
        background = Image.new("RGB", image.size, (255, 255, 255))
        background.paste(image, mask=image.split()[-1] if image.mode == "RGBA" else None)
        image = background
    elif image.mode != "RGB":
        image = image.convert("RGB")
    # Mittiger Ausschnitt: Hochkant-Fotos bekämen im runden Rahmen sonst weiße Ränder.
    # Das neue Bild enthält keine Metadaten (EXIF, Standort) aus dem Original.
    canvas = Image.new("RGB", (AVATAR_SIZE, AVATAR_SIZE))
    canvas.paste(ImageOps.fit(image, canvas.size, Image.Resampling.LANCZOS))
    buffer = BytesIO()
    canvas.save(buffer, format="JPEG", quality=85, optimize=True)
    return buffer.getvalue(), OUTPUT_CONTENT_TYPE


def initials_for(user):
    first = (user.first_name or "").strip()
    last = (user.last_name or "").strip()
    if first and last:
        return f"{first[0]}{last[0]}".upper()
    if first:
        return first[:2].upper()
    username = (user.username or "?").strip()
    return username[:2].upper()
