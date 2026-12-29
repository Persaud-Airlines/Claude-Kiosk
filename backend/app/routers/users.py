"""Staff accounts and the school's audit log."""
from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.audit import audit
from ..core.database import get_db
from ..core.deps import require_admin, require_fleet, resolve_school_id
from ..core.security import hash_password, validate_password_strength
from ..models import SecurityAuditLog, User
from ..schemas import AuditOut, PasswordLink, UserCreate, UserCreated, UserOut, UserUpdate
from ..services.accounts import can_manage, create_account, get_managed_user, password_link
from ..services.audit_view import audit_out, keep_actor_name

router = APIRouter(prefix="/api/v1", tags=["users"])


@router.get("/users", response_model=list[UserOut])
async def list_users(
    school_id: uuid.UUID | None = None, user: User = Depends(require_admin), db: AsyncSession = Depends(get_db)
):
    sid = resolve_school_id(user, school_id)
    return (await db.execute(select(User).where(User.school_id == sid).order_by(User.role, User.full_name))).scalars().all()


@router.post("/users", response_model=UserCreated, status_code=201)
async def create_user(body: UserCreate, request: Request, user: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    """Adds school staff. Without a password, the response holds a one-time link for the person to choose their own."""
    if not can_manage(user, body.role):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot create accounts with this role")
    school_id = resolve_school_id(user, body.school_id)
    if body.password and (err := validate_password_strength(body.password)):
        raise HTTPException(422, err)
    new, link = await create_account(db, email=body.email, full_name=body.full_name, role=body.role, school_id=school_id,
                                     password=body.password)
    await audit(db, "CREATE_USER", request=request, actor_user_id=user.id, school_id=school_id,
                target=f"user:{new.id}", details={"role": body.role.value})
    await db.commit()
    return UserCreated(**UserOut.model_validate(new).model_dump(), password_link=link)


@router.patch("/users/{user_id}", response_model=UserOut)
async def update_user(
    user_id: uuid.UUID, body: UserUpdate, request: Request, user: User = Depends(require_fleet), db: AsyncSession = Depends(get_db)
):
    target = await get_managed_user(db, user, user_id)
    if not can_manage(user, target.role) and target.id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot change this account")
    data = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    role_changed = "role" in data and data["role"] != target.role
    if role_changed and (not can_manage(user, data["role"]) or (data["role"].value == "ORG_ADMIN") != (target.role.value == "ORG_ADMIN")):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Cannot assign that role")
    if target.id == user.id and (data.get("is_active") is False or role_changed or data.get("reset_mfa")):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot do this to your own account")
    if pw := data.pop("password", None):
        if err := validate_password_strength(pw):
            raise HTTPException(422, err)
        target.password_hash = hash_password(pw)
    if reset_mfa := data.pop("reset_mfa", False):
        target.mfa_enabled = False
        target.mfa_secret = None
    if pw or reset_mfa or data.get("is_active") is False or role_changed:
        target.token_version += 1  # signs the person out everywhere
    for k, v in data.items():
        setattr(target, k, v)
    await audit(db, "UPDATE_USER", request=request, actor_user_id=user.id, school_id=target.school_id, target=f"user:{target.id}",
                details={"fields": sorted([*data, *(["password"] if pw else []), *(["two_factor_reset"] if reset_mfa else [])])})
    await db.commit()
    return target


@router.post("/users/{user_id}/password-link", response_model=PasswordLink)
async def new_password_link(
    user_id: uuid.UUID, request: Request, user: User = Depends(require_fleet), db: AsyncSession = Depends(get_db)
):
    """A one-time link for someone who forgot their password or lost their invitation. Earlier links stop working."""
    target = await get_managed_user(db, user, user_id)
    if not can_manage(user, target.role) or target.id == user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot create a link for this account")
    if not target.is_active:
        raise HTTPException(status.HTTP_409_CONFLICT, "Reactivate the account first")
    link = password_link(target)
    await audit(db, "PASSWORD_LINK_CREATED", request=request, actor_user_id=user.id, school_id=target.school_id, target=f"user:{target.id}")
    await db.commit()
    return link


@router.delete("/users/{user_id}", status_code=204)
async def delete_user(user_id: uuid.UUID, request: Request, user: User = Depends(require_fleet), db: AsyncSession = Depends(get_db)):
    """Deletes an account. What the person did stays in the audit log under their name."""
    target = await get_managed_user(db, user, user_id)
    if target.id == user.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot delete your own account")
    if not can_manage(user, target.role):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot delete this account")
    await audit(db, "DELETE_USER", request=request, actor_user_id=user.id, school_id=target.school_id, target=f"user:{target.id}",
                details={"name": target.full_name, "role": target.role.value})
    await keep_actor_name(db, target.full_name, user_id=target.id)
    await db.delete(target)
    await db.commit()


@router.get("/audit-logs", response_model=list[AuditOut])
async def audit_logs(
    school_id: uuid.UUID | None = None,
    action: str | None = Query(default=None, max_length=64),
    since: datetime | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
    user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(SecurityAuditLog).where(SecurityAuditLog.school_id == resolve_school_id(user, school_id))
    if action:
        stmt = stmt.where(SecurityAuditLog.action == action)
    if since:
        stmt = stmt.where(SecurityAuditLog.created_at >= since)
    return await audit_out(db, (await db.execute(stmt.order_by(SecurityAuditLog.created_at.desc()).limit(limit))).scalars().all())
