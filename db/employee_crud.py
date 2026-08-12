from datetime import datetime
from typing import List, Dict, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete, and_, or_
from sqlalchemy.exc import IntegrityError
from models import User, UserOrganization, OrgRole, Invitation, Organization


async def create_invitation(
    db: AsyncSession,
    inviter_id: int,
    invitee_id: int,
    org_id: int,
    role: OrgRole = OrgRole.operator
) -> dict:
    result = await db.execute(
        select(UserOrganization).where(
            and_(
                UserOrganization.user_id == invitee_id,
                UserOrganization.org_id == org_id
            )
        )
    )
    existing_membership = result.scalar_one_or_none()
    if existing_membership:
        raise ValueError("User is already in this organization")

    result = await db.execute(
        select(Invitation).where(
            and_(
                Invitation.invitee_id == invitee_id,
                Invitation.org_id == org_id,
                Invitation.status == "pending"
            )
        )
    )
    existing_invite = result.scalar_one_or_none()
    if existing_invite:
        raise ValueError("User already has a pending invitation")

    user_result = await db.execute(
        select(User.name, User.phone_number, User.email)
        .where(User.id == invitee_id)
    )
    user_data = user_result.first()
    
    org_result = await db.execute(
        select(Organization.name)
        .where(Organization.id == org_id)
    )
    org_data = org_result.first()

    invitation = Invitation(
        inviter_id=inviter_id,
        invitee_id=invitee_id,
        org_id=org_id,
        role=role
    )
    db.add(invitation)
    try:
        await db.commit()
        await db.refresh(invitation)
    except IntegrityError:
        await db.rollback()
        raise ValueError("Could not create invitation")

    return {
        "invitation_id": invitation.id,
        "status": invitation.status,
        "invitee_id": invitee_id,
        "invitee_name": user_data.name if user_data else "Unknown",
        "invitee_phone": user_data.phone_number if user_data else "Unknown",
        "invitee_email": user_data.email if user_data else "Unknown",
        "org_id": org_id,
        "org_name": org_data.name if org_data else "Unknown Organization",
        "role": role.value,
        "created_at": invitation.created_at
    }


async def accept_invitation(db: AsyncSession, invitation_id: int, user_id: int) -> dict:
    result = await db.execute(
        select(Invitation, Organization, User)
        .join(Organization, Invitation.org_id == Organization.id)
        .join(User, Invitation.inviter_id == User.id)
        .where(Invitation.id == invitation_id)
    )
    invitation_data = result.first()
    
    if not invitation_data:
        raise ValueError("Invalid invitation")
    
    invitation, organization, inviter = invitation_data
    
    if invitation.invitee_id != user_id:
        raise ValueError("Invalid invitation")
    if invitation.status != "pending":
        raise ValueError("Invitation already responded")

    user_result = await db.execute(
        select(User.name, User.phone_number, User.email)
        .where(User.id == user_id)
    )
    user_data = user_result.first()

    invitation.status = "accepted"
    invitation.responded_at = datetime.utcnow()
    db.add(invitation)

    membership = UserOrganization(
        user_id=user_id,
        org_id=invitation.org_id,
        role=invitation.role
    )
    db.add(membership)
    
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise ValueError("User is already in this organization")
    
    return {
        "invitation_id": invitation.id, 
        "status": invitation.status,
        "user_id": user_id,
        "user_name": user_data.name if user_data else "Unknown",
        "org_id": invitation.org_id,
        "org_name": organization.name,
        "role": invitation.role.value,
        "inviter_name": inviter.name,
        "accepted_at": invitation.responded_at.isoformat()
    }


async def decline_invitation(db: AsyncSession, invitation_id: int, user_id: int) -> dict:
    result = await db.execute(
        select(Invitation, Organization, User)
        .join(Organization, Invitation.org_id == Organization.id)
        .join(User, Invitation.inviter_id == User.id)
        .where(Invitation.id == invitation_id)
    )
    invitation_data = result.first()
    
    if not invitation_data:
        raise ValueError("Invalid invitation")
    
    invitation, organization, inviter = invitation_data
    
    if invitation.invitee_id != user_id:
        raise ValueError("Invalid invitation")
    if invitation.status != "pending":
        raise ValueError("Invitation already responded")

    user_result = await db.execute(
        select(User.name, User.phone_number)
        .where(User.id == user_id)
    )
    user_data = user_result.first()

    invitation.status = "declined"
    invitation.responded_at = datetime.utcnow()
    db.add(invitation)
    await db.commit()
    
    return {
        "invitation_id": invitation.id, 
        "status": invitation.status,
        "user_id": user_id,
        "user_name": user_data.name if user_data else "Unknown",
        "org_id": invitation.org_id,
        "org_name": organization.name,
        "declined_at": invitation.responded_at.isoformat()
    }


async def remove_employee(db: AsyncSession, org_id: int, user_id: int, remover_id: int) -> dict:
    if user_id == remover_id:
        raise ValueError("Cannot remove yourself from organization")

    result = await db.execute(
        select(UserOrganization, User, Organization)
        .join(User, UserOrganization.user_id == User.id)
        .join(Organization, UserOrganization.org_id == Organization.id)
        .where(
            and_(
                UserOrganization.org_id == org_id,
                UserOrganization.user_id == user_id
            )
        )
    )
    emp_data = result.first()
    
    if not emp_data:
        raise ValueError("Employee not found in organization")
    
    membership, user, organization = emp_data

    remover_result = await db.execute(
        select(User.name, User.phone_number)
        .where(User.id == remover_id)
    )
    remover_data = remover_result.first()

    await db.delete(membership)
    await db.commit()
    
    return {
        "status": "removed", 
        "user_id": user_id,
        "user_name": user.name,
        "user_phone": user.phone_number,
        "org_id": org_id,
        "org_name": organization.name,
        "removed_by": remover_id,
        "removed_by_name": remover_data.name if remover_data else "Unknown",
        "removed_at": datetime.utcnow().isoformat()
    }


async def list_pending_invitations(db: AsyncSession, user_id: int) -> List[Dict]:
    result = await db.execute(
        select(Invitation, Organization, User)
        .join(Organization, Invitation.org_id == Organization.id)
        .join(User, Invitation.inviter_id == User.id)
        .where(
            and_(
                Invitation.invitee_id == user_id,
                Invitation.status == "pending"
            )
        )
        .order_by(Invitation.created_at.desc())
    )
    invitations_data = result.all()
    
    return [
        {
            "invitation_id": inv.id,
            "org_id": inv.org_id,
            "org_name": org.name,
            "inviter_id": inv.inviter_id,
            "inviter_name": inviter.name,
            "inviter_phone": inviter.phone_number,
            "role": inv.role.value,
            "created_at": inv.created_at.isoformat()
        } for inv, org, inviter in invitations_data
    ]


async def get_organization_members(db: AsyncSession, org_id: int) -> List[Dict]:
    result = await db.execute(
        select(UserOrganization, User)
        .join(User, UserOrganization.user_id == User.id)
        .where(UserOrganization.org_id == org_id)
        .order_by(UserOrganization.joined_at.desc())
    )
    members_data = result.all()
    
    return [
        {
            "user_id": user.id,
            "name": user.name,
            "phone_number": user.phone_number,
            "email": user.email,
            "role": membership.role.value,
            "joined_at": membership.joined_at.isoformat()
        } for membership, user in members_data
    ]


async def check_organization_membership(db: AsyncSession, user_id: int, org_id: int) -> bool:
    result = await db.execute(
        select(UserOrganization).where(
            and_(
                UserOrganization.user_id == user_id,
                UserOrganization.org_id == org_id
            )
        )
    )
    return result.scalar_one_or_none() is not None


async def get_invitation_by_id(db: AsyncSession, invitation_id: int) -> Optional[Dict]:
    result = await db.execute(
        select(Invitation, Organization, User, User)
        .join(Organization, Invitation.org_id == Organization.id)
        .join(User, Invitation.inviter_id == User.id)
        .join(User, Invitation.invitee_id == User.id)
        .where(Invitation.id == invitation_id)
    )
    invitation_data = result.first()
    
    if not invitation_data:
        return None
    
    invitation, organization, inviter, invitee = invitation_data
    
    return {
        "invitation_id": invitation.id,
        "org_id": invitation.org_id,
        "org_name": organization.name,
        "inviter_id": invitation.inviter_id,
        "inviter_name": inviter.name,
        "inviter_phone": inviter.phone_number,
        "invitee_id": invitation.invitee_id,
        "invitee_name": invitee.name,
        "invitee_phone": invitee.phone_number,
        "role": invitation.role.value,
        "status": invitation.status,
        "created_at": invitation.created_at.isoformat(),
        "responded_at": invitation.responded_at.isoformat() if invitation.responded_at else None
    }