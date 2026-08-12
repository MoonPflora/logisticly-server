# routes/auth_routes.py
from fastapi import APIRouter, HTTPException, status, Depends
from pydantic import BaseModel, EmailStr
from typing import Optional
import aiohttp
import os
import logging

from auth import firebase_login, refresh_jwt, revoke_refresh_token, get_current_user
from models import User

# ---------------------------
# Router
# ---------------------------
router = APIRouter(
    prefix="/auth",
    tags=["auth"]
)

# ---------------------------
# Environment / Firebase key
# ---------------------------
FIREBASE_API_KEY = os.getenv("FIREBASE_API_KEY")
if not FIREBASE_API_KEY:
    logging.warning("FIREBASE_API_KEY environment variable not set")

# ---------------------------
# Request / Response Schemas
# ---------------------------
class FirebaseLoginRequest(BaseModel):
    id_token: str
    name: str
    recovery_email: Optional[EmailStr] = None
    device_info: Optional[str] = None

class JWTResponse(BaseModel):
    access_token: str
    refresh_token: str
    user_id: int
    is_new: bool  # Added to match your auth.py return

class RefreshRequest(BaseModel):
    refresh_token: str

class RefreshResponse(BaseModel):
    access_token: str
    user_id: int

class LogoutRequest(BaseModel):
    refresh_token: str

class LogoutResponse(BaseModel):
    message: str

# Password reset schemas
class PasswordResetEmailRequest(BaseModel):
    email: EmailStr

class PasswordResetPhoneRequest(BaseModel):
    phone_number: str  # E.164 format
    recaptcha_token: Optional[str] = None


# ---------------------------
# Endpoints
# ---------------------------


@router.post("/firebase-login", response_model=JWTResponse)
async def login_via_firebase(request: FirebaseLoginRequest):
    try:
        result = await firebase_login(
            id_token=request.id_token,
            recovery_email=request.recovery_email,
            device_info=request.device_info
        )
        return result
    except HTTPException:
        raise
    except Exception as e:
        logging.error(f"Firebase login error: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication failed"
        )


@router.post("/refresh", response_model=RefreshResponse)
async def refresh_access_token(request: RefreshRequest):
    try:
        result = await refresh_jwt(request.refresh_token)
        return result
    except HTTPException:
        raise
    except Exception as e:
        logging.error(f"Refresh token error: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token"
        )


@router.post("/logout")
async def logout(request: LogoutRequest, current_user: User = Depends(get_current_user)):
    """Revoke a refresh token during logout"""
    try:
        success = await revoke_refresh_token(request.refresh_token, current_user.id)
        if success:
            return {"message": "Successfully logged out"}
        else:
            raise HTTPException(status_code=400, detail="Invalid refresh token")
    except Exception as e:
        logging.error(f"Logout error: {str(e)}")
        raise HTTPException(status_code=400, detail="Logout failed")


@router.get("/me")
async def get_current_user_info(current_user: User = Depends(get_current_user)):
    """Get current user information"""
    return {
        "user_id": current_user.id,
        "name": current_user.name,
        "email": current_user.email,
        "phone_number": current_user.phone_number,
        "firebase_uid": current_user.firebase_uid
    }


# ---------------------------
# Email password reset
# ---------------------------
@router.post("/password-reset/email")
async def password_reset_email(request: PasswordResetEmailRequest):
    if not FIREBASE_API_KEY:
        raise HTTPException(status_code=500, detail="Firebase not configured")
        
    url = f"https://identitytoolkit.googleapis.com/v1/accounts:sendOobCode?key={FIREBASE_API_KEY}"
    payload = {"requestType": "PASSWORD_RESET", "email": request.email}

    async with aiohttp.ClientSession() as session:
        async with session.post(url, json=payload) as resp:
            data = await resp.json()
            if resp.status != 200:
                # Don't expose whether email exists for security
                logging.warning(f"Password reset failed for email: {request.email}")
                return {"message": "If the email exists, a password reset link has been sent."}
            return {"message": "Password reset email sent"}


# ---------------------------
# Phone password reset
# ---------------------------
@router.post("/password-reset/phone")
async def password_reset_phone(request: PasswordResetPhoneRequest):
    if not FIREBASE_API_KEY:
        raise HTTPException(status_code=500, detail="Firebase not configured")
        
    if not request.recaptcha_token:
        raise HTTPException(status_code=400, detail="reCAPTCHA token is required")

    url = f"https://identitytoolkit.googleapis.com/v1/accounts:sendVerificationCode?key={FIREBASE_API_KEY}"
    payload = {"phoneNumber": request.phone_number, "recaptchaToken": request.recaptcha_token}

    async with aiohttp.ClientSession() as session:
        async with session.post(url, json=payload) as resp:
            data = await resp.json()
            if resp.status != 200:
                # Don't expose whether phone exists for security
                logging.warning(f"Phone reset failed for: {request.phone_number}")
                return {"message": "If the phone number is registered, a verification code has been sent."}
            return {"message": "Verification code sent"}


# ---------------------------
# Health check
# ---------------------------
@router.get("/health")
async def health_check():
    """Auth service health check"""
    return {
        "status": "healthy",
        "firebase_configured": bool(FIREBASE_API_KEY)
    }