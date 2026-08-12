from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import and_, or_, update
from sqlalchemy.orm import joinedload
from sqlalchemy.exc import SQLAlchemyError
from datetime import datetime
from models import Order, User
from typing import List, Optional, Dict


async def create_order(
    db: AsyncSession,
    user_id: int,
    org_id: int,
    product_details: Dict,
    total_price: float,
    default_location: str,
    customer_name: str,
    customer_phone: str,
    created_by: int,
    manual_location_text: Optional[str] = None,
    manual_location_coord: Optional[str] = None,
) -> Optional[Order]:
    try:
        order = Order(
            user_id=user_id,
            org_id=org_id,
            product_details=product_details,
            total_price=total_price,
            default_location=default_location,
            manual_location_text=manual_location_text,
            manual_location_coord=manual_location_coord,
            customer_name=customer_name,
            customer_phone=customer_phone,
            created_by=created_by
        )
        db.add(order)
        await db.commit()
        await db.refresh(order)
        return order
    except SQLAlchemyError:
        await db.rollback()
        return None


async def get_order_by_id(db: AsyncSession, order_id: int, org_id: Optional[int] = None) -> Optional[Order]:
    conditions = [Order.id == order_id]
    if org_id is not None:
        conditions.append(Order.org_id == org_id)
    
    result = await db.execute(
        select(Order)
        .options(joinedload(Order.driver))
        .where(and_(*conditions))
    )
    return result.scalar_one_or_none()


async def list_orders_by_user(db: AsyncSession, user_id: int, org_ids: Optional[List[int]] = None) -> List[Order]:
    conditions = [Order.user_id == user_id]
    if org_ids:
        conditions.append(Order.org_id.in_(org_ids))
    
    result = await db.execute(
        select(Order)
        .options(joinedload(Order.driver))
        .where(and_(*conditions))
        .order_by(Order.created_at.desc())
    )
    return result.scalars().all()


async def list_orders_by_org(db: AsyncSession, org_id: int) -> List[Order]:
    result = await db.execute(
        select(Order)
        .options(joinedload(Order.driver))
        .where(Order.org_id == org_id)
        .order_by(Order.created_at.desc())
    )
    return result.scalars().all()


async def list_orders_by_status(db: AsyncSession, org_id: int, status: str) -> List[Order]:
    result = await db.execute(
        select(Order)
        .options(joinedload(Order.driver))
        .where(
            and_(
                Order.org_id == org_id,
                Order.status == status
            )
        )
        .order_by(Order.created_at.desc())
    )
    return result.scalars().all()


async def list_orders_by_driver(db: AsyncSession, driver_id: int, org_id: Optional[int] = None) -> List[Order]:
    conditions = [Order.driver_id == driver_id]
    if org_id is not None:
        conditions.append(Order.org_id == org_id)
    
    result = await db.execute(
        select(Order)
        .options(joinedload(Order.driver))
        .where(and_(*conditions))
        .order_by(Order.created_at.desc())
    )
    return result.scalars().all()


async def update_order(
    db: AsyncSession,
    order_id: int,
    org_id: Optional[int] = None,
    **kwargs
) -> Optional[Order]:
    order = await get_order_by_id(db, order_id, org_id=org_id)
    if not order:
        return None
        
    try:
        for key, value in kwargs.items():
            if hasattr(order, key):
                setattr(order, key, value)
        await db.commit()
        await db.refresh(order)
        return order
    except SQLAlchemyError:
        await db.rollback()
        return None


async def assign_driver_to_order(db: AsyncSession, order_id: int, driver_id: int, org_id: Optional[int] = None) -> Optional[Order]:
    order = await get_order_by_id(db, order_id, org_id=org_id)
    if not order:
        return None
        
    result = await db.execute(select(User).where(User.id == driver_id))
    driver = result.scalar_one_or_none()

    if not driver:
        return None

    try:
        order.driver_id = driver_id
        if order.status == "pending":
            order.status = "accepted"
        await db.commit()
        await db.refresh(order)
        return order
    except SQLAlchemyError:
        await db.rollback()
        return None


async def unassign_driver_from_order(db: AsyncSession, order_id: int, org_id: Optional[int] = None) -> Optional[Order]:
    order = await get_order_by_id(db, order_id, org_id=org_id)
    if not order:
        return None
        
    try:
        order.driver_id = None
        if order.status == "accepted":
            order.status = "pending"
        await db.commit()
        await db.refresh(order)
        return order
    except SQLAlchemyError:
        await db.rollback()
        return None


async def delete_order(db: AsyncSession, order_id: int, org_id: Optional[int] = None) -> bool:
    order = await get_order_by_id(db, order_id, org_id=org_id)
    if not order:
        return False
    try:
        await db.delete(order)
        await db.commit()
        return True
    except SQLAlchemyError:
        await db.rollback()
        return False


async def search_orders(
    db: AsyncSession,
    org_id: int,
    search_term: str,
    status: Optional[str] = None
) -> List[Order]:
    conditions = [
        Order.org_id == org_id,
        or_(
            Order.customer_name.ilike(f"%{search_term}%"),
            Order.customer_phone.ilike(f"%{search_term}%")
        )
    ]
    if status:
        conditions.append(Order.status == status)
    
    result = await db.execute(
        select(Order)
        .options(joinedload(Order.driver))
        .where(and_(*conditions))
        .order_by(Order.created_at.desc())
    )
    return result.scalars().all()


async def bulk_update_order_status(
    db: AsyncSession,
    order_ids: List[int],
    new_status: str,
    org_id: Optional[int] = None
) -> bool:
    conditions = [Order.id.in_(order_ids)]
    if org_id is not None:
        conditions.append(Order.org_id == org_id)
        
    try:
        await db.execute(
            update(Order)
            .where(and_(*conditions))
            .values(status=new_status)
        )
        await db.commit()
        return True
    except SQLAlchemyError:
        await db.rollback()
        return False