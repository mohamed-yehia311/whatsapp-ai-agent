"""Meta webhook signature: X-Hub-Signature-256 = "sha256=" + HMAC_SHA256(app_secret, raw_body)."""

from __future__ import annotations

import hashlib
import hmac


def sign(body: bytes, app_secret: str) -> str:
    return "sha256=" + hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()


def verify_signature(body: bytes, header: str | None, app_secret: str) -> bool:
    if not header or not header.startswith("sha256="):
        return False
    # Constant-time comparison: no timing side channel on the secret.
    return hmac.compare_digest(sign(body, app_secret), header)
