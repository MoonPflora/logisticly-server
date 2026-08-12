from datetime import datetime
from typing import List, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete, and_
from sqlalchemy.exc import IntegrityError

from models import Organization, UserOrganization, OrgRole


# -----------------------------
# Organization CRUD
# -----------------------------

async def create_org(
    db: AsyncSession, 
    creator_id: int, 
    name: str, 
    default_location: str
) -> Organization:
    if not name or not default_location:
        raise ValueError("Name and default_location are required")

    org = Organization(
        name=name,
        default_location=default_location,
        created_by=creator_id
    )
    db.add(org)
    try:
        await db.commit()
        await db.refresh(org)
    except IntegrityError:
        await db.rollback()
        raise ValueError("Failed to create organization")

    membership = UserOrganization(
        user_id=creator_id,
        org_id=org.id,
        role="owner"
    )
    db.add(membership)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise ValueError("Failed to add creator as organization member")

    return org

async def get_org_by_id(db: AsyncSession, org_id: int) -> Optional[Organization]:
    result = await db.execute(select(Organization).where(Organization.id == org_id))
    return result.scalar_one_or_none()

async def list_user_orgs(db: AsyncSession, user_id: int) -> List[Organization]:
    result = await db.execute(
        select(Organization)
        .join(UserOrganization)
        .where(UserOrganization.user_id == user_id)
        .order_by(Organization.created_at.desc())
    )
    return result.scalars().all()

async def update_org(
    db: AsyncSession,
    org_id: int,
    user_id: int,
    name: Optional[str] = None,
    default_location: Optional[str] = None
) -> Organization:
    org = await get_org_by_id(db, org_id)
    if not org:
        raise ValueError("Organization not found")

    membership = await get_user_org_membership(db, user_id, org_id)
    if not membership or membership.role != "owner":
        raise PermissionError("Only owner can update organization")

    if name:
        org.name = name
    if default_location:
        org.default_location = default_location

    org.updated_at = datetime.utcnow()
    db.add(org)
    try:
        await db.commit()
        await db.refresh(org)
    except IntegrityError:
        await db.rollback()
        raise ValueError("Organization with this name already exists")

    return org

async def delete_org(db: AsyncSession, org_id: int, user_id: int) -> dict:
    org = await get_org_by_id(db, org_id)
    if not org:
        raise ValueError("Organization not found")

    membership = await get_user_org_membership(db, user_id, org_id)
    if not membership or membership.role != "owner":
        raise PermissionError("Only owner can delete organization")

    await db.execute(delete(Organization).where(Organization.id == org_id))
    await db.commit()

    return {"status": "deleted", "org_id": org_id}


# -----------------------------
# Organization Membership Utilities
# -----------------------------

async def get_user_org_membership(
    db: AsyncSession, 
    user_id: int, 
    org_id: int
) -> Optional[UserOrganization]:
    result = await db.execute(
        select(UserOrganization)
        .where(
            and_(
                UserOrganization.user_id == user_id,
                UserOrganization.org_id == org_id
            )
        )
    )
    return result.scalar_one_or_none()

async def get_user_role_in_org(
    db: AsyncSession, 
    user_id: int, 
    org_id: int
) -> Optional[OrgRole]:
    membership = await get_user_org_membership(db, user_id, org_id)
    if membership:
        return OrgRole(membership.role)
    return None

async def change_user_role(
    db: AsyncSession,
    org_id: int,
    target_user_id: int,
    new_role: OrgRole,
    requester_id: int
) -> Optional[UserOrganization]:
    requester_membership = await get_user_org_membership(db, requester_id, org_id)
    if not requester_membership or requester_membership.role != "owner":
        raise PermissionError("Only owner can change user roles")

    target_membership = await get_user_org_membership(db, target_user_id, org_id)
    if not target_membership:
        raise ValueError("User is not a member of this organization")

    target_membership.role = new_role.value
    target_membership.updated_at = datetime.utcnow()
    db.add(target_membership)
    
    try:
        await db.commit()
        await db.refresh(target_membership)
    except IntegrityError:
        await db.rollback()
        raise ValueError("Failed to update user role")
    
    return target_membership

async def get_org_members(
    db: AsyncSession, 
    org_id: int
) -> List[UserOrganization]:
    result = await db.execute(
        select(UserOrganization)
        .where(UserOrganization.org_id == org_id)
        .order_by(UserOrganization.joined_at.desc())
    )
    return result.scalars().all()

async def remove_user_from_org(
    db: AsyncSession,
    org_id: int,
    target_user_id: int,
    requester_id: int
) -> bool:
    requester_membership = await get_user_org_membership(db, requester_id, org_id)
    if not requester_membership or requester_membership.role != "owner":
        raise PermissionError("Only owner can remove users from organization")

    if target_user_id == requester_id:
        raise ValueError("Cannot remove yourself from organization")

    target_membership = await get_user_org_membership(db, target_user_id, org_id)
    if not target_membership:
        return False

    await db.execute(
        delete(UserOrganization).where(
            and_(
                UserOrganization.user_id == target_user_id,
                UserOrganization.org_id == org_id
            )
        )
    )
    await db.commit()
    return True

async def get_org_members_with_users(db: AsyncSession, org_id: int) -> List:
    from models import User
    result = await db.execute(
        select(UserOrganization, User)
        .join(User, UserOrganization.user_id == User.id)
        .where(UserOrganization.org_id == org_id)
        .order_by(UserOrganization.joined_at.desc())
    )
    return result.all()