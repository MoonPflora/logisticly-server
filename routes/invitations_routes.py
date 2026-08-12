# routes/invitation_routes.py
from datetime import datetime
from typing import List
from fastapi import APIRouter, HTTPException, Depends, Body
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_
from sqlalchemy.exc import IntegrityError
import asyncio
from db import async_session
from models import User, Organization, Invitation, OrgRole, UserOrganization
from schemas import EmployeeResponse, SuccessResponse
from dependencies.security import get_current_user
from pydantic import BaseModel

router = APIRouter(prefix="/invitations", tags=["invitations"])

# ---------------------------
# Request/Response Schemas
# ---------------------------
class RespondInvitationRequest(BaseModel):
    invitation_id: int
    accept: bool

class InvitationResponse(BaseModel):
    invitation_id: int
    org_id: int
    org_name: str
    inviter_id: int
    role: OrgRole
    created_at: datetime

# ---------------------------
# WebSocket Notification Helpers
# ---------------------------
async def broadcast_invitation_accepted_standalone(invitation_id: int, user_id: int):
    """Broadcast invitation acceptance"""
    from websocket_server import broadcast_to_org_roles, broadcast_to_user
    
    async with async_session() as db:
        try:
            # Get invitation details
            result = await db.execute(
                select(Invitation, Organization, User)
                .join(Organization, Invitation.org_id == Organization.id)
                .join(User, Invitation.inviter_id == User.id)
                .where(Invitation.id == invitation_id)
            )
            invitation_data = result.first()
            
            if invitation_data:
                invitation, org, inviter = invitation_data
                
                # Get user who accepted
                user_result = await db.execute(
                    select(User).where(User.id == user_id)
                )
                user_obj = user_result.scalar_one_or_none()
                
                if user_obj:
                    notification_data = {
                        "invitation_id": invitation_id,
                        "org_id": org.id,
                        "org_name": org.name,
                        "inviter_id": inviter.id,
                        "inviter_name": inviter.name,
                        "accepted_by_id": user_id,
                        "accepted_by_name": user_obj.name,
                        "role": invitation.role.value,
                        "accepted_at": datetime.utcnow().isoformat()
                    }
                    
                    # Notify organization admins
                    await broadcast_to_org_roles(
                        org.id,
                        ["admin", "owner", "dispatcher"],
                        "invitation_accepted",
                        notification_data
                    )
                    
                    # Notify the inviter
                    await broadcast_to_user(
                        inviter.id,
                        "your_invitation_accepted", 
                        notification_data
                    )
                    
        except Exception as e:
            print(f"WebSocket broadcast error: {e}")

async def broadcast_invitation_declined_standalone(invitation_id: int, user_id: int):
    """Broadcast invitation decline"""
    from websocket_server import broadcast_to_user
    
    async with async_session() as db:
        try:
            # Get invitation details
            result = await db.execute(
                select(Invitation, User)
                .join(User, Invitation.inviter_id == User.id)
                .where(Invitation.id == invitation_id)
            )
            invitation_data = result.first()
            
            if invitation_data:
                invitation, inviter = invitation_data
                
                # Get user who declined
                user_result = await db.execute(
                    select(User).where(User.id == user_id)
                )
                user_obj = user_result.scalar_one_or_none()
                
                if user_obj:
                    notification_data = {
                        "invitation_id": invitation_id,
                        "org_id": invitation.org_id,
                        "declined_by_id": user_id,
                        "declined_by_name": user_obj.name,
                        "declined_at": datetime.utcnow().isoformat()
                    }
                    
                    # Notify the inviter
                    await broadcast_to_user(
                        inviter.id,
                        "your_invitation_declined",
                        notification_data
                    )
                    
        except Exception as e:
            print(f"WebSocket broadcast error: {e}")

# ---------------------------
# List Pending Invitations
# ---------------------------
@router.get("/my-pending", response_model=List[InvitationResponse])
async def list_my_pending_invitations(
    current_user: dict = Depends(get_current_user),  # ✅ FIXED: Dependency injection
    db: AsyncSession = Depends(async_session)        # ✅ FIXED: Consistent session
):
    """List current user's pending invitations"""
    try:
        result = await db.execute(
            select(Invitation, Organization)
            .join(Organization, Invitation.org_id == Organization.id)
            .where(
                and_(
                    Invitation.invitee_id == current_user["user_id"],
                    Invitation.status == "pending"
                )
            )
            .order_by(Invitation.created_at.desc())
        )
        invitations_data = result.all()
        
        invitations = []
        for inv, org in invitations_data:
            invitations.append(InvitationResponse(
                invitation_id=inv.id,
                org_id=org.id,
                org_name=org.name,
                inviter_id=inv.inviter_id,
                role=inv.role,
                created_at=inv.created_at
            ))
        return invitations
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch invitations: {str(e)}")

# ---------------------------
# Accept Invitation
# ---------------------------
@router.post("/accept", response_model=EmployeeResponse)
async def accept_invitation(
    data: RespondInvitationRequest = Body(...),
    current_user: dict = Depends(get_current_user),  # ✅ FIXED: Dependency injection
    db: AsyncSession = Depends(async_session)        # ✅ FIXED: Consistent session
):
    """Accept an invitation and join organization"""
    try:
        user_id = current_user["user_id"]
        
        # Find invitation
        result = await db.execute(
            select(Invitation).where(Invitation.id == data.invitation_id)
        )
        invitation = result.scalar_one_or_none()
        
        if not invitation:
            raise HTTPException(status_code=404, detail="Invitation not found")
        
        # ✅ ENHANCED: Validate invitation belongs to current user
        if invitation.invitee_id != user_id:
            raise HTTPException(status_code=403, detail="Not your invitation")
        
        if invitation.status != "pending":
            raise HTTPException(status_code=400, detail="Invitation already responded")

        # Check if user is already in this org
        result = await db.execute(
            select(UserOrganization).where(
                and_(
                    UserOrganization.user_id == user_id,
                    UserOrganization.org_id == invitation.org_id
                )
            )
        )
        existing_membership = result.scalar_one_or_none()
        
        if existing_membership:
            # User already in org - just update invitation status
            invitation.status = "accepted"
            invitation.responded_at = datetime.utcnow()
            db.add(invitation)
            await db.commit()
            
        else:
            # User is not in org - create new membership
            invitation.status = "accepted"
            invitation.responded_at = datetime.utcnow()
            db.add(invitation)

            # Add user to organization
            membership = UserOrganization(
                user_id=user_id,
                org_id=invitation.org_id,
                role=invitation.role,
                joined_at=datetime.utcnow()
            )
            db.add(membership)
            
            try:
                await db.commit()
                await db.refresh(membership)
            except IntegrityError as e:
                await db.rollback()
                raise HTTPException(status_code=400, detail="Failed to add user to organization")

        # ✅ ADDED: Broadcast notification
        asyncio.create_task(broadcast_invitation_accepted_standalone(data.invitation_id, user_id))

        # Return employee details
        result = await db.execute(select(User).where(User.id == user_id))
        user_obj = result.scalar_one_or_none()
        
        return EmployeeResponse(
            user_id=user_obj.id,
            name=user_obj.name,
            phone_number=user_obj.phone_number,
            email=user_obj.email,
            role=invitation.role.value,
            joined_at=datetime.utcnow().isoformat()
        )
        
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()  # ✅ ADDED: Consistent rollback
        raise HTTPException(status_code=500, detail=f"Failed to accept invitation: {str(e)}")

# ---------------------------
# Decline Invitation
# ---------------------------
@router.post("/decline", response_model=SuccessResponse)
async def decline_invitation(
    data: RespondInvitationRequest = Body(...),
    current_user: dict = Depends(get_current_user),  # ✅ FIXED: Dependency injection
    db: AsyncSession = Depends(async_session)        # ✅ FIXED: Consistent session
):
    """Decline an invitation"""
    try:
        user_id = current_user["user_id"]
        
        # Find invitation
        result = await db.execute(
            select(Invitation).where(Invitation.id == data.invitation_id)
        )
        invitation = result.scalar_one_or_none()
        
        if not invitation:
            raise HTTPException(status_code=404, detail="Invitation not found")
        
        # ✅ ENHANCED: Validate invitation belongs to current user
        if invitation.invitee_id != user_id:
            raise HTTPException(status_code=403, detail="Not your invitation")
        
        if invitation.status != "pending":
            raise HTTPException(status_code=400, detail="Invitation already responded")

        # Decline invitation
        invitation.status = "declined"
        invitation.responded_at = datetime.utcnow()
        db.add(invitation)
        await db.commit()
        
        # ✅ ADDED: Broadcast notification
        asyncio.create_task(broadcast_invitation_declined_standalone(data.invitation_id, user_id))
        
        return SuccessResponse(
            message="Invitation declined successfully",
            data={"invitation_id": data.invitation_id}
        )
        
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()  # ✅ ADDED: Consistent rollback
        raise HTTPException(status_code=500, detail=f"Failed to decline invitation: {str(e)}")

# ---------------------------
# Get Invitation Details
# ---------------------------
@router.get("/{invitation_id}", response_model=InvitationResponse)
async def get_invitation_details(
    invitation_id: int,
    current_user: dict = Depends(get_current_user),  # ✅ FIXED: Dependency injection
    db: AsyncSession = Depends(async_session)        # ✅ FIXED: Consistent session
):
    """Get details of a specific invitation"""
    try:
        user_id = current_user["user_id"]
        
        result = await db.execute(
            select(Invitation, Organization)
            .join(Organization, Invitation.org_id == Organization.id)
            .where(Invitation.id == invitation_id)
        )
        invitation_data = result.first()
        
        if not invitation_data:
            raise HTTPException(status_code=404, detail="Invitation not found")
        
        invitation, org = invitation_data
        
        # ✅ ENHANCED: User can only see invitations they sent or received
        if invitation.inviter_id != user_id and invitation.invitee_id != user_id:
            raise HTTPException(status_code=403, detail="Access denied")
        
        return InvitationResponse(
            invitation_id=invitation.id,
            org_id=org.id,
            org_name=org.name,
            inviter_id=invitation.inviter_id,
            role=invitation.role,
            created_at=invitation.created_at
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch invitation: {str(e)}")