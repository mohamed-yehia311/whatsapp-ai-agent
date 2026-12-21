"""WAHA webhook signature: X-Webhook-Hmac = hex HMAC_SHA512(hmac_key, raw_body)."""

from __future__ import annotations

import hashlib
import hmac

SIGNATURE_HEADER = "X-Webhook-Hmac"


def sign(body: bytes, hmac_key: str) -> str:
    return hmac.new(hmac_key.encode(), body, hashlib.sha512).hexdigest()


def verify_signature(body: bytes, header: str | None, hmac_key: str) -> bool:
    if not header:
        return False
    # Constant-time comparison: no timing side channel on the key. Bytes, because
    # compare_digest raises on non-ASCII strings and the header is attacker-controlled.
    return hmac.compare_digest(sign(body, hmac_key).encode(), header.strip().lower().encode())
