"""Organizations (school boards), their locations, and the people who run them.

Used by the platform operator (every organization) and by organization admins (their own only). Nothing here returns
students, sign-ins, flags or medical information.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.audit import audit
from ..core.database import get_db
from ..core.deps import get_location, get_organization, require_fleet, require_org_access, require_supersudo
from ..models import CommandType, KioskDevice, OrganizationBoard, PairingStatus, Role, School, User
from ..schemas import (
    LocationCreate,
    LocationCreated,
    LocationDetail,
    LocationOut,
    LocationUpdate,
    OrganizationCreate,
    OrganizationCreated,
    OrganizationDelete,
    OrganizationOut,
    OrganizationUpdate,
    PersonCreate,
    SchoolDelete,
    UserCreated,
    UserOut,
)
from ..services.accounts import create_account, password_link
from ..services.directory import location_detail, location_views, organization_views
from ..services.erasure import cancel_subscriptions, confirm_deletion, erase_school
from ..services.fleet import emergency_of, is_online, queue_command
from ..services.timeutil import is_valid_timezone

router = APIRouter(prefix="/api/v1", tags=["organizations"])


def _is_operator(user: User) -> bool:
    return user.role == Role.SUPERSUDO


async def _view(db: AsyncSession, org: OrganizationBoard, user: User) -> OrganizationOut:
    return (await organization_views(db, [org], with_notes=_is_operator(user)))[0]


async def _name_taken(db: AsyncSession, name: str, but: uuid.UUID | None = None) -> bool:
    row = (await db.execute(select(OrganizationBoard.id).where(func.lower(OrganizationBoard.name) == name.lower()))).first()
    return row is not None and row[0] != but


# ------------------------------------------------------------------------------------------------ organizations
@router.get("/organizations", response_model=list[OrganizationOut])
async def list_organizations(user: User = Depends(require_org_access), db: AsyncSession = Depends(get_db)):
    stmt = select(OrganizationBoard).order_by(OrganizationBoard.name)
    if not _is_operator(user):
        stmt = stmt.where(OrganizationBoard.id == user.organization_id)
    return await organization_views(db, (await db.execute(stmt)).scalars().all(), with_notes=_is_operator(user))


@router.post("/organizations", response_model=OrganizationCreated, status_code=201)
async def create_organization(
    body: OrganizationCreate, request: Request, user: User = Depends(require_supersudo), db: AsyncSession = Depends(get_db)
):
    if bool(body.admin_name) != bool(body.admin_email):
        raise HTTPException(422, "Enter both a name and an email for the first administrator, or neither")
    name = body.name.strip()
    if await _name_taken(db, name):
        raise HTTPException(status.HTTP_409_CONFLICT, "An organization with this name already exists")
    org = OrganizationBoard(name=name, contact_name=body.contact_name, contact_email=body.contact_email,
                            contact_phone=body.contact_phone, notes=body.notes)
    db.add(org)
    await db.flush()
    link = None
    if body.admin_email:
        _, link = await create_account(db, email=body.admin_email, full_name=body.admin_name, role=Role.ORG_ADMIN,
                                       organization_id=org.id)
    await audit(db, "CREATE_ORGANIZATION", request=request, actor_user_id=user.id, target=f"organization:{org.id}",
                details={"name": org.name})
    await db.commit()
    return OrganizationCreated(**(await _view(db, org, user)).model_dump(), password_link=link)


@router.get("/organizations/{organization_id}", response_model=OrganizationOut)
async def read_organization(
    organization_id: uuid.UUID, user: User = Depends(require_org_access), db: AsyncSession = Depends(get_db)
):
    return await _view(db, await get_organization(db, user, organization_id), user)


@router.patch("/organizations/{organization_id}", response_model=OrganizationOut)
async def update_organization(
    organization_id: uuid.UUID, body: OrganizationUpdate, request: Request,
    user: User = Depends(require_org_access), db: AsyncSession = Depends(get_db),
):
    org = await get_organization(db, user, organization_id)
    data = body.model_dump(exclude_unset=True)
    if not _is_operator(user):
        data.pop("notes", None)  # the operator's private notes: neither shown to nor changed by the organization
    if "name" in data:
        data["name"] = (data["name"] or "").strip()
        if not data["name"]:
            raise HTTPException(422, "The organization needs a name")
        if await _name_taken(db, data["name"], but=org.id):
            raise HTTPException(status.HTTP_409_CONFLICT, "An organization with this name already exists")
    if data.get("allowed_email_domains", 0) is None:
        data["allowed_email_domains"] = []
    for k, v in data.items():
        setattr(org, k, v)
    await audit(db, "UPDATE_ORGANIZATION", request=request, actor_user_id=user.id, target=f"organization:{org.id}",
                details={"name": org.name, "fields": sorted(data)})
    await db.commit()
    return await _view(db, org, user)


@router.delete("/organizations/{organization_id}", status_code=204)
async def delete_organization(
    organization_id: uuid.UUID, body: OrganizationDelete, request: Request,
    user: User = Depends(require_supersudo), db: AsyncSession = Depends(get_db),
):
    """Deletes the organization with all of its locations. Payment history is kept."""
    org = await get_organization(db, user, organization_id)
    confirm_deletion(user, body.confirm_name, org.name, body.password, "organization name")
    schools = (await db.execute(select(School).where(School.board_id == org.id))).scalars().all()
    await cancel_subscriptions(schools)
    totals: dict[str, int] = {}
    for school in schools:
        for label, n in (await erase_school(db, school)).items():
            totals[label] = totals.get(label, 0) + n
    name = org.name
    await db.delete(org)
    await audit(db, "DELETE_ORGANIZATION", request=request, actor_user_id=user.id, target=f"organization:{organization_id}",
                details={"name": name, "locations": [s.name for s in schools], **totals})
    await db.commit()


@router.get("/organizations/{organization_id}/admins", response_model=list[UserOut])
async def list_organization_admins(
    organization_id: uuid.UUID, user: User = Depends(require_org_access), db: AsyncSession = Depends(get_db)
):
    org = await get_organization(db, user, organization_id)
    return (await db.execute(select(User).where(User.organization_id == org.id, User.role == Role.ORG_ADMIN)
                             .order_by(User.full_name))).scalars().all()


@router.post("/organizations/{organization_id}/admins", response_model=UserCreated, status_code=201)
async def add_organization_admin(
    organization_id: uuid.UUID, body: PersonCreate, request: Request,
    user: User = Depends(require_org_access), db: AsyncSession = Depends(get_db),
):
    org = await get_organization(db, user, organization_id)
    new, link = await create_account(db, email=body.email, full_name=body.full_name, role=Role.ORG_ADMIN, organization_id=org.id)
    await audit(db, "CREATE_USER", request=request, actor_user_id=user.id, target=f"user:{new.id}",
                details={"role": Role.ORG_ADMIN.value, "organization": org.name})
    await db.commit()
    return UserCreated(**UserOut.model_validate(new).model_dump(), password_link=link)


# ---------------------------------------------------------------------------------------------------- locations
@router.get("/locations", response_model=list[LocationOut])
async def list_locations(
    organization_id: uuid.UUID | None = None, q: str | None = Query(default=None, max_length=100),
    user: User = Depends(require_org_access), db: AsyncSession = Depends(get_db),
):
    if organization_id is not None:
        await get_organization(db, user, organization_id)
    elif not _is_operator(user):
        organization_id = user.organization_id
    stmt = select(School).order_by(School.name)
    if organization_id is not None or not _is_operator(user):
        stmt = stmt.where(School.board_id == organization_id)
    if q and q.strip():
        stmt = stmt.where(func.lower(School.name).contains(q.strip().lower(), autoescape=True))
    return await location_views(db, (await db.execute(stmt)).scalars().all())


@router.post("/organizations/{organization_id}/locations", response_model=LocationCreated, status_code=201)
async def create_location(
    organization_id: uuid.UUID, body: LocationCreate, request: Request,
    user: User = Depends(require_org_access), db: AsyncSession = Depends(get_db),
):
    """Adds a school. It has 7 days to subscribe before its kiosks become unavailable."""
    org = await get_organization(db, user, organization_id)
    if not is_valid_timezone(body.timezone):
        raise HTTPException(422, "Unknown timezone")
    if bool(body.principal_name) != bool(body.principal_email):
        raise HTTPException(422, "Enter both a name and an email for the principal, or neither")
    school = School(name=body.name.strip(), address=body.address, timezone=body.timezone, board_id=org.id)
    db.add(school)
    await db.flush()
    link = None
    if body.principal_email:
        _, link = await create_account(db, email=body.principal_email, full_name=body.principal_name, role=Role.PRINCIPAL,
                                       school_id=school.id)
    await audit(db, "CREATE_LOCATION", request=request, actor_user_id=user.id, target=f"school:{school.id}",
                details={"name": school.name, "organization": org.name})
    await db.commit()
    return LocationCreated(**(await location_views(db, [school]))[0].model_dump(), password_link=link)


@router.get("/locations/{school_id}", response_model=LocationDetail)
async def read_location(school_id: uuid.UUID, user: User = Depends(require_fleet), db: AsyncSession = Depends(get_db)):
    return await location_detail(db, await get_location(db, user, school_id))


@router.patch("/locations/{school_id}", response_model=LocationOut)
async def update_location(
    school_id: uuid.UUID, body: LocationUpdate, request: Request,
    user: User = Depends(require_org_access), db: AsyncSession = Depends(get_db),
):
    school = await get_location(db, user, school_id)
    data = body.model_dump(exclude_unset=True)
    if "timezone" in data and not is_valid_timezone(data["timezone"] or ""):
        raise HTTPException(422, "Unknown timezone")
    if "name" in data and not (data["name"] or "").strip():
        raise HTTPException(422, "The location needs a name")
    new_org = data.pop("organization_id", None)
    if new_org and new_org != school.board_id:
        if not _is_operator(user):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only EduSafe can move a location to another organization")
        school.board_id = (await get_organization(db, user, new_org)).id
        data["organization_id"] = str(new_org)
    for k in ("name", "address", "timezone"):
        if k in data:
            setattr(school, k, data[k].strip() if isinstance(data[k], str) else data[k])
    await audit(db, "UPDATE_LOCATION", request=request, actor_user_id=user.id, school_id=school.id,
                target=f"school:{school.id}", details={"fields": sorted(data)})
    await db.commit()
    return (await location_views(db, [school]))[0]


@router.delete("/locations/{school_id}", status_code=204)
async def delete_location(
    school_id: uuid.UUID, body: SchoolDelete, request: Request,
    user: User = Depends(require_org_access), db: AsyncSession = Depends(get_db),
):
    """Deletes a school and everything in it. Its subscription is cancelled first; payment history is kept."""
    school = await get_location(db, user, school_id)
    confirm_deletion(user, body.confirm_school_name, school.name, body.password, "school name")
    await cancel_subscriptions([school])
    name = school.name
    counts = await erase_school(db, school)
    await audit(db, "DELETE_SCHOOL", request=request, actor_user_id=user.id, target=f"school:{school_id}",
                details={"school_name": name, **counts})
    await db.commit()


# ------------------------------------------------------------------------------------ people who run a location
@router.get("/locations/{school_id}/admins", response_model=list[UserOut])
async def list_location_admins(
    school_id: uuid.UUID, user: User = Depends(require_org_access), db: AsyncSession = Depends(get_db)
):
    school = await get_location(db, user, school_id)
    if _is_operator(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "The platform operator does not see a school's staff")
    return (await db.execute(select(User).where(User.school_id == school.id, User.role.in_((Role.PRINCIPAL, Role.SCHOOL_ADMIN)))
                             .order_by(User.role, User.full_name))).scalars().all()


@router.post("/locations/{school_id}/admins", response_model=UserCreated, status_code=201)
async def add_location_admin(
    school_id: uuid.UUID, body: PersonCreate, request: Request,
    user: User = Depends(require_org_access), db: AsyncSession = Depends(get_db),
):
    """Adds a principal or school administrator. For someone who already runs this school, returns a new password link:
    this is how a locked-out principal gets back in. The school sees it in its own audit log."""
    school = await get_location(db, user, school_id)
    role = body.role or Role.PRINCIPAL
    if role not in (Role.PRINCIPAL, Role.SCHOOL_ADMIN):
        raise HTTPException(422, "Choose principal or school administrator")
    existing = (await db.execute(select(User).where(func.lower(User.email) == body.email))).scalar_one_or_none()
    if existing and existing.school_id == school.id and existing.role in (Role.PRINCIPAL, Role.SCHOOL_ADMIN) and existing.is_active:
        person, link = existing, password_link(existing)
        await audit(db, "PASSWORD_LINK_CREATED", request=request, actor_user_id=user.id, school_id=school.id, target=f"user:{existing.id}")
    else:
        person, link = await create_account(db, email=body.email, full_name=body.full_name, role=role, school_id=school.id)
        await audit(db, "CREATE_USER", request=request, actor_user_id=user.id, school_id=school.id, target=f"user:{person.id}",
                    details={"role": role.value})
    await db.commit()
    return UserCreated(**UserOut.model_validate(person).model_dump(), password_link=link)


# -------------------------------------------------------------------------------------- whole-location commands
@router.post("/locations/{school_id}/restart-kiosks")
async def restart_all_kiosks(
    school_id: uuid.UUID, request: Request, user: User = Depends(require_fleet), db: AsyncSession = Depends(get_db)
):
    """Restarts every online kiosk of a location. Reset and removal are deliberately one at a time."""
    school = await get_location(db, user, school_id)
    if emergency_of(school) != "NONE":
        raise HTTPException(status.HTTP_409_CONFLICT, f"{school.name} has an active emergency. Kiosks cannot be restarted until it ends")
    devices = (await db.execute(select(KioskDevice).where(
        KioskDevice.school_id == school.id, KioskDevice.pairing_status == PairingStatus.paired))).scalars().all()
    queued = 0
    for d in devices:
        if is_online(d) and CommandType.RESTART.value in (d.capabilities or []):
            await queue_command(db, d, school, CommandType.RESTART, user)
            queued += 1
    if queued:
        await audit(db, "KIOSK_COMMAND", request=request, actor_user_id=user.id, school_id=school.id,
                    target=f"school:{school.id}", details={"command": "RESTART", "kiosks": queued})
    await db.commit()
    return {"queued": queued, "skipped": len(devices) - queued}
