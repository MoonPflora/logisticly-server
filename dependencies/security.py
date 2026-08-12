# dependencies/security.py
import os
import jwt
import logging
from fastapi import Header, HTTPException, status, Depends, Path
from typing import Dict, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from models import UserOrganization, OrgRole
from db import async_session

# ---------------------------
# JWT / Secret
# ---------------------------
SECRET_KEY = os.environ.get("JWT_SECRET")
if not SECRET_KEY:
    raise RuntimeError("JWT_SECRET environment variable must be set")

# ---------------------------
# Role-Permission Mapping
# ---------------------------
ROLE_PERMISSIONS = {
    "admin": [
        "read_all_users", "update_orders", "invite_employee", "delete_employee",
        "read_orders", "update_users", "read_employee_updates"
    ],
    "dispatcher": [
        "read_team_users", "update_orders", "invite_employee",
        "read_orders", "read_employee_updates"
    ],
    "operator": ["read_region_orders", "update_location"],
    "driver": ["update_location", "read_my_orders"],
    "owner": [
        "invite_employee", "delete_employee", "read_all_users", "update_orders",
        "read_orders", "update_users", "read_employee_updates", "change_user_role","create_product"
    ]
}

# ---------------------------
# JWT Decode
# ---------------------------
async def get_current_user(authorization: str = Header(...)) -> Dict:
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token")

    token = authorization.split(" ")[1]
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        return {
            "user_id": int(payload["sub"]),
            "firebase_uid": payload.get("uid"),
        }
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid or malformed token")

# ---------------------------
# General Permission Checker
# ---------------------------
def permission_required(permission: str):
    async def wrapper(
        user: Dict = Depends(get_current_user),
        db: AsyncSession = Depends(async_session)
    ):
        result = await db.execute(
            select(UserOrganization).where(UserOrganization.user_id == user["user_id"])
        )
        memberships = result.scalars().all()
        if not memberships:
            raise HTTPException(status_code=403, detail="Forbidden: no organization memberships")

        for membership in memberships:
            role = membership.role.value
            allowed_perms = ROLE_PERMISSIONS.get(role, [])
            if permission in allowed_perms:
                return user

        raise HTTPException(status_code=403, detail="Forbidden: insufficient role")
    return wrapper

# ---------------------------
# WebSocket Permission Helper
# ---------------------------
def ws_has_permission(user_roles: Dict[int, str], permission: str) -> bool:
    if not user_roles:
        return False
    for role in user_roles.values():
        if permission in ROLE_PERMISSIONS.get(role, []):
            return True
    return False

# ---------------------------
# Org Membership Validator
# ---------------------------
async def validate_user_org(user_id: int, org_id: int, db: Optional[AsyncSession] = None) -> bool:
    own_session = False
    if db is None:
        db = async_session()
        own_session = True

    try:
        result = await db.execute(
            select(UserOrganization).where(
                UserOrganization.user_id == user_id,
                UserOrganization.org_id == org_id
            )
        )
        membership = result.scalar_one_or_none()
        if not membership:
            raise HTTPException(status_code=403, detail="Access denied to this organization")
        return True
    finally:
        if own_session:
            await db.close()

# ---------------------------
# Org + Role Permission Checker
# ---------------------------
def org_permission_required(permission: str):
    """
    Validates both organization membership and permission.
    Usage: Depends(org_permission_required("invite_employee"))
    """
    async def wrapper(
        user: Dict = Depends(get_current_user),
        org_id: int = Path(...),
        db: AsyncSession = Depends(async_session)
    ):
        # Verify membership
        result = await db.execute(
            select(UserOrganization).where(
                UserOrganization.user_id == user["user_id"],
                UserOrganization.org_id == org_id
            )
        )
        membership = result.scalar_one_or_none()
        if not membership:
            raise HTTPException(status_code=403, detail="Forbidden: not a member")

        # Check role permission
        role = membership.role.value
        allowed_perms = ROLE_PERMISSIONS.get(role, [])
        if permission not in allowed_perms:
            raise HTTPException(
                status_code=403,
                detail=f"Forbidden: role '{role}' lacks '{permission}' permission"
            )
        return user
    return wrapper

# ---------------------------
# Get User Roles
# ---------------------------
async def get_user_roles(user_id: int, db: AsyncSession) -> Dict[int, str]:
    result = await db.execute(
        select(UserOrganization).where(UserOrganization.user_id == user_id)
    )
    memberships = result.scalars().all()
    return {m.org_id: m.role.value for m in memberships}

# ---------------------------
# Require Org Member
# ---------------------------
async def require_org_member(
    user: Dict = Depends(get_current_user),
    org_id: int = Path(...),
    db: AsyncSession = Depends(async_session)
):
    await validate_user_org(user["user_id"], org_id, db)
    return user
