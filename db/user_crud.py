from datetime import datetime
from typing import Optional, List
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import update, delete, and_
from models import User, UserOrganization, OrgRole


# ============================================================
# USER CORE CRUD
# ============================================================
async def create_user(
    db: AsyncSession,
    username: str,
    email: str,
    password_hash: str,
) -> User:
    user = User(
        name=username,
        email=email,
        phone_number="",
        firebase_uid=password_hash
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def get_user(db: AsyncSession, user_id: int) -> Optional[User]:
    result = await db.execute(select(User).where(User.id == user_id))
    return result.scalar_one_or_none()


async def get_user_by_email(db: AsyncSession, email: str) -> Optional[User]:
    result = await db.execute(select(User).where(User.email == email))
    return result.scalar_one_or_none()


async def update_user(db: AsyncSession, user_id: int, **kwargs) -> Optional[User]:
    kwargs['updated_at'] = datetime.utcnow()
    await db.execute(
        update(User)
        .where(User.id == user_id)
        .values(**kwargs)
    )
    await db.commit()
    return await get_user(db, user_id)


async def delete_user(db: AsyncSession, user_id: int) -> bool:
    await db.execute(delete(UserOrganization).where(UserOrganization.user_id == user_id))
    await db.execute(delete(User).where(User.id == user_id))
    await db.commit()
    return True


# ============================================================
# ORGANIZATION MEMBERSHIP
# ============================================================
async def get_user_orgs(db: AsyncSession, user_id: int) -> List[UserOrganization]:
    result = await db.execute(select(UserOrganization).where(UserOrganization.user_id == user_id))
    return result.scalars().all()