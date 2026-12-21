"""Make a wa.me link + QR code for the demo number (for the README / a poster).

make qr NUMBER=201234567890 [TEXT="السلام عليكم"]
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from urllib.parse import quote

import segno


def wa_link(number: str, text: str | None = None) -> str:
    digits = re.sub(r"\D", "", number)
    if not 8 <= len(digits) <= 15:
        raise ValueError("number must be in international format, digits only, e.g. 2012…")
    return f"https://wa.me/{digits}" + (f"?text={quote(text)}" if text else "")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("number")
    parser.add_argument("--text", default="السلام عليكم")
    parser.add_argument("--out", default="docs/whatsapp-qr.png")
    args = parser.parse_args()
    link = wa_link(args.number, args.text)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    segno.make(link, error="m").save(args.out, scale=8, border=2, dark="#0f6b57")
    print(link)
    print(f"QR saved to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
