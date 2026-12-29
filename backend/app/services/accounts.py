"""Staff accounts: who may manage whom, and one-time links that let people choose their own password."""
from __future__ import annotations

import secrets
import uuid
from datetime import timedelta

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.config import get_settings
from ..core.security import create_token, hash_password, utcnow
from ..models import Role, School, User
from ..schemas import PasswordLink

INVITE_TTL = timedelta(days=7)
RESET_TTL = timedelta(hours=24)

# Roles each role may create, reset, deactivate and delete (within its own organization or school).
MANAGEABLE: dict[Role, set[Role]] = {
    Role.SUPERSUDO: {Role.ORG_ADMIN},
    Role.ORG_ADMIN: {Role.ORG_ADMIN, Role.PRINCIPAL, Role.SCHOOL_ADMIN},
    Role.PRINCIPAL: {Role.PRINCIPAL, Role.SCHOOL_ADMIN, Role.TEACHER},
    Role.SCHOOL_ADMIN: {Role.TEACHER},
}


def can_manage(actor: User, role: Role) -> bool:
    return role in MANAGEABLE.get(actor.role, set())


async def get_managed_user(db: AsyncSession, actor: User, user_id: uuid.UUID) -> User:
    """The account, if it is inside the actor's own organization or school. Otherwise 404."""
    target = await db.get(User, user_id)
    if target is not None:
        if actor.role == Role.SUPERSUDO and target.role == Role.ORG_ADMIN:
            return target
        if actor.role == Role.ORG_ADMIN and actor.organization_id:
            if target.role == Role.ORG_ADMIN and target.organization_id == actor.organization_id:
                return target
            if target.role in (Role.PRINCIPAL, Role.SCHOOL_ADMIN) and target.school_id:
                school = await db.get(School, target.school_id)
                if school and school.board_id == actor.organization_id:
                    return target
        if actor.role in (Role.PRINCIPAL, Role.SCHOOL_ADMIN) and actor.school_id and target.school_id == actor.school_id:
            return target
    raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")


def password_link(user: User) -> PasswordLink:
    """A single-use link. Making a new one, or using it, invalidates every earlier link and session.

    The token sits after the '#', which browsers never send to a server, so it cannot end up in access logs.
    """
    user.token_version = (user.token_version or 0) + 1
    ttl = INVITE_TTL if user.last_login_at is None else RESET_TTL
    token = create_token(str(user.id), "set_password", ttl, {"ver": user.token_version})
    return PasswordLink(url=f"{get_settings().portal_url('set-password')}#token={token}", expires_at=utcnow() + ttl)


async def create_account(
    db: AsyncSession, *, email: str, full_name: str, role: Role, school_id: uuid.UUID | None = None,
    organization_id: uuid.UUID | None = None, password: str | None = None,
) -> tuple[User, PasswordLink | None]:
    email = email.strip().lower()
    if (await db.execute(select(User.id).where(func.lower(User.email) == email))).first():
        raise HTTPException(status.HTTP_409_CONFLICT, f"{email} already has an account")
    user = User(
        email=email, full_name=full_name.strip(), role=role, school_id=school_id, organization_id=organization_id,
        # Without a password the account cannot be used until the person opens their link.
        password_hash=hash_password(password or secrets.token_urlsafe(48)), token_version=0,
    )
    db.add(user)
    await db.flush()
    link = None if password else password_link(user)
    await db.flush()
    return user, link
