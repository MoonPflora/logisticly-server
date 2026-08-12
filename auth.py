# auth.py
import os
import time
import logging
from typing import Optional
from datetime import datetime, timedelta

import jwt
import aiohttp
from fastapi import HTTPException, status, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import select,update
from models import User, RefreshToken
from db import async_session

# ---------------------------
# Config
# ---------------------------
# Fail fast in all environments: no hard-coded fallback secret.
JWT_SECRET = os.getenv("JWT_SECRET")
if not JWT_SECRET:
    raise RuntimeError("JWT_SECRET environment variable must be set")
    
JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60
REFRESH_TOKEN_EXPIRE_DAYS = 7
FIREBASE_API_KEY = os.getenv("FIREBASE_API_KEY")  # Web API key

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("auth")

# Security scheme for FastAPI
security = HTTPBearer()

# ---------------------------
# JWT Utilities
# ---------------------------
def create_access_token(user_id: int, firebase_uid: str) -> str:
    payload = {
        "sub": str(user_id),
        "uid": firebase_uid,
        "iat": int(time.time()),
        "exp": int(time.time()) + ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


async def create_refresh_token(user_id: int, device_info: Optional[str] = None) -> str:
    exp_ts = int(time.time()) + REFRESH_TOKEN_EXPIRE_DAYS * 86400
    payload = {
        "sub": str(user_id),
        "device_info": device_info,
        "iat": int(time.time()),
        "exp": exp_ts,
    }
    token = jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)

    async with async_session() as session:
        # Revoke existing token for this user + device
        if device_info:
            result = await session.execute(
                select(RefreshToken).where(
                    RefreshToken.user_id == user_id,
                    RefreshToken.device_info == device_info,
                    RefreshToken.revoked == False
                )
            )
            existing = result.scalar_one_or_none()
            if existing:
                existing.revoked = True

        # Save new token
        new_token = RefreshToken(
            user_id=user_id,
            token=token,
            device_info=device_info,
            expires_at=datetime.utcnow() + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS),
            revoked=False
        )
        session.add(new_token)
        await session.commit()

    return token


def decode_jwt(token: str) -> dict:
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")


# ---------------------------
# Authentication Dependency
# ---------------------------
async def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)) -> User:
    token = credentials.credentials
    payload = decode_jwt(token)
    user_id = int(payload["sub"])
    
    async with async_session() as session:
        result = await session.execute(
            select(User).where(User.id == user_id)
        )
        user = result.scalar_one_or_none()
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
        return user


async def get_current_active_user(current_user: User = Depends(get_current_user)) -> User:
    # You can add additional checks here if needed
    # For example: if not current_user.is_active:
    #     raise HTTPException(status_code=400, detail="Inactive user")
    return current_user


# ---------------------------
# Firebase verification
# ---------------------------
async def verify_firebase_token(id_token: str) -> dict:
    if not FIREBASE_API_KEY:
        raise HTTPException(status_code=500, detail="Firebase API key not configured")
        
    url = f"https://identitytoolkit.googleapis.com/v1/accounts:lookup?key={FIREBASE_API_KEY}"
    headers = {"Content-Type": "application/json"}
    async with aiohttp.ClientSession() as session:
        async with session.post(url, json={"idToken": id_token}, headers=headers) as resp:
            data = await resp.json()
            if resp.status != 200 or "users" not in data:
                logger.error(f"Firebase verification failed: {data}")
                raise HTTPException(status_code=401, detail="Invalid Firebase token")
            logger.info(f"Firebase verified user: {data['users'][0].get('localId')}")
            return data['users'][0]


# ---------------------------
# Login / Registration
# ---------------------------
async def firebase_login(id_token: str, name: str, recovery_email: Optional[str] = None, device_info: Optional[str] = None):
    decoded_token = await verify_firebase_token(id_token)
    firebase_uid = decoded_token.get("localId")
    phone_number = decoded_token.get("phoneNumber")
    email = recovery_email or decoded_token.get("email")

    if not firebase_uid:
        raise HTTPException(status_code=401, detail="Invalid Firebase UID")

    async with async_session() as session:
        result = await session.execute(select(User).where(User.firebase_uid == firebase_uid))
        user = result.scalar_one_or_none()
        is_new = False

        if not user:
            # Create new user
            new_user = User(
                name=name,
                phone_number=phone_number or "",  # Ensure required field
                email=email or "",  # Ensure required field
                firebase_uid=firebase_uid,
            )
            session.add(new_user)
            await session.commit()
            await session.refresh(new_user)
            user = new_user
            is_new = True  # indicates signup

        access_token = create_access_token(user.id, firebase_uid=firebase_uid)
        refresh_token = await create_refresh_token(user.id, device_info=device_info)

        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "user_id": user.id,
            "is_new": is_new
        }


# ---------------------------
# Refresh token
# ---------------------------
async def refresh_jwt(refresh_token: str):
    decoded = decode_jwt(refresh_token)
    user_id = int(decoded["sub"])

    async with async_session() as session:
        # Verify token exists and not revoked
        result = await session.execute(
            select(RefreshToken).where(
                RefreshToken.token == refresh_token,
                RefreshToken.user_id == user_id,
                RefreshToken.revoked == False
            )
        )
        db_token = result.scalar_one_or_none()
        if not db_token:
            raise HTTPException(status_code=401, detail="Invalid or revoked refresh token")
        if db_token.expires_at < datetime.utcnow():
            raise HTTPException(status_code=401, detail="Refresh token expired")

        # Issue new access token
        result = await session.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if not user:
            raise HTTPException(status_code=404, detail="User not found")

        access_token = create_access_token(user.id, firebase_uid=user.firebase_uid)
        return {
            "access_token": access_token,
            "user_id": user.id
        }


# ---------------------------
# Logout / Token Revocation
# ---------------------------
async def revoke_refresh_token(refresh_token: str, user_id: int) -> bool:
    async with async_session() as session:
        result = await session.execute(
            select(RefreshToken).where(
                RefreshToken.token == refresh_token,
                RefreshToken.user_id == user_id
            )
        )
        db_token = result.scalar_one_or_none()
        if db_token:
            db_token.revoked = True
            await session.commit()
            return True
        return False


async def revoke_all_user_tokens(user_id: int) -> bool:
    async with async_session() as session:
        await session.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id)
            .values(revoked=True)
        )
        await session.commit()
        return True