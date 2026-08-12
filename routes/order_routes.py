# routes/order_routes.py
import asyncio
import logging
from typing import List, Optional
from sqlalchemy import select, and_
from fastapi import APIRouter, HTTPException, Query, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from db import async_session
from db.order_crud import (
    create_order,
    get_order_by_id,
    list_orders_by_org,
    list_orders_by_status,
    update_order,
    assign_driver_to_order,
    delete_order,
    list_orders_by_user,
    list_orders_by_driver,
    search_orders,
    unassign_driver_from_order,
    bulk_update_order_status
)
from models import Order, UserOrganization
from schemas import OrderResponse, SuccessResponse
from dependencies.security import (
    org_permission_required, 
    require_org_member
)
from pydantic import BaseModel

router = APIRouter(prefix="/orgs/{org_id}/orders", tags=["orders"])
logger = logging.getLogger(__name__)


# ---------------------------
# Pydantic Schemas
# ---------------------------
class OrderCreateRequest(BaseModel):
    product_details: dict
    total_price: float
    default_location: str
    customer_name: str
    customer_phone: str
    manual_location_text: Optional[str] = None
    manual_location_coord: Optional[str] = None

class UpdateOrderStatusRequest(BaseModel):
    status: str

class AssignDriverRequest(BaseModel):
    driver_id: int

class BulkStatusUpdateRequest(BaseModel):
    order_ids: List[int]
    status: str


# ---------------------------
# Financial Calculation Integration
# ---------------------------
async def trigger_financial_calculation(order_id: int):
    """Trigger financial calculations in calc.py"""
    try:
        from services.calc import recalculate_order_financials
        # Run in background - don't block order response
        asyncio.create_task(recalculate_order_financials(order_id))
    except ImportError as e:
        logger.warning(f"Financial calculation service not available: {e}")
    except Exception as e:
        logger.error(f"Financial calculation failed: {e}")


# ---------------------------
# WebSocket Notification
# ---------------------------
async def send_order_notification(order_id: int, event_type: str):
    """Send WebSocket notification for order events"""
    try:
        from websocket_server import broadcast_order_created, broadcast_order_updated, broadcast_driver_assigned, broadcast_to_user
        
        async with async_session() as db:
            result = await db.execute(
                select(Order)
                .options(selectinload(Order.creator), selectinload(Order.driver))
                .where(Order.id == order_id)
            )
            order = result.scalar_one_or_none()
            if not order:
                return
            
            order_data = {
                "order_id": order.id,
                "org_id": order.org_id,
                "driver_id": order.driver_id,
                "product_details": order.product_details,
                "total_price": order.total_price,
                "status": order.status.value,
                "customer_name": order.customer_name,
                "created_at": order.created_at.isoformat(),
                "updated_at": order.updated_at.isoformat()
            }
            
            if event_type == "created":
                await broadcast_order_created(order_data)
            elif event_type == "updated":
                await broadcast_order_updated(order_data)
                # Trigger financial calculation when order status changes to completed
                if order.status.value == "completed":
                    await trigger_financial_calculation(order_id)
            elif event_type == "driver_assigned":
                await broadcast_driver_assigned(order_data)
                if order.driver_id:
                    await broadcast_to_user(order.driver_id, "order_assigned", order_data)
                    
    except Exception as e:
        logger.error(f"WebSocket notification error: {e}")


# ---------------------------
# Core Order Endpoints
# ---------------------------

@router.post("/", response_model=OrderResponse)
async def create_order_route(
    org_id: int,
    data: OrderCreateRequest,
    current_user: dict = Depends(org_permission_required("update_orders")),
    db: AsyncSession = Depends(async_session)
):
    """Create a new order"""
    try:
        if data.total_price <= 0:
            raise HTTPException(status_code=400, detail="Total price must be positive")

        order = await create_order(
            db=db,
            user_id=current_user["user_id"],
            org_id=org_id,
            product_details=data.product_details,
            total_price=data.total_price,
            default_location=data.default_location,
            customer_name=data.customer_name,
            customer_phone=data.customer_phone,
            created_by=current_user["user_id"],
            manual_location_text=data.manual_location_text,
            manual_location_coord=data.manual_location_coord
        )

        if not order:
            raise HTTPException(status_code=500, detail="Failed to create order")

        # Load order with creator info
        result = await db.execute(
            select(Order).options(selectinload(Order.creator)).where(Order.id == order.id)
        )
        order_with_creator = result.scalar_one_or_none()

        # Send notification
        asyncio.create_task(send_order_notification(order.id, "created"))

        return OrderResponse.model_validate(order_with_creator)
        
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        logger.error(f"Failed to create order: {e}")
        raise HTTPException(status_code=500, detail="Failed to create order")


@router.put("/{order_id}/status", response_model=OrderResponse)
async def update_order_status_route(
    org_id: int,
    order_id: int,
    data: UpdateOrderStatusRequest,
    current_user: dict = Depends(org_permission_required("update_orders")),
    db: AsyncSession = Depends(async_session)
):
    """Update order status - triggers financial calculations when completed"""
    try:
        # Get current order status before update
        current_order = await get_order_by_id(db, order_id, org_id)
        if not current_order:
            raise HTTPException(status_code=404, detail="Order not found")
            
        old_status = current_order.status.value
        
        updated_order = await update_order(
            db=db,
            order_id=order_id,
            org_id=org_id,
            status=data.status,
            updated_by=current_user["user_id"]
        )
        
        if not updated_order:
            raise HTTPException(status_code=404, detail="Order not found")

        # Load order with creator info
        result = await db.execute(
            select(Order).options(selectinload(Order.creator)).where(Order.id == order_id)
        )
        order_with_creator = result.scalar_one_or_none()

        # Send notification
        asyncio.create_task(send_order_notification(order_id, "updated"))

        # Direct financial trigger for status change to completed
        if old_status != "completed" and data.status == "completed":
            logger.info(f"Order {order_id} marked as completed, triggering financial calculations")
            asyncio.create_task(trigger_financial_calculation(order_id))

        return OrderResponse.model_validate(order_with_creator)
        
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        logger.error(f"Failed to update order status: {e}")
        raise HTTPException(status_code=500, detail="Failed to update order status")


@router.put("/{order_id}/assign-driver", response_model=OrderResponse)
async def assign_driver_route(
    org_id: int,
    order_id: int,
    data: AssignDriverRequest,
    current_user: dict = Depends(org_permission_required("update_orders")),
    db: AsyncSession = Depends(async_session)
):
    """Assign driver to order"""
    try:
        # Verify driver exists and belongs to org
        driver_result = await db.execute(
            select(UserOrganization).where(
                and_(
                    UserOrganization.user_id == data.driver_id,
                    UserOrganization.org_id == org_id
                )
            )
        )
        if not driver_result.scalar_one_or_none():
            raise HTTPException(status_code=404, detail="Driver not found in organization")

        # Assign driver
        updated_order = await assign_driver_to_order(db, order_id, data.driver_id, org_id=org_id)
        if not updated_order:
            raise HTTPException(status_code=404, detail="Order not found")

        # Update audit field
        await update_order(db, order_id=order_id, org_id=org_id, updated_by=current_user["user_id"])

        # Load order with creator info
        result = await db.execute(
            select(Order).options(selectinload(Order.creator)).where(Order.id == order_id)
        )
        order_with_creator = result.scalar_one_or_none()

        # Send notification
        asyncio.create_task(send_order_notification(order_id, "driver_assigned"))

        return OrderResponse.model_validate(order_with_creator)
        
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        logger.error(f"Failed to assign driver: {e}")
        raise HTTPException(status_code=500, detail="Failed to assign driver")


@router.put("/{order_id}/unassign-driver", response_model=OrderResponse)
async def unassign_driver_route(
    org_id: int,
    order_id: int,
    current_user: dict = Depends(org_permission_required("update_orders")),
    db: AsyncSession = Depends(async_session)
):
    """Unassign driver from order"""
    try:
        updated_order = await unassign_driver_from_order(db, order_id, org_id=org_id)
        if not updated_order:
            raise HTTPException(status_code=404, detail="Order not found")

        await update_order(db, order_id=order_id, org_id=org_id, updated_by=current_user["user_id"])

        # Load order with creator info
        result = await db.execute(
            select(Order).options(selectinload(Order.creator)).where(Order.id == order_id)
        )
        order_with_creator = result.scalar_one_or_none()

        asyncio.create_task(send_order_notification(order_id, "updated"))

        return OrderResponse.model_validate(order_with_creator)
        
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        logger.error(f"Failed to unassign driver: {e}")
        raise HTTPException(status_code=500, detail="Failed to unassign driver")


@router.delete("/{order_id}", response_model=SuccessResponse)
async def delete_order_route(
    org_id: int,
    order_id: int,
    current_user: dict = Depends(org_permission_required("update_orders")),
    db: AsyncSession = Depends(async_session)
):
    """Delete an order"""
    try:
        # Verify order exists
        result = await db.execute(
            select(Order).where(and_(Order.id == order_id, Order.org_id == org_id))
        )
        if not result.scalar_one_or_none():
            raise HTTPException(status_code=404, detail="Order not found")

        success = await delete_order(db, order_id, org_id)
        if not success:
            raise HTTPException(status_code=500, detail="Failed to delete order")

        asyncio.create_task(send_order_notification(order_id, "updated"))

        return SuccessResponse(
            message="Order deleted successfully",
            data={"order_id": order_id, "deleted_by": current_user["user_id"]}
        )
        
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        logger.error(f"Failed to delete order: {e}")
        raise HTTPException(status_code=500, detail="Failed to delete order")


# ---------------------------
# Bulk Operations
# ---------------------------

@router.post("/bulk/status", response_model=SuccessResponse)
async def bulk_update_order_status_route(
    org_id: int,
    data: BulkStatusUpdateRequest,
    current_user: dict = Depends(org_permission_required("update_orders")),
    db: AsyncSession = Depends(async_session)
):
    """Bulk update order statuses with financial calculation tracking"""
    try:
        # Track orders that are being marked as completed
        completed_orders = []
        
        if data.status == "completed":
            # Get current status of orders before update
            for order_id in data.order_ids:
                order = await get_order_by_id(db, order_id, org_id)
                if order and order.status.value != "completed":
                    completed_orders.append(order_id)

        success = await bulk_update_order_status(db, data.order_ids, data.status, org_id=org_id)
        
        if not success:
            raise HTTPException(status_code=500, detail="Failed to bulk update orders")

        # Send notifications
        for order_id in data.order_ids:
            asyncio.create_task(send_order_notification(order_id, "updated"))

        # Trigger financial calculations for newly completed orders
        for order_id in completed_orders:
            asyncio.create_task(trigger_financial_calculation(order_id))

        return SuccessResponse(
            message=f"Updated status for {len(data.order_ids)} orders",
            data={
                "updated_orders": len(data.order_ids), 
                "status": data.status,
                "financial_calculations_triggered": len(completed_orders)
            }
        )

    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        logger.error(f"Failed to bulk update orders: {e}")
        raise HTTPException(status_code=500, detail="Failed to bulk update orders")


# ---------------------------
# Query Endpoints (Simplified)
# ---------------------------

@router.get("/", response_model=List[OrderResponse])
async def list_org_orders(
    org_id: int,
    status: Optional[str] = Query(None),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """List all orders for an organization"""
    try:
        orders = await list_orders_by_status(db, org_id, status) if status else await list_orders_by_org(db, org_id)
        
        # Load creator info
        orders_with_creators = []
        for order in orders:
            result = await db.execute(
                select(Order).options(selectinload(Order.creator)).where(Order.id == order.id)
            )
            if order_with_creator := result.scalar_one_or_none():
                orders_with_creators.append(order_with_creator)

        return [OrderResponse.model_validate(order) for order in orders_with_creators]
        
    except Exception as e:
        logger.error(f"Failed to fetch orders: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch orders")


@router.get("/my-orders", response_model=List[OrderResponse])
async def list_my_orders(
    org_id: int,
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get orders placed by the current user"""
    try:
        orders = await list_orders_by_user(db, current_user["user_id"], [org_id])
        
        orders_with_creators = []
        for order in orders:
            result = await db.execute(
                select(Order).options(selectinload(Order.creator)).where(Order.id == order.id)
            )
            if order_with_creator := result.scalar_one_or_none():
                orders_with_creators.append(order_with_creator)

        return [OrderResponse.model_validate(order) for order in orders_with_creators]
        
    except Exception as e:
        logger.error(f"Failed to fetch your orders: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch your orders")


@router.get("/driver-orders", response_model=List[OrderResponse])
async def list_driver_orders(
    org_id: int,
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get orders assigned to the current user as driver"""
    try:
        orders = await list_orders_by_driver(db, current_user["user_id"], org_id)
        
        orders_with_creators = []
        for order in orders:
            result = await db.execute(
                select(Order).options(selectinload(Order.creator)).where(Order.id == order.id)
            )
            if order_with_creator := result.scalar_one_or_none():
                orders_with_creators.append(order_with_creator)

        return [OrderResponse.model_validate(order) for order in orders_with_creators]
        
    except Exception as e:
        logger.error(f"Failed to fetch driver orders: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch driver orders")


@router.get("/{order_id}", response_model=OrderResponse)
async def get_order_route(
    org_id: int,
    order_id: int,
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get a specific order with full details"""
    try:
        result = await db.execute(
            select(Order)
            .options(selectinload(Order.creator), selectinload(Order.driver))
            .where(and_(Order.id == order_id, Order.org_id == org_id))
        )
        if not (order := result.scalar_one_or_none()):
            raise HTTPException(status_code=404, detail="Order not found")

        return OrderResponse.model_validate(order)
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to fetch order: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch order")


@router.post("/search/{search_term}", response_model=List[OrderResponse])
async def search_orders_route(
    org_id: int,
    search_term: str,
    status: Optional[str] = Query(None),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Search orders by customer name or phone"""
    try:
        orders = await search_orders(db, org_id, search_term, status)
        
        # Load creator info
        orders_with_creators = []
        for order in orders:
            result = await db.execute(
                select(Order).options(selectinload(Order.creator)).where(Order.id == order.id)
            )
            if order_with_creator := result.scalar_one_or_none():
                orders_with_creators.append(order_with_creator)

        return [OrderResponse.model_validate(order) for order in orders_with_creators]
        
    except Exception as e:
        logger.error(f"Failed to search orders: {e}")
        raise HTTPException(status_code=500, detail="Failed to search orders")