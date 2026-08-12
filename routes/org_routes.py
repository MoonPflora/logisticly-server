# routes/org_routes.py
from fastapi import APIRouter, Depends, HTTPException, Body
from typing import List
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel
from datetime import datetime
import logging
from db import async_session
from db.org_crud import (
    create_org, get_org_by_id, list_user_orgs, update_org, delete_org,
    get_org_members, change_user_role, remove_user_from_org, get_user_role_in_org,
    get_org_members_with_users
)
from dependencies.security import (
    get_current_user, 
    org_permission_required,
    require_org_member,
    ROLE_PERMISSIONS
)
from models import OrgRole
from schemas import SuccessResponse, OrganizationResponse

router = APIRouter(prefix="/orgs", tags=["organizations"])

# ---------------------------
# Schemas
# ---------------------------
class OrgCreateRequest(BaseModel):
    name: str
    default_location: str

class OrgUpdateRequest(BaseModel):
    name: str | None = None
    default_location: str | None = None

class MemberResponse(BaseModel):
    user_id: int
    name: str
    phone_number: str
    email: str
    role: str
    joined_at: str

class UpdateRoleRequest(BaseModel):
    user_id: int
    new_role: OrgRole

# ---------------------------
# Organization Endpoints
# ---------------------------
@router.post("/create", response_model=OrganizationResponse)
async def api_create_org(
    data: OrgCreateRequest = Body(...),
    current_user: dict = Depends(get_current_user),  # Only auth required for org creation
    db: AsyncSession = Depends(async_session)
):
    """Create a new organization - User becomes owner automatically"""
    try:
        org = await create_org(db, current_user["user_id"], data.name, data.default_location)
        return OrganizationResponse(
            id=org.id,
            name=org.name,
            default_location=org.default_location,
            created_by=org.created_by,
            created_at=org.created_at,
            updated_at=org.updated_at
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to create organization: {str(e)}")

@router.get("/", response_model=List[OrganizationResponse])
async def api_list_user_orgs(
    current_user: dict = Depends(get_current_user),  # Only auth required
    db: AsyncSession = Depends(async_session)
):
    """List all organizations the user belongs to - Requires authentication"""
    try:
        orgs = await list_user_orgs(db, current_user["user_id"])
        return [
            OrganizationResponse(
                id=org.id,
                name=org.name,
                default_location=org.default_location,
                created_by=org.created_by,
                created_at=org.created_at,
                updated_at=org.updated_at
            ) for org in orgs
        ]
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch organizations: {str(e)}")

@router.get("/{org_id}", response_model=OrganizationResponse)
async def api_get_org(
    org_id: int,
    current_user: dict = Depends(require_org_member),  # Requires org membership
    db: AsyncSession = Depends(async_session)
):
    """Get organization details - Requires org membership"""
    try:
        org = await get_org_by_id(db, org_id)
        if not org:
            raise HTTPException(status_code=404, detail="Organization not found")
        
        return OrganizationResponse(
            id=org.id,
            name=org.name,
            default_location=org.default_location,
            created_by=org.created_by,
            created_at=org.created_at,
            updated_at=org.updated_at
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch organization: {str(e)}")

@router.put("/{org_id}", response_model=OrganizationResponse)
async def api_update_org(
    org_id: int,
    data: OrgUpdateRequest = Body(...),
    current_user: dict = Depends(org_permission_required("update_users")),  # Requires update_users permission
    db: AsyncSession = Depends(async_session)
):
    """Update organization details - Requires update_users permission"""
    try:
        org = await update_org(db, org_id, current_user["user_id"], data.name, data.default_location)
        return OrganizationResponse(
            id=org.id,
            name=org.name,
            default_location=org.default_location,
            created_by=org.created_by,
            created_at=org.created_at,
            updated_at=org.updated_at
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to update organization: {str(e)}")

@router.delete("/{org_id}", response_model=SuccessResponse)
async def api_delete_org(
    org_id: int,
    current_user: dict = Depends(org_permission_required("delete_employee")),  # ✅ FIXED: Stronger permission
    db: AsyncSession = Depends(async_session)
):
    """Delete an organization - Requires delete_employee permission"""
    try:
        # ✅ ADDED: Verify user is owner before deletion
        user_role = await get_user_role_in_org(db, current_user["user_id"], org_id)
        if user_role != OrgRole.owner:
            raise HTTPException(status_code=403, detail="Only organization owners can delete the organization")
        
        result = await delete_org(db, org_id, current_user["user_id"])
        return SuccessResponse(
            message="Organization deleted successfully",
            data={"org_id": org_id, "deleted_by": current_user["user_id"]}
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to delete organization: {str(e)}")

# ---------------------------
# Organization Members Management
# ---------------------------
@router.get("/{org_id}/members", response_model=List[MemberResponse])
async def api_list_org_members(
    org_id: int,
    current_user: dict = Depends(org_permission_required("read_all_users")),
    db: AsyncSession = Depends(async_session)
):
    """Get all members of an organization - Requires read_all_users permission"""
    try:
        # Use the enhanced function that includes user details
        members_with_users = await get_org_members_with_users(db, org_id)
        
        # ✅ FIXED: Safe tuple unpacking with validation
        member_responses = []
        for item in members_with_users:
            if isinstance(item, tuple) and len(item) == 2:
                membership, user = item
                member_responses.append(MemberResponse(
                    user_id=membership.user_id,
                    name=user.name,
                    phone_number=user.phone_number,
                    email=user.email,
                    role=membership.role.value if hasattr(membership.role, 'value') else str(membership.role),
                    joined_at=membership.joined_at.isoformat()
                ))
            else:
                # Handle case where structure is different
                logging.warning(f"Unexpected member data structure: {type(item)}")
                continue
        
        return member_responses
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch organization members: {str(e)}")

@router.put("/{org_id}/members/role", response_model=SuccessResponse)
async def api_update_member_role(
    org_id: int,
    data: UpdateRoleRequest = Body(...),
    current_user: dict = Depends(org_permission_required("change_user_role")),  # Requires change_user_role permission
    db: AsyncSession = Depends(async_session)
):
    """Update a member's role in the organization - Requires change_user_role permission"""
    try:
        # ✅ ADDED: Prevent removing last owner
        if data.new_role != OrgRole.owner:
            current_owners = await get_org_members(db, org_id)
            owner_count = sum(1 for member in current_owners if member.role == OrgRole.owner)
            target_user_role = await get_user_role_in_org(db, data.user_id, org_id)
            
            if target_user_role == OrgRole.owner and owner_count <= 1:
                raise HTTPException(
                    status_code=400, 
                    detail="Cannot remove the last owner from the organization. Assign another owner first."
                )
        
        updated_member = await change_user_role(
            db, org_id, data.user_id, data.new_role, current_user["user_id"]
        )
        
        return SuccessResponse(
            message=f"Role updated to {data.new_role.value}",
            data={
                "user_id": data.user_id,
                "new_role": data.new_role.value,
                "updated_by": current_user["user_id"]
            }
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to update role: {str(e)}")

@router.delete("/{org_id}/members/{user_id}", response_model=SuccessResponse)
async def api_remove_member(
    org_id: int,
    user_id: int,
    current_user: dict = Depends(org_permission_required("delete_employee")),  # Requires delete_employee permission
    db: AsyncSession = Depends(async_session)
):
    """Remove a member from the organization - Requires delete_employee permission"""
    try:
        # Prevent self-removal
        if user_id == current_user["user_id"]:
            raise HTTPException(status_code=400, detail="Cannot remove yourself from organization")
        
        # ✅ ADDED: Prevent removing last owner
        target_user_role = await get_user_role_in_org(db, user_id, org_id)
        if target_user_role == OrgRole.owner:
            current_owners = await get_org_members(db, org_id)
            owner_count = sum(1 for member in current_owners if member.role == OrgRole.owner)
            if owner_count <= 1:
                raise HTTPException(
                    status_code=400, 
                    detail="Cannot remove the last owner from the organization. Transfer ownership first."
                )
        
        success = await remove_user_from_org(db, org_id, user_id, current_user["user_id"])
        if success:
            return SuccessResponse(
                message="Member removed successfully",
                data={
                    "user_id": user_id,
                    "removed_by": current_user["user_id"],
                    "org_id": org_id
                }
            )
        else:
            raise HTTPException(status_code=400, detail="Failed to remove member")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to remove member: {str(e)}")

@router.get("/{org_id}/my-role")
async def api_get_my_role(
    org_id: int,
    current_user: dict = Depends(require_org_member),  # Requires org membership
    db: AsyncSession = Depends(async_session)
):
    """Get current user's role in the organization - Requires org membership"""
    try:
        role = await get_user_role_in_org(db, current_user["user_id"], org_id)
        if not role:
            raise HTTPException(status_code=403, detail="Not a member of this organization")
        
        return {
            "user_id": current_user["user_id"],
            "org_id": org_id,
            "role": role.value
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch role: {str(e)}")

@router.get("/{org_id}/permissions")
async def api_get_my_permissions(
    org_id: int,
    current_user: dict = Depends(require_org_member),  # Requires org membership
    db: AsyncSession = Depends(async_session)
):
    """Get current user's permissions in the organization - Requires org membership"""
    try:
        role = await get_user_role_in_org(db, current_user["user_id"], org_id)
        if not role:
            raise HTTPException(status_code=403, detail="Not a member of this organization")
        
        permissions = ROLE_PERMISSIONS.get(role.value, [])
        
        return {
            "user_id": current_user["user_id"],
            "org_id": org_id,
            "role": role.value,
            "permissions": permissions
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch permissions: {str(e)}")

# ---------------------------
# Organization Statistics
# ---------------------------
@router.get("/{org_id}/stats")
async def api_get_org_stats(
    org_id: int,
    current_user: dict = Depends(org_permission_required("read_all_users")),  # Requires read_all_users permission
    db: AsyncSession = Depends(async_session)
):
    """Get basic organization statistics - Requires read_all_users permission"""
    try:
        members = await get_org_members(db, org_id)
        role_counts = {}
        
        for member in members:
            role_name = member.role.value if hasattr(member.role, 'value') else str(member.role)
            role_counts[role_name] = role_counts.get(role_name, 0) + 1
        
        return {
            "org_id": org_id,
            "total_members": len(members),
            "role_distribution": role_counts,
            "statistics_generated_at": datetime.utcnow().isoformat()
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch organization statistics: {str(e)}")

# ---------------------------
# Additional Organization Routes
# ---------------------------
@router.get("/{org_id}/members/{user_id}/role")
async def api_get_member_role(
    org_id: int,
    user_id: int,
    current_user: dict = Depends(org_permission_required("read_all_users")),  # Requires read_all_users permission
    db: AsyncSession = Depends(async_session)
):
    """Get a specific member's role in the organization - Requires read_all_users permission"""
    try:
        role = await get_user_role_in_org(db, user_id, org_id)
        if not role:
            raise HTTPException(status_code=404, detail="User not found in organization")
        
        return {
            "user_id": user_id,
            "org_id": org_id,
            "role": role.value
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch member role: {str(e)}")