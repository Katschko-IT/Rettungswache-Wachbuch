"""Helpers for end-to-end encrypted messaging (ciphertext only on server)."""

from __future__ import annotations

import base64
import re
from typing import TypeGuard

from cryptography.hazmat.primitives.asymmetric import ec
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import connection

from .access import CONTENT_ROLES
from .models import ChatBlock, UserCryptoIdentity

B64_RE = re.compile(r"[A-Za-z0-9_\-=]+")
# Für 2.000 Zeichen: bis zu 6 Byte je Zeichen in JSON, dazu Angaben zur Datei, Prüfwert und base64.
MAX_CIPHER_CHARS = 18_000
MAX_WRAPS = 80
# Felder, in denen ein alter oder fehlerhafter Client Lesbares mitschicken könnte.
PLAINTEXT_FIELDS = ("body", "legacy_body", "text", "plaintext", "message", "subject", "passphrase", "private_jwk")


def is_storable_text(value: object) -> TypeGuard[str]:
    """Text, den die Datenbank speichern kann: kein NUL und keine einzelnen Surrogate."""
    return isinstance(value, str) and "\0" not in value and not any("\ud800" <= char <= "\udfff" for char in value)


def b64url_ok(value, *, max_len=4096):
    if not isinstance(value, str) or not value or len(value) > max_len:
        return False
    return bool(B64_RE.fullmatch(value))


def _p256_coordinate(value) -> int | None:
    """32-Byte-Koordinate in kanonischem base64url ohne Auffüllzeichen, sonst ``None``."""
    if not b64url_ok(value, max_len=43) or len(value) != 43 or "=" in value:
        return None
    raw = base64.urlsafe_b64decode(value + "=")
    if base64.urlsafe_b64encode(raw).rstrip(b"=").decode() != value:
        return None
    return int.from_bytes(raw)


def is_p256_public_jwk(jwk) -> bool:
    """Punkt auf P-256? Ein ungültiger Schlüssel verhindert sonst das Verschlüsseln für alle."""
    if not isinstance(jwk, dict) or jwk.get("kty") != "EC" or jwk.get("crv") != "P-256":
        return False
    x, y = _p256_coordinate(jwk.get("x")), _p256_coordinate(jwk.get("y"))
    if x is None or y is None:
        return False
    try:
        ec.EllipticCurvePublicNumbers(x, y, ec.SECP256R1()).public_key()
    except ValueError:
        return False
    return True


def parse_user_ids(values):
    """Check the database range before using user IDs in an IN lookup."""
    _, max_id = connection.ops.integer_field_range(User._meta.pk.get_internal_type())
    ids = {int(value) for value in values}
    if any(not 0 < user_id <= max_id for user_id in ids):
        raise ValueError("Invalid user ID")
    return ids


def station_content_users(station):
    """Personen mit Zugriff auf Nachrichten; ohne das gemeinsame Dienstkonto des Wachenterminals."""
    return (
        User.objects.filter(
            is_active=True,
            station_memberships__station=station,
            station_memberships__is_active=True,
            station_memberships__role__in=CONTENT_ROLES,
            terminal_station_code__isnull=True,
        )
        .distinct()
        .order_by("first_name", "username")
    )


def conversation_blockers(conversation) -> set[int]:
    """Wer von beiden den Einzelchat gesperrt hat; Senden und Push ruhen dann in beide Richtungen."""
    pair = (conversation.user_low_id, conversation.user_high_id)
    return set(
        ChatBlock.objects.filter(
            station_id=conversation.station_id, blocker_id__in=pair, blocked_id__in=pair
        ).values_list("blocker_id", flat=True)
    )


def conversation_peer_available(conversation, user, station) -> bool:
    """Ob das Gegenüber noch zu den aktiven, inhaltlichen Personen der Wache gehört."""
    peer_id = conversation.user_high_id if conversation.user_low_id == user.pk else conversation.user_low_id
    return station_content_users(station).filter(pk=peer_id).exists()


def key_fingerprint(public_jwk):
    """Deterministic fingerprint of an EC P-256 public key.

    Computed over the canonical form ``crv|x|y`` (base64url values as stored),
    first 128 bits of hex-encoded SHA-256, grouped into 4 blocks of 8 hex characters. Identical
    on server and client so colleagues can compare visually or via QR.
    """
    import hashlib

    if not isinstance(public_jwk, dict):
        return None
    crv = public_jwk.get("crv") or ""
    x = public_jwk.get("x") or ""
    y = public_jwk.get("y") or ""
    if not x or not y:
        return None
    canonical = f"{crv}|{x}|{y}".encode()
    digest = hashlib.sha256(canonical).hexdigest()
    return " ".join(digest[i : i + 8] for i in range(0, 32, 8))


def _fingerprint_payload(user_id, label, public_jwk):
    fingerprint = key_fingerprint(public_jwk)
    return {
        "user_id": user_id,
        "label": label,
        "public_jwk": public_jwk,
        "has_keys": public_jwk is not None,
        "fingerprint": fingerprint,
    }


def public_keys_for_users(users):
    identities = {item.user_id: item.public_jwk for item in UserCryptoIdentity.objects.filter(user__in=users)}
    payload = []
    for user in users:
        payload.append(
            _fingerprint_payload(
                user.id,
                (user.first_name or user.username),
                identities.get(user.id),
            )
        )
    return payload


def validate_encrypted_payload(data, *, required_recipient_ids):
    """Validate client ciphertext without ever decrypting it."""
    if not isinstance(data, dict):
        raise ValidationError("Ungültige verschlüsselte Nachricht.")
    if not data.get("is_encrypted", True) or any(data.get(name) for name in PLAINTEXT_FIELDS):
        raise ValidationError("Nachrichten werden nur verschlüsselt angenommen. Bitte App oder Seite neu laden.")
    ciphertext = data.get("ciphertext")
    nonce = data.get("nonce")
    wraps = data.get("key_wraps")
    if not b64url_ok(ciphertext, max_len=MAX_CIPHER_CHARS):
        raise ValidationError("Ciphertext fehlt oder ist ungültig.")
    if not b64url_ok(nonce, max_len=64):
        raise ValidationError("Nonce fehlt oder ist ungültig.")
    if not isinstance(wraps, dict) or not wraps or len(wraps) > MAX_WRAPS:
        raise ValidationError("Schlüsselumschläge fehlen oder sind ungültig.")
    required = {str(int(item)) for item in required_recipient_ids}
    wrap_ids = set(wraps.keys())
    missing = required - wrap_ids
    if missing:
        raise ValidationError("Nicht alle Empfänger haben einen Schlüsselumschlag.")
    cleaned_wraps = {}
    for user_id, wrap in wraps.items():
        if user_id not in required:
            # Ignore unknown extras, but keep required set exact for privacy channels.
            continue
        if not isinstance(wrap, dict):
            raise ValidationError("Schlüsselumschlag ungültig.")
        epk = wrap.get("epk")
        wrapped = wrap.get("wrapped_key")
        if not isinstance(epk, dict) or not isinstance(wrapped, str) or "." not in wrapped:
            raise ValidationError("Schlüsselumschlag ungültig.")
        iv_part, data_part = wrapped.split(".", 1)
        if not b64url_ok(iv_part, max_len=64) or not b64url_ok(data_part, max_len=512):
            raise ValidationError("Schlüsselumschlag ungültig.")
        cleaned_wraps[user_id] = {
            "epk": {
                "kty": epk.get("kty"),
                "crv": epk.get("crv"),
                "x": epk.get("x"),
                "y": epk.get("y"),
            },
            "wrapped_key": wrapped,
        }
        if cleaned_wraps[user_id]["epk"]["kty"] != "EC" or cleaned_wraps[user_id]["epk"]["crv"] != "P-256":
            raise ValidationError("Nur ECDH P-256 wird unterstützt.")
        if not b64url_ok(cleaned_wraps[user_id]["epk"]["x"], max_len=128):
            raise ValidationError("Öffentlicher Ephemeral-Schlüssel ungültig.")
        if not b64url_ok(cleaned_wraps[user_id]["epk"]["y"], max_len=128):
            raise ValidationError("Öffentlicher Ephemeral-Schlüssel ungültig.")
    if set(cleaned_wraps) != required:
        raise ValidationError("Schlüsselumschläge passen nicht zu den Empfängern.")
    return {
        "ciphertext": ciphertext,
        "nonce": nonce,
        "key_wraps": cleaned_wraps,
        "algo": "A256GCM+ECDH-ES",
    }


def ordered_pair(user_a_id, user_b_id):
    low, high = sorted((int(user_a_id), int(user_b_id)))
    if low == high:
        raise ValidationError("Privater Chat braucht zwei unterschiedliche Personen.")
    return low, high


def user_can_access_conversation(user, conversation):
    return user.id in {conversation.user_low_id, conversation.user_high_id}


def serialize_message_for_client(message, viewer_id):
    """Return ciphertext envelope; never include legacy plaintext for encrypted rows."""
    if message.is_encrypted:
        wraps = message.key_wraps or {}
        mine = wraps.get(str(viewer_id))
        return {
            "id": message.pk,
            "author_id": message.author_id,
            "created_at": message.created_at.isoformat(),
            "is_encrypted": True,
            "ciphertext": message.ciphertext,
            "nonce": message.nonce,
            "wrap": mine,
            "algo": message.algo,
        }
    return {
        "id": message.pk,
        "author_id": message.author_id,
        "created_at": message.created_at.isoformat(),
        "is_encrypted": False,
        "legacy_body": message.body,
    }
