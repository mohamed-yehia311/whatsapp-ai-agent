"""Create (or reset the password of) a dashboard user.

make create-admin EMAIL=owner@example.com PASSWORD='a long password' [BUSINESS=1]
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from sqlalchemy import select

from app.admin.auth import hash_password
from app.db.models import AdminUser, Business
from app.db.session import dispose_engine, get_sessionmaker


async def create_admin(email: str, password: str, business_id: int | None) -> str:
    if len(password) < 10:
        raise ValueError("password must be at least 10 characters")
    email = email.strip().lower()
    async with get_sessionmaker()() as session:
        if business_id is None:
            business = await session.scalar(select(Business).order_by(Business.id).limit(1))
        else:
            business = await session.get(Business, business_id)
        if business is None:
            raise ValueError("no business found: run `make setup-business` first")
        user = await session.scalar(select(AdminUser).where(AdminUser.email == email))
        if user is None:
            session.add(
                AdminUser(
                    business_id=business.id, email=email, password_hash=hash_password(password)
                )
            )
            verb = "created"
        else:
            user.password_hash = hash_password(password)
            user.business_id = business.id
            verb = "updated"
        await session.commit()
        return f"{verb} admin {email} for business #{business.id} ({business.name})"


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--email", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--business-id", type=int)
    args = parser.parse_args()
    try:
        print(await create_admin(args.email, args.password, args.business_id))
    except ValueError as exc:
        print(f"error: {exc}")
        return 1
    finally:
        await dispose_engine()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
