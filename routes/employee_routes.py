# routes/employee_routes.py
import asyncio
from datetime import datetime
from typing import List
from fastapi import APIRouter, HTTPException, Depends, Body
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_
from sqlalchemy.exc import IntegrityError

from db import async_session
from models import User, UserOrganization, OrgRole, EmployeeSalary, EmployeeSalaryAudit, Invitation
from schemas import EmployeeResponse, SuccessResponse
from dependencies.security import get_current_user, org_permission_required, require_org_member
from pydantic import BaseModel

router = APIRouter(prefix="/orgs/{org_id}/employees", tags=["employees"])

# ---------------------------
# Request Schemas
# ---------------------------
class UpdateEmployeeRoleRequest(BaseModel):
    user_id: int
    new_role: OrgRole

class CreateInvitationRequest(BaseModel):
    invitee_id: int
    role: OrgRole = OrgRole.operator

class RespondInvitationRequest(BaseModel):
    invitation_id: int
    response: str  # "accept" or "decline"

# ---------------------------
# WebSocket Notification Helpers
# ---------------------------
async def broadcast_employee_role_changed_standalone(org_id: int, user_id: int, old_role: str, new_role: str, updated_by: int):
    """Broadcast employee role change"""
    from websocket_server import broadcast_to_org_roles
    
    async with async_session() as db:
        try:
            # Get user details
            user_result = await db.execute(
                select(User.name, User.phone_number).where(User.id == user_id)
            )
            user_data = user_result.first()
            
            # Get updater details
            updater_result = await db.execute(
                select(User.name).where(User.id == updated_by)
            )
            updater_data = updater_result.first()
            
            notification_data = {
                "org_id": org_id,
                "user_id": user_id,
                "user_name": user_data.name if user_data else "Unknown",
                "user_phone": user_data.phone_number if user_data else "Unknown",
                "old_role": old_role,
                "new_role": new_role,
                "updated_by": updated_by,
                "updated_by_name": updater_data.name if updater_data else "Unknown",
                "updated_at": datetime.utcnow().isoformat()
            }
            
            await broadcast_to_org_roles(
                org_id,
                ["admin", "owner", "dispatcher"],
                "employee_role_updated",
                notification_data
            )
            
        except Exception as e:
            print(f"WebSocket broadcast error: {e}")

async def broadcast_employee_removed_standalone(org_id: int, user_id: int, removed_by: int):
    """Broadcast employee removal"""
    from websocket_server import broadcast_to_org_roles
    
    async with async_session() as db:
        try:
            # Get user details
            user_result = await db.execute(
                select(User.name, User.phone_number).where(User.id == user_id)
            )
            user_data = user_result.first()
            
            # Get remover details
            remover_result = await db.execute(
                select(User.name).where(User.id == removed_by)
            )
            remover_data = remover_result.first()
            
            notification_data = {
                "org_id": org_id,
                "user_id": user_id,
                "user_name": user_data.name if user_data else "Unknown",
                "user_phone": user_data.phone_number if user_data else "Unknown",
                "removed_by": removed_by,
                "removed_by_name": remover_data.name if remover_data else "Unknown",
                "removed_at": datetime.utcnow().isoformat()
            }
            
            await broadcast_to_org_roles(
                org_id,
                ["admin", "owner", "dispatcher"],
                "employee_removed",
                notification_data
            )
            
        except Exception as e:
            print(f"WebSocket broadcast error: {e}")

async def broadcast_invitation_sent_standalone(invitation_data: dict):
    """Broadcast invitation sent notification"""
    from websocket_server import broadcast_to_org_roles, broadcast_to_user
    
    try:
        # Notify organization admins/owners about new invitation
        await broadcast_to_org_roles(
            invitation_data["org_id"],
            ["admin", "owner"],
            "invitation_sent",
            {
                "invitation_id": invitation_data["invitation_id"],
                "invitee_id": invitation_data["invitee_id"],
                "invitee_name": invitation_data["invitee_name"],
                "invitee_phone": invitation_data.get("invitee_phone", "Unknown"),
                "invitee_email": invitation_data.get("invitee_email", "Unknown"),
                "role": invitation_data["role"],
                "inviter_id": invitation_data.get("inviter_id"),
                "created_at": invitation_data["created_at"]
            }
        )
        
        # Notify the invitee directly
        await broadcast_to_user(
            invitation_data["invitee_id"],
            "invitation_received",
            {
                "invitation_id": invitation_data["invitation_id"],
                "org_id": invitation_data["org_id"],
                "org_name": invitation_data["org_name"],
                "inviter_name": invitation_data.get("inviter_name", "Unknown"),
                "role": invitation_data["role"],
                "created_at": invitation_data["created_at"]
            }
        )
        
    except Exception as e:
        print(f"WebSocket broadcast error: {e}")

async def broadcast_invitation_accepted_standalone(invitation_data: dict):
    """Broadcast invitation accepted notification"""
    from websocket_server import broadcast_to_org_roles
    
    try:
        await broadcast_to_org_roles(
            invitation_data["org_id"],
            ["admin", "owner", "dispatcher"],
            "invitation_accepted",
            {
                "invitation_id": invitation_data["invitation_id"],
                "user_id": invitation_data["user_id"],
                "user_name": invitation_data["user_name"],
                "role": invitation_data["role"],
                "inviter_name": invitation_data.get("inviter_name", "Unknown"),
                "accepted_at": invitation_data["accepted_at"]
            }
        )
        
    except Exception as e:
        print(f"WebSocket broadcast error: {e}")

async def broadcast_invitation_declined_standalone(invitation_data: dict):
    """Broadcast invitation declined notification"""
    from websocket_server import broadcast_to_org_roles
    
    try:
        await broadcast_to_org_roles(
            invitation_data["org_id"],
            ["admin", "owner"],
            "invitation_declined",
            {
                "invitation_id": invitation_data["invitation_id"],
                "user_id": invitation_data["user_id"],
                "user_name": invitation_data["user_name"],
                "declined_at": invitation_data["declined_at"]
            }
        )
        
    except Exception as e:
        print(f"WebSocket broadcast error: {e}")

# ============================================================================
# INVITATION ROUTES
# ============================================================================

@router.post("/invitations", response_model=SuccessResponse)
async def create_invitation_endpoint(
    org_id: int,
    data: CreateInvitationRequest,
    current_user: dict = Depends(org_permission_required("invite_user")),
    db: AsyncSession = Depends(async_session)
):
    """Create an invitation to join organization - Requires invite_user permission"""
    try:
        from db.employee_crud import create_invitation
        
        # Check if target user exists
        user_result = await db.execute(
            select(User).where(User.id == data.invitee_id)
        )
        target_user = user_result.scalar_one_or_none()
        
        if not target_user:
            raise HTTPException(status_code=404, detail="Target user not found")
        
        # Check if trying to invite self
        if data.invitee_id == current_user["user_id"]:
            raise HTTPException(status_code=400, detail="Cannot invite yourself")
        
        # Create invitation using CRUD function
        invitation_data = await create_invitation(
            db=db,
            inviter_id=current_user["user_id"],
            invitee_id=data.invitee_id,
            org_id=org_id,
            role=data.role
        )
        
        # Add inviter info to data for notification
        invitation_data["inviter_id"] = current_user["user_id"]
        invitation_data["inviter_name"] = current_user.get("name", "Unknown")
        
        # Send WebSocket notification
        asyncio.create_task(broadcast_invitation_sent_standalone(invitation_data))
        
        return SuccessResponse(
            message="Invitation sent successfully",
            data=invitation_data
        )
        
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to create invitation: {str(e)}")

@router.post("/invitations/respond", response_model=SuccessResponse)
async def respond_to_invitation(
    org_id: int,
    data: RespondInvitationRequest,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(async_session)
):
    """Accept or decline an invitation"""
    try:
        if data.response.lower() == "accept":
            from db.employee_crud import accept_invitation
            invitation_data = await accept_invitation(
                db=db,
                invitation_id=data.invitation_id,
                user_id=current_user["user_id"]
            )
            
            # Send WebSocket notification
            asyncio.create_task(broadcast_invitation_accepted_standalone(invitation_data))
            
            message = "Invitation accepted successfully"
            
        elif data.response.lower() == "decline":
            from db.employee_crud import decline_invitation
            invitation_data = await decline_invitation(
                db=db,
                invitation_id=data.invitation_id,
                user_id=current_user["user_id"]
            )
            
            # Send WebSocket notification
            asyncio.create_task(broadcast_invitation_declined_standalone(invitation_data))
            
            message = "Invitation declined"
            
        else:
            raise HTTPException(status_code=400, detail="Response must be 'accept' or 'decline'")
        
        return SuccessResponse(
            message=message,
            data=invitation_data
        )
        
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to respond to invitation: {str(e)}")

@router.get("/invitations/pending", response_model=List[dict])
async def list_pending_invitations_endpoint(
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(async_session)
):
    """List all pending invitations for the current user"""
    try:
        from db.employee_crud import list_pending_invitations
        
        invitations = await list_pending_invitations(
            db=db,
            user_id=current_user["user_id"]
        )
        
        return invitations
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch pending invitations: {str(e)}")

@router.get("/invitations/{invitation_id}")
async def get_invitation_details(
    invitation_id: int,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(async_session)
):
    """Get details of a specific invitation"""
    try:
        from db.employee_crud import get_invitation_by_id
        
        invitation = await get_invitation_by_id(
            db=db,
            invitation_id=invitation_id
        )
        
        if not invitation:
            raise HTTPException(status_code=404, detail="Invitation not found")
        
        # Check if current user is allowed to view this invitation
        if (current_user["user_id"] not in [invitation["inviter_id"], invitation["invitee_id"]] and 
            not await check_organization_membership(db, current_user["user_id"], invitation["org_id"])):
            raise HTTPException(status_code=403, detail="Not authorized to view this invitation")
        
        return invitation
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch invitation details: {str(e)}")

@router.delete("/invitations/{invitation_id}", response_model=SuccessResponse)
async def cancel_invitation(
    org_id: int,
    invitation_id: int,
    current_user: dict = Depends(org_permission_required("invite_user")),
    db: AsyncSession = Depends(async_session)
):
    """Cancel a pending invitation - Requires invite_user permission"""
    try:
        # Get the invitation
        result = await db.execute(
            select(Invitation).where(
                and_(
                    Invitation.id == invitation_id,
                    Invitation.org_id == org_id
                )
            )
        )
        invitation = result.scalar_one_or_none()
        
        if not invitation:
            raise HTTPException(status_code=404, detail="Invitation not found")
        
        # Check if invitation is still pending
        if invitation.status != "pending":
            raise HTTPException(status_code=400, detail="Cannot cancel a responded invitation")
        
        # Check if current user is the inviter or has permission
        if invitation.inviter_id != current_user["user_id"]:
            # Verify permission to cancel others' invitations
            result = await db.execute(
                select(UserOrganization).where(
                    and_(
                        UserOrganization.user_id == current_user["user_id"],
                        UserOrganization.org_id == org_id,
                        UserOrganization.role.in_([OrgRole.owner, OrgRole.admin])
                    )
                )
            )
            if not result.scalar_one_or_none():
                raise HTTPException(status_code=403, detail="Not authorized to cancel this invitation")
        
        # Delete the invitation
        await db.delete(invitation)
        await db.commit()
        
        return SuccessResponse(
            message="Invitation cancelled successfully",
            data={
                "invitation_id": invitation_id,
                "cancelled_by": current_user["user_id"],
                "cancelled_at": datetime.utcnow().isoformat()
            }
        )
        
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to cancel invitation: {str(e)}")

@router.get("/invitations/org-pending", response_model=List[dict])
async def list_org_pending_invitations(
    org_id: int,
    current_user: dict = Depends(org_permission_required("invite_user")),
    db: AsyncSession = Depends(async_session)
):
    """List all pending invitations for an organization - Requires invite_user permission"""
    try:
        result = await db.execute(
            select(Invitation, User, User)
            .join(User, Invitation.invitee_id == User.id)
            .join(User, Invitation.inviter_id == User.id)
            .where(
                and_(
                    Invitation.org_id == org_id,
                    Invitation.status == "pending"
                )
            )
            .order_by(Invitation.created_at.desc())
        )
        invitations_data = result.all()
        
        return [
            {
                "invitation_id": inv.id,
                "invitee_id": inv.invitee_id,
                "invitee_name": invitee.name,
                "invitee_phone": invitee.phone_number,
                "invitee_email": invitee.email,
                "inviter_id": inv.inviter_id,
                "inviter_name": inviter.name,
                "role": inv.role.value,
                "created_at": inv.created_at.isoformat()
            } for inv, invitee, inviter in invitations_data
        ]
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch organization invitations: {str(e)}")

# ============================================================================
# EMPLOYEE MANAGEMENT ROUTES (Org-specific - requires org membership)
# ============================================================================

@router.get("/", response_model=List[EmployeeResponse])
async def list_organization_employees(
    org_id: int,
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """List all employees in the organization - Requires org membership"""
    try:
        # Import CRUD function
        from db.employee_crud import get_organization_members
        
        members = await get_organization_members(db, org_id)
        
        employees = []
        for member in members:
            employees.append(EmployeeResponse(
                user_id=member["user_id"],
                name=member["name"],
                phone_number=member["phone_number"],
                email=member["email"],
                role=member["role"],
                joined_at=member["joined_at"]
            ))
        return employees
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch employees: {str(e)}")

@router.put("/role", response_model=SuccessResponse)
async def update_employee_role_in_org(
    org_id: int,
    data: UpdateEmployeeRoleRequest = Body(...),
    current_user: dict = Depends(org_permission_required("change_user_role")),
    db: AsyncSession = Depends(async_session)
):
    """Update an employee's role in the organization - Requires change_user_role permission"""
    try:
        # Verify target user is in organization
        result = await db.execute(
            select(UserOrganization).where(
                and_(
                    UserOrganization.user_id == data.user_id,
                    UserOrganization.org_id == org_id
                )
            )
        )
        membership = result.scalar_one_or_none()
        
        if not membership:
            raise HTTPException(status_code=404, detail="Employee not found")
        
        # ✅ ADDED: Prevent self-role-change
        if data.user_id == current_user["user_id"]:
            raise HTTPException(
                status_code=400, 
                detail="Cannot change your own role"
            )
        
        # ✅ ADDED: Prevent changing owner role or removing last owner
        if membership.role == OrgRole.owner:
            # Count current owners
            owners_result = await db.execute(
                select(UserOrganization).where(
                    and_(
                        UserOrganization.org_id == org_id,
                        UserOrganization.role == OrgRole.owner
                    )
                )
            )
            owners = owners_result.scalars().all()
            
            if len(owners) <= 1 and data.new_role != OrgRole.owner:
                raise HTTPException(
                    status_code=400,
                    detail="Cannot change the last owner's role. Assign another owner first."
                )
        
        # Get user details for audit
        user_result = await db.execute(
            select(User.name, User.phone_number)
            .where(User.id == data.user_id)
        )
        user_data = user_result.first()
        
        # Store old role for audit
        old_role = membership.role
        
        # Update role
        membership.role = data.new_role
        membership.updated_at = datetime.utcnow()
        
        # Create salary audit entry if salary record exists
        salary_result = await db.execute(
            select(EmployeeSalary).where(
                and_(
                    EmployeeSalary.user_id == data.user_id,
                    EmployeeSalary.org_id == org_id
                )
            )
        )
        salary_record = salary_result.scalar_one_or_none()
        
        if salary_record:
            # Update salary record role
            salary_record.role = data.new_role
            salary_record.updated_by = current_user["user_id"]
            salary_record.updated_at = datetime.utcnow()
            
            # Create audit entry
            salary_audit = EmployeeSalaryAudit(
                org_id=org_id,
                employee_user_id=data.user_id,
                employee_name=user_data.name if user_data else "Unknown",
                employee_phone=user_data.phone_number if user_data else "Unknown",
                old_salary=salary_record.salary,
                new_salary=salary_record.salary,  # Salary unchanged, only role changed
                change_reason=f"Role changed from {old_role.value} to {data.new_role.value}",
                created_by=current_user["user_id"],
                created_at=datetime.utcnow()
            )
            db.add(salary_audit)
        
        await db.commit()
        
        # ✅ ENHANCED: Send WebSocket notification with background task
        asyncio.create_task(broadcast_employee_role_changed_standalone(
            org_id, data.user_id, old_role.value, data.new_role.value, current_user["user_id"]
        ))
        
        return SuccessResponse(
            message=f"Role updated to {data.new_role.value}",
            data={
                "user_id": data.user_id,
                "user_name": user_data.name if user_data else "Unknown",
                "old_role": old_role.value,
                "new_role": data.new_role.value
            }
        )
        
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to update role: {str(e)}")

@router.delete("/{user_id}", response_model=SuccessResponse)
async def remove_employee_from_org(
    org_id: int,
    user_id: int,
    current_user: dict = Depends(org_permission_required("delete_employee")),
    db: AsyncSession = Depends(async_session)
):
    """Remove an employee from the organization - Requires delete_employee permission"""
    try:
        # ✅ ADDED: Prevent self-removal
        if user_id == current_user["user_id"]:
            raise HTTPException(status_code=400, detail="Cannot remove yourself from organization")
        
        # ✅ ADDED: Prevent removing last owner
        target_membership_result = await db.execute(
            select(UserOrganization).where(
                and_(
                    UserOrganization.user_id == user_id,
                    UserOrganization.org_id == org_id
                )
            )
        )
        target_membership = target_membership_result.scalar_one_or_none()
        
        if not target_membership:
            raise HTTPException(status_code=404, detail="Employee not found")
        
        if target_membership.role == OrgRole.owner:
            # Count current owners
            owners_result = await db.execute(
                select(UserOrganization).where(
                    and_(
                        UserOrganization.org_id == org_id,
                        UserOrganization.role == OrgRole.owner
                    )
                )
            )
            owners = owners_result.scalars().all()
            
            if len(owners) <= 1:
                raise HTTPException(
                    status_code=400,
                    detail="Cannot remove the last owner from the organization. Transfer ownership first."
                )
        
        # Import CRUD function
        from db.employee_crud import remove_employee
        
        # Use CRUD function for removal
        removal_data = await remove_employee(
            db=db,
            org_id=org_id,
            user_id=user_id,
            remover_id=current_user["user_id"]
        )
        
        # ✅ ADDED: Send WebSocket notification
        asyncio.create_task(broadcast_employee_removed_standalone(
            org_id, user_id, current_user["user_id"]
        ))
        
        return SuccessResponse(
            message="Employee removed successfully",
            data={
                "user_id": user_id,
                "user_name": removal_data["user_name"],
                "removed_by": current_user["user_id"],
                "removed_at": removal_data["removed_at"]
            }
        )
        
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to remove employee: {str(e)}")

# ---------------------------
# ADDITIONAL EMPLOYEE ROUTES
# ---------------------------

@router.get("/{user_id}/details")
async def get_employee_details(
    org_id: int,
    user_id: int,
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get detailed information about an employee - Requires org membership"""
    try:
        # Verify employee is in organization
        membership_result = await db.execute(
            select(UserOrganization).where(
                and_(
                    UserOrganization.user_id == user_id,
                    UserOrganization.org_id == org_id
                )
            )
        )
        membership = membership_result.scalar_one_or_none()
        
        if not membership:
            raise HTTPException(status_code=404, detail="Employee not found")
        
        # Get user details
        user_result = await db.execute(
            select(User).where(User.id == user_id)
        )
        user = user_result.scalar_one_or_none()
        
        # Get salary information if exists
        salary_result = await db.execute(
            select(EmployeeSalary).where(
                and_(
                    EmployeeSalary.user_id == user_id,
                    EmployeeSalary.org_id == org_id,
                    EmployeeSalary.active == True
                )
            )
        )
        salary = salary_result.scalar_one_or_none()
        
        return {
            "user_id": user.id,
            "name": user.name,
            "phone_number": user.phone_number,
            "email": user.email,
            "role": membership.role.value,
            "joined_at": membership.joined_at.isoformat(),
            "salary": salary.salary if salary else None,
            "salary_active": salary.active if salary else False
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch employee details: {str(e)}")

# ---------------------------
# Helper Functions
# ---------------------------

async def check_organization_membership(db: AsyncSession, user_id: int, org_id: int) -> bool:
    """Check if a user is a member of an organization"""
    try:
        from db.employee_crud import check_organization_membership
        return await check_organization_membership(db, user_id, org_id)
    except Exception:
        return False