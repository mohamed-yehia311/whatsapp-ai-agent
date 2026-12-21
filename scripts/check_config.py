"""Check that external credentials work, without printing any secret value.

make check-config      (runs inside the api container, using .env)
"""

from __future__ import annotations

import asyncio
import sys

import httpx

from app.config import Settings, get_settings, missing_config_warnings, secret
from app.whatsapp.client import error_message


def _err(resp: httpx.Response) -> str:
    try:
        body = resp.json()
        err = body.get("error") or {}
        if isinstance(err, dict):
            return str(err.get("message") or err.get("status") or body)[:300]
        return str(err)[:300]
    except ValueError:
        return resp.text[:300]


async def check_whatsapp(settings: Settings, http: httpx.AsyncClient) -> tuple[bool, str]:
    key = secret(settings.waha_api_key)
    if not key:
        return False, "WAHA_API_KEY not set (run `make whatsapp`)"
    resp = await http.get(
        f"{settings.waha_url.rstrip('/')}/api/sessions/{settings.waha_session}",
        headers={"X-Api-Key": key},
    )
    if resp.status_code == 404:
        return False, "no WhatsApp number linked yet (run `make whatsapp`)"
    if resp.status_code != 200:
        return False, f"HTTP {resp.status_code}: {error_message(resp)}"
    data = resp.json()
    if data.get("status") != "WORKING":
        return False, f"session status is {data.get('status')} (run `make whatsapp`)"
    number = str((data.get("me") or {}).get("id", "")).split("@")[0]
    return True, f"connected (number ending ...{number[-3:]})"


async def check_gemini(settings: Settings, http: httpx.AsyncClient) -> tuple[bool, str]:
    key = secret(settings.gemini_api_key)
    if not key:
        return False, "GEMINI_API_KEY not set"
    base = "https://generativelanguage.googleapis.com/v1beta"
    headers = {"x-goog-api-key": key}
    resp = await http.get(f"{base}/models", params={"pageSize": 1000}, headers=headers)
    if resp.status_code != 200:
        return False, f"HTTP {resp.status_code}: {_err(resp)}"
    names = {m["name"].removeprefix("models/") for m in resp.json().get("models", [])}
    problems = [
        f"{var}={model!r} is not available to this key"
        for var, model in (
            ("GEMINI_MODEL", settings.gemini_model),
            ("GEMINI_EMBEDDING_MODEL", settings.gemini_embedding_model),
        )
        if model not in names
    ]
    if problems:
        flash = sorted(n for n in names if "flash" in n)[-8:]
        emb = sorted(n for n in names if "embedding" in n)
        return False, "; ".join(problems) + f". Available flash: {flash}; embedding: {emb}"
    # Listed is not enough (retired models stay listed for old users): make a tiny real call.
    gen = await http.post(
        f"{base}/models/{settings.gemini_model}:generateContent",
        headers=headers,
        json={
            "contents": [{"role": "user", "parts": [{"text": "Reply with: ok"}]}],
            "generationConfig": {"maxOutputTokens": 16},
        },
    )
    if gen.status_code != 200:
        return False, f"GEMINI_MODEL={settings.gemini_model!r}: HTTP {gen.status_code}: {_err(gen)}"
    emb_resp = await http.post(
        f"{base}/models/{settings.gemini_embedding_model}:embedContent",
        headers=headers,
        json={
            "content": {"parts": [{"text": "ok"}]},
            "outputDimensionality": settings.embedding_dim,
        },
    )
    if emb_resp.status_code != 200:
        return False, (
            f"GEMINI_EMBEDDING_MODEL={settings.gemini_embedding_model!r}: "
            f"HTTP {emb_resp.status_code}: {_err(emb_resp)}"
        )
    return True, f"key ok; {settings.gemini_model} and {settings.gemini_embedding_model} answer"


async def main() -> int:
    settings = get_settings()
    for w in missing_config_warnings(settings):
        print(f"WARN  {w}")
    ok_all = True
    async with httpx.AsyncClient(timeout=15) as http:
        for name, check in (("whatsapp", check_whatsapp), ("gemini", check_gemini)):
            try:
                ok, detail = await check(settings, http)
            except httpx.HTTPError as exc:
                ok, detail = False, f"network error: {type(exc).__name__}"
            ok_all &= ok
            print(f"{'OK  ' if ok else 'FAIL'}  {name}: {detail}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
