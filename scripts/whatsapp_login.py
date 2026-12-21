"""Link a WhatsApp number: print WAHA's QR code in the terminal and wait until it is scanned.

make whatsapp      (starts WAHA, then runs this inside the api container)
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from typing import Any

import httpx
import segno

from app.config import get_settings, secret
from app.whatsapp.client import error_message


class LoginError(Exception):
    pass


class WahaSession:
    def __init__(self, http: httpx.AsyncClient, name: str) -> None:
        self.http = http
        self.name = name

    async def _call(self, method: str, path: str, **kw: Any) -> httpx.Response:
        resp = await self.http.request(method, path, **kw)
        if resp.status_code == 401:
            raise LoginError("WAHA refused the API key: run `make down`, then `make whatsapp`")
        return resp

    async def info(self) -> dict[str, Any] | None:
        """Session details, or None while WAHA is still booting."""
        try:
            resp = await self._call("GET", f"/api/sessions/{self.name}")
        except httpx.TransportError:
            return None
        if resp.status_code == 404:
            return {"status": "MISSING"}
        if resp.status_code != 200:
            raise LoginError(f"HTTP {resp.status_code}: {error_message(resp)}")
        data: dict[str, Any] = resp.json()
        return data

    async def start(self, status: str) -> None:
        if status == "MISSING":
            body = {"name": self.name, "start": True}
            resp = await self._call("POST", "/api/sessions", json=body)
        else:
            action = "restart" if status == "FAILED" else "start"
            resp = await self._call("POST", f"/api/sessions/{self.name}/{action}")
        if resp.status_code >= 400:
            raise LoginError(f"cannot start the session: {error_message(resp)}")

    async def qr(self) -> str | None:
        resp = await self._call("GET", f"/api/{self.name}/auth/qr", params={"format": "raw"})
        return str(resp.json().get("value") or "") or None if resp.status_code == 200 else None


async def login(session: WahaSession, timeout_s: float, poll_s: float = 2.0) -> str:
    """Drive the session to WORKING; returns the linked number."""
    deadline = time.monotonic() + timeout_s
    shown: str | None = None
    while time.monotonic() < deadline:
        info = await session.info()
        status = info.get("status") if info else None
        if info and status == "WORKING":
            return str((info.get("me") or {}).get("id") or "").split("@")[0].split(":")[0]
        if status in {"MISSING", "STOPPED", "FAILED"}:
            await session.start(status)
        elif status == "SCAN_QR_CODE":
            code = await session.qr()
            if code and code != shown:  # WhatsApp replaces the code every ~20-60 s
                shown = code
                segno.make(code, error="l").terminal(compact=True, border=2)
                print(
                    "On the bot's phone: WhatsApp > Linked devices > Link a device, "
                    "then scan the newest code above.\n",
                    flush=True,
                )
        await asyncio.sleep(poll_s)
    raise LoginError("timed out: run `make whatsapp` again for a new code")


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=float, default=300.0)
    args = parser.parse_args()
    settings = get_settings()
    key = secret(settings.waha_api_key)
    if not key:
        print("error: WAHA_API_KEY is not set: run `make whatsapp`")
        return 1
    print("Connecting to WhatsApp...", flush=True)
    async with httpx.AsyncClient(
        base_url=settings.waha_url, headers={"X-Api-Key": key}, timeout=30
    ) as http:
        try:
            number = await login(WahaSession(http, settings.waha_session), args.timeout)
        except (LoginError, httpx.HTTPError) as exc:
            print(f"error: {str(exc) or type(exc).__name__}")
            return 1
    print(f"Connected as +{number}. Send it a WhatsApp message from another phone.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
