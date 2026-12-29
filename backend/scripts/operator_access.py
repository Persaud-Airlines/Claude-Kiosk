#!/usr/bin/env python3
"""Get back into the platform operator's account, or add another operator. Run it on the server itself.

  python scripts/operator_access.py                                     # lists the operator accounts
  python scripts/operator_access.py you@example.com                     # one-time link to choose a new password
  python scripts/operator_access.py you@example.com --reset-two-factor  # also switches off a lost authenticator app
  python scripts/operator_access.py new@example.com --create "Full Name"
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select  # noqa: E402

from app.core.audit import audit  # noqa: E402
from app.core.database import get_sessionmaker, reset_engine  # noqa: E402
from app.models import Role, User  # noqa: E402
from app.services.accounts import create_account, password_link  # noqa: E402


async def run(args: argparse.Namespace) -> int:
    async with get_sessionmaker()() as db:
        operators = (await db.execute(select(User).where(User.role == Role.SUPERSUDO).order_by(User.email))).scalars().all()
        if not args.email:
            print("Operator accounts:")
            for u in operators:
                state = "active" if u.is_active else "deactivated"
                print(f"  {u.email}  ({u.full_name}, {state}, two-factor {'on' if u.mfa_enabled else 'off'})")
            print("\nFor a new password:  python scripts/operator_access.py EMAIL")
            return 0
        user = (await db.execute(select(User).where(func.lower(User.email) == args.email.strip().lower()))).scalar_one_or_none()
        if args.create:
            if user:
                print(f"{args.email} already has an account.", file=sys.stderr)
                return 1
            user, link = await create_account(db, email=args.email, full_name=args.create, role=Role.SUPERSUDO)
        elif user is None or user.role != Role.SUPERSUDO:
            print(f"{args.email} is not an operator account. Run this without an email to see them.", file=sys.stderr)
            return 1
        else:
            user.is_active = True
            user.failed_login_count, user.locked_until = 0, None
            if args.reset_two_factor:
                user.mfa_enabled, user.mfa_secret = False, None
            link = password_link(user)
        await audit(db, "PASSWORD_LINK_CREATED", actor_user_id=user.id, target=f"user:{user.id}", details={"by": "server console"})
        await db.commit()
        print(f"Open this link to choose a password for {user.email}. It works once, until {link.expires_at:%Y-%m-%d %H:%M} UTC:\n")
        print(link.url)
    return 0


async def main(args: argparse.Namespace) -> int:
    try:
        return await run(args)
    finally:
        await reset_engine()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("email", nargs="?")
    ap.add_argument("--reset-two-factor", action="store_true")
    ap.add_argument("--create", metavar="FULL NAME")
    raise SystemExit(asyncio.run(main(ap.parse_args())))
