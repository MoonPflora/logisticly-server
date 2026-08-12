# routes/user_routes.py
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_
from typing import List, AsyncGenerator
from pydantic import BaseModel, EmailStr
from fastapi.responses import JSONResponse

from db import async_session
from models import User, UserOrganization, Organization
from dependencies.security import get_current_user
from auth import revoke_refresh_token, revoke_all_user_tokens
from functions.main import update_firebase_email, update_firebase_phone, update_firebase_password

router = APIRouter(prefix="/users", tags=["users"])

# ---------------------------
# Pydantic Schemas
# ---------------------------
class UserOrgInfo(BaseModel):
    org_id: int
    org_name: str
    role: str

class UserInfoResponse(BaseModel):
    user_id: int
    name: str
    email: str
    phone_number: str
    organizations: List[UserOrgInfo]

class LogoutRequest(BaseModel):
    refresh_token: str
    all_devices: bool = False

class UpdateUserRequest(BaseModel):
    name: str

class PasswordChangeRequest(BaseModel):
    new_password: str

class EmailChangeRequest(BaseModel):
    new_email: EmailStr

class PhoneChangeRequest(BaseModel):
    new_phone_number: str

# ---------------------------
# Dependencies
# ---------------------------
async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with async_session() as session:
        yield session

# ---------------------------
# Helper: fetch user orgs
# ---------------------------
async def get_user_orgs(user_id: int, db: AsyncSession) -> List[UserOrgInfo]:
    result = await db.execute(
        select(UserOrganization, Organization)
        .join(Organization, UserOrganization.org_id == Organization.id)
        .where(UserOrganization.user_id == user_id)
    )
    user_orgs_data = result.all()
    
    return [
        UserOrgInfo(
            org_id=org.id,
            org_name=org.name,
            role=membership.role
        )
        for membership, org in user_orgs_data
    ]

# ---------------------------
# Endpoints
# ---------------------------
@router.get("/me", response_model=UserInfoResponse)
async def get_me(
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(User).where(User.id == current_user["user_id"])
    )
    user = result.scalar_one_or_none()
    
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    orgs_data = await get_user_orgs(user.id, db)
    return UserInfoResponse(
        user_id=user.id,
        name=user.name,
        email=user.email,
        phone_number=user.phone_number,
        organizations=orgs_data
    )

@router.put("/update-name", response_model=UserInfoResponse)
async def update_name(
    data: UpdateUserRequest,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(User).where(User.id == current_user["user_id"])
    )
    user = result.scalar_one_or_none()
    
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    user.name = data.name
    await db.commit()
    await db.refresh(user)
    
    orgs_data = await get_user_orgs(user.id, db)
    return UserInfoResponse(
        user_id=user.id,
        name=user.name,
        email=user.email,
        phone_number=user.phone_number,
        organizations=orgs_data
    )

@router.post("/change-password")
async def change_password(
    data: PasswordChangeRequest,
    current_user: dict = Depends(get_current_user)
):
    try:
        await update_firebase_password(
            firebase_uid=current_user["firebase_uid"],
            new_password=data.new_password
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

    return {"message": "Password updated successfully"}

@router.post("/change-email", response_model=UserInfoResponse)
async def change_email(
    data: EmailChangeRequest,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(User).where(User.id == current_user["user_id"])
    )
    user = result.scalar_one_or_none()
    
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    try:
        await update_firebase_email(
            firebase_uid=user.firebase_uid,
            new_email=data.new_email
        )
        
        user.email = data.new_email
        await db.commit()
        await db.refresh(user)
        
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=400, detail=f"Email update failed: {str(e)}")

    orgs_data = await get_user_orgs(user.id, db)
    return UserInfoResponse(
        user_id=user.id,
        name=user.name,
        email=user.email,
        phone_number=user.phone_number,
        organizations=orgs_data
    )

@router.post("/change-phone", response_model=UserInfoResponse)
async def change_phone(
    data: PhoneChangeRequest,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(User).where(User.id == current_user["user_id"])
    )
    user = result.scalar_one_or_none()
    
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    try:
        await update_firebase_phone(
            firebase_uid=user.firebase_uid,
            new_phone_number=data.new_phone_number
        )
        
        user.phone_number = data.new_phone_number
        await db.commit()
        await db.refresh(user)
        
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=400, detail=f"Phone update failed: {str(e)}")

    orgs_data = await get_user_orgs(user.id, db)
    return UserInfoResponse(
        user_id=user.id,
        name=user.name,
        email=user.email,
        phone_number=user.phone_number,
        organizations=orgs_data
    )

@router.post("/logout")
async def logout(
    data: LogoutRequest,
    current_user: dict = Depends(get_current_user)
):
    if data.all_devices:
        success = await revoke_all_user_tokens(current_user["user_id"])
        if not success:
            raise HTTPException(status_code=500, detail="Failed to revoke tokens")
    else:
        success = await revoke_refresh_token(data.refresh_token, current_user["user_id"])
        if not success:
            raise HTTPException(status_code=404, detail="Refresh token not found or already revoked")

    return JSONResponse({"message": "Logged out successfully"})

@router.get("/organizations")
async def get_user_organizations(
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    orgs_data = await get_user_orgs(current_user["user_id"], db)
    return {"organizations": orgs_data}

@router.get("/{user_id}/profile")
async def get_user_profile(
    user_id: int,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(UserOrganization)
        .where(
            and_(
                UserOrganization.user_id == user_id,
                UserOrganization.org_id.in_(
                    select(UserOrganization.org_id)
                    .where(UserOrganization.user_id == current_user["user_id"])
                )
            )
        )
    )
    shared_org = result.scalar_one_or_none()
    
    if not shared_org:
        raise HTTPException(status_code=403, detail="Cannot view this user's profile")
    
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    return {
        "user_id": user.id,
        "name": user.name,
        "phone_number": user.phone_number,
        "email": user.email
    }