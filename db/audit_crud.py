from datetime import datetime
from typing import List, Optional, Dict, Any
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from models import (
    EmployeeSalary, EmployeeCommission, EmployeeStatistic, OrganizationStatistic,
    EmployeeSalaryHistory, EmployeeSalaryAudit, User
)
from db.order_crud import list_orders_by_driver, list_orders_by_user
from db.organization_statistics_crud import get_or_create_org_stat


# -----------------------------
# EMPLOYEE SALARIES
# -----------------------------
async def create_or_update_salary(
    db: AsyncSession, 
    user_id: int, 
    org_id: int, 
    role: str, 
    salary: float,
    updated_by: int,
    change_reason: Optional[str] = None
) -> EmployeeSalary:
    result = await db.execute(
        select(EmployeeSalary)
        .where(
            and_(
                EmployeeSalary.user_id == user_id,
                EmployeeSalary.org_id == org_id
            )
        )
    )
    record = result.scalar_one_or_none()
    
    employee_result = await db.execute(
        select(User.name, User.phone_number)
        .where(User.id == user_id)
    )
    employee = employee_result.first()
    employee_name = employee.name if employee else "Unknown"
    employee_phone = employee.phone_number if employee else "Unknown"
    
    if record:
        history_record = EmployeeSalaryHistory(
            salary_id=record.id,
            user_id=user_id,
            org_id=org_id,
            old_salary=record.salary,
            new_salary=salary,
            old_role=record.role,
            new_role=role,
            changed_by=updated_by,
            change_reason=change_reason,
            action="updated"
        )
        db.add(history_record)
        
        old_salary = record.salary
        record.salary = salary
        record.role = role
        record.updated_by = updated_by
        record.change_reason = change_reason
        record.active = True
        
        audit_record = EmployeeSalaryAudit(
            org_id=org_id,
            employee_user_id=user_id,
            employee_name=employee_name,
            employee_phone=employee_phone,
            old_salary=old_salary,
            new_salary=salary,
            change_reason=change_reason,
            created_by=updated_by
        )
        db.add(audit_record)
        
    else:
        record = EmployeeSalary(
            user_id=user_id, 
            org_id=org_id, 
            role=role,
            salary=salary, 
            active=True,
            created_by=updated_by,
            updated_by=updated_by,
            change_reason=change_reason
        )
        db.add(record)
        await db.flush()
        
        history_record = EmployeeSalaryHistory(
            salary_id=record.id,
            user_id=user_id,
            org_id=org_id,
            old_salary=None,
            new_salary=salary,
            old_role=None,
            new_role=role,
            changed_by=updated_by,
            change_reason=change_reason,
            action="created"
        )
        db.add(history_record)
        
        audit_record = EmployeeSalaryAudit(
            org_id=org_id,
            employee_user_id=user_id,
            employee_name=employee_name,
            employee_phone=employee_phone,
            old_salary=None,
            new_salary=salary,
            change_reason=change_reason,
            created_by=updated_by
        )
        db.add(audit_record)
    
    await db.commit()
    await db.refresh(record)
    return record

async def list_salaries_with_users(db: AsyncSession, org_id: int, active_only: bool = True) -> List[Dict[str, Any]]:
    conditions = [EmployeeSalary.org_id == org_id]
    if active_only:
        conditions.append(EmployeeSalary.active == True)
    
    result = await db.execute(
        select(EmployeeSalary, User)
        .join(User, EmployeeSalary.user_id == User.id)
        .where(and_(*conditions))
        .order_by(EmployeeSalary.role, EmployeeSalary.user_id)
    )
    
    return [
        {
            "salary": salary,
            "employee_name": user.name,
            "employee_phone": user.phone_number,
            "employee_email": user.email
        }
        for salary, user in result.all()
    ]

async def get_salary_by_user_org(db: AsyncSession, user_id: int, org_id: int) -> Optional[EmployeeSalary]:
    result = await db.execute(
        select(EmployeeSalary)
        .where(
            and_(
                EmployeeSalary.user_id == user_id,
                EmployeeSalary.org_id == org_id
            )
        )
    )
    return result.scalar_one_or_none()

async def get_salary_history(
    db: AsyncSession, 
    user_id: int, 
    org_id: int,
    limit: int = 50
) -> List[EmployeeSalaryHistory]:
    result = await db.execute(
        select(EmployeeSalaryHistory)
        .where(
            and_(
                EmployeeSalaryHistory.user_id == user_id,
                EmployeeSalaryHistory.org_id == org_id
            )
        )
        .order_by(EmployeeSalaryHistory.changed_at.desc())
        .limit(limit)
    )
    return result.scalars().all()


# -----------------------------
# EMPLOYEE COMMISSIONS
# -----------------------------
async def create_or_update_commission(
    db: AsyncSession, 
    user_id: int, 
    org_id: int,
    period_month: int, 
    period_year: int,
    commission_total: Optional[float] = None, 
    orders_completed: Optional[int] = None, 
    deliveries_completed: Optional[int] = None,
    updated_by: Optional[int] = None
) -> EmployeeCommission:
    result = await db.execute(
        select(EmployeeCommission)
        .where(
            and_(
                EmployeeCommission.user_id == user_id,
                EmployeeCommission.org_id == org_id,
                EmployeeCommission.period_month == period_month,
                EmployeeCommission.period_year == period_year
            )
        )
    )
    record = result.scalar_one_or_none()
    
    if record:
        if commission_total is not None:
            record.commission_total = commission_total
        if orders_completed is not None:
            record.orders_completed = orders_completed
        if deliveries_completed is not None:
            record.deliveries_completed = deliveries_completed
        if updated_by is not None:
            record.updated_by = updated_by
    else:
        record = EmployeeCommission(
            user_id=user_id,
            org_id=org_id,
            period_month=period_month,
            period_year=period_year,
            commission_total=commission_total,
            orders_completed=orders_completed,
            deliveries_completed=deliveries_completed,
            status="pending",
            updated_by=updated_by
        )
        db.add(record)
    
    await db.commit()
    await db.refresh(record)
    return record

async def list_commissions(
    db: AsyncSession, 
    org_id: int, 
    period_month: Optional[int] = None, 
    period_year: Optional[int] = None
) -> List[EmployeeCommission]:
    conditions = [EmployeeCommission.org_id == org_id]
    if period_month:
        conditions.append(EmployeeCommission.period_month == period_month)
    if period_year:
        conditions.append(EmployeeCommission.period_year == period_year)
    
    result = await db.execute(
        select(EmployeeCommission)
        .where(and_(*conditions))
        .order_by(
            EmployeeCommission.period_year.desc(), 
            EmployeeCommission.period_month.desc(), 
            EmployeeCommission.user_id
        )
    )
    return result.scalars().all()


# -----------------------------
# EMPLOYEE STATISTICS (UPDATED WITH PERIOD_DAY)
# -----------------------------
async def create_or_update_statistics(
    db: AsyncSession, 
    user_id: int, 
    org_id: int,
    period_year: int,
    period_month: int,
    period_day: int,
    orders_placed: Optional[int] = None, 
    total_sales: Optional[float] = None,
    deliveries_completed: Optional[int] = None, 
    orders_processed: Optional[int] = None,
    commission_earned: Optional[float] = None,
    updated_by: Optional[int] = None
) -> EmployeeStatistic:
    result = await db.execute(
        select(EmployeeStatistic)
        .where(
            and_(
                EmployeeStatistic.user_id == user_id,
                EmployeeStatistic.org_id == org_id,
                EmployeeStatistic.period_year == period_year,
                EmployeeStatistic.period_month == period_month,
                EmployeeStatistic.period_day == period_day
            )
        )
    )
    record = result.scalar_one_or_none()
    
    if record:
        if orders_placed is not None:
            record.orders_placed = orders_placed
        if total_sales is not None:
            record.total_sales = total_sales
        if deliveries_completed is not None:
            record.deliveries_completed = deliveries_completed
        if orders_processed is not None:
            record.orders_processed = orders_processed
        if commission_earned is not None:
            record.commission_earned = commission_earned
        if updated_by is not None:
            record.updated_by = updated_by
    else:
        record = EmployeeStatistic(
            user_id=user_id,
            org_id=org_id,
            period_year=period_year,
            period_month=period_month,
            period_day=period_day,
            orders_placed=orders_placed,
            total_sales=total_sales,
            deliveries_completed=deliveries_completed,
            orders_processed=orders_processed,
            commission_earned=commission_earned,
            updated_by=updated_by
        )
        db.add(record)
    
    await db.commit()
    await db.refresh(record)
    return record

async def list_statistics(
    db: AsyncSession, 
    org_id: int, 
    period_year: Optional[int] = None,
    period_month: Optional[int] = None,
    period_day: Optional[int] = None
) -> List[EmployeeStatistic]:
    conditions = [EmployeeStatistic.org_id == org_id]
    if period_year:
        conditions.append(EmployeeStatistic.period_year == period_year)
    if period_month:
        conditions.append(EmployeeStatistic.period_month == period_month)
    if period_day:
        conditions.append(EmployeeStatistic.period_day == period_day)
    
    result = await db.execute(
        select(EmployeeStatistic)
        .where(and_(*conditions))
        .order_by(
            EmployeeStatistic.period_year.desc(), 
            EmployeeStatistic.period_month.desc(),
            EmployeeStatistic.period_day.desc(),
            EmployeeStatistic.user_id
        )
    )
    return result.scalars().all()

async def get_employee_statistics_with_user(
    db: AsyncSession, 
    user_id: int,
    org_id: int, 
    period_year: Optional[int] = None,
    period_month: Optional[int] = None,
    period_day: Optional[int] = None
) -> List[Dict[str, Any]]:
    conditions = [
        EmployeeStatistic.user_id == user_id,
        EmployeeStatistic.org_id == org_id
    ]
    if period_year:
        conditions.append(EmployeeStatistic.period_year == period_year)
    if period_month:
        conditions.append(EmployeeStatistic.period_month == period_month)
    if period_day:
        conditions.append(EmployeeStatistic.period_day == period_day)
    
    result = await db.execute(
        select(EmployeeStatistic, User)
        .join(User, EmployeeStatistic.user_id == User.id)
        .where(and_(*conditions))
        .order_by(
            EmployeeStatistic.period_year.desc(), 
            EmployeeStatistic.period_month.desc(),
            EmployeeStatistic.period_day.desc()
        )
    )
    
    return [
        {
            "statistics": stat,
            "employee_name": user.name,
            "employee_phone": user.phone_number
        }
        for stat, user in result.all()
    ]

async def get_daily_statistics(
    db: AsyncSession,
    org_id: int,
    period_year: int,
    period_month: int,
    period_day: int
) -> List[EmployeeStatistic]:
    """Get employee statistics for a specific day"""
    result = await db.execute(
        select(EmployeeStatistic)
        .where(
            and_(
                EmployeeStatistic.org_id == org_id,
                EmployeeStatistic.period_year == period_year,
                EmployeeStatistic.period_month == period_month,
                EmployeeStatistic.period_day == period_day
            )
        )
        .order_by(EmployeeStatistic.user_id)
    )
    return result.scalars().all()

async def get_employee_daily_statistics(
    db: AsyncSession,
    user_id: int,
    org_id: int,
    period_year: int,
    period_month: int,
    period_day: int
) -> Optional[EmployeeStatistic]:
    """Get specific employee's statistics for a day"""
    result = await db.execute(
        select(EmployeeStatistic)
        .where(
            and_(
                EmployeeStatistic.user_id == user_id,
                EmployeeStatistic.org_id == org_id,
                EmployeeStatistic.period_year == period_year,
                EmployeeStatistic.period_month == period_month,
                EmployeeStatistic.period_day == period_day
            )
        )
    )
    return result.scalar_one_or_none()


# -----------------------------
# ORGANIZATION STATISTICS & CALCULATIONS
# -----------------------------
async def update_org_statistics(
    db: AsyncSession, 
    org_id: int, 
    period_month: int, 
    period_year: int,
    updated_by: int
) -> OrganizationStatistic:
    """Update organization statistics for a specific period"""
    stat = await get_or_create_org_stat(db, org_id, period_month, period_year, updated_by)
    
    stat.updated_by = updated_by
    stat.updated_at = datetime.utcnow()
    
    await db.commit()
    await db.refresh(stat)
    return stat

async def calculate_employee_sales_and_commission(
    db: AsyncSession,
    user_id: int,
    org_id: int,
    period_year: int,
    period_month: int,
    period_day: Optional[int] = None,
    commission_rate: float = 0.1
) -> Dict[str, Any]:
    """Calculate employee sales and commission for a period"""
    user_orders = await list_orders_by_user(db, user_id, [org_id])
    
    if period_day:
        # Daily calculation
        period_orders = [
            order for order in user_orders 
            if (order.created_at.year == period_year and 
                order.created_at.month == period_month and 
                order.created_at.day == period_day)
        ]
        
        driver_orders = await list_orders_by_driver(db, user_id, org_id)
        period_deliveries = [
            order for order in driver_orders
            if (order.created_at.year == period_year and 
                order.created_at.month == period_month and 
                order.created_at.day == period_day)
        ]
    else:
        # Monthly calculation (existing logic)
        period_orders = [
            order for order in user_orders 
            if order.created_at.month == period_month and order.created_at.year == period_year
        ]
        
        driver_orders = await list_orders_by_driver(db, user_id, org_id)
        period_deliveries = [
            order for order in driver_orders
            if order.created_at.month == period_month and order.created_at.year == period_year
        ]
    
    placed_sales = sum(order.total_price for order in period_orders)
    delivery_sales = sum(order.total_price for order in period_deliveries)
    commission_earned = delivery_sales * commission_rate
    
    return {
        "orders_placed": len(period_orders),
        "placed_sales": placed_sales,
        "deliveries_completed": len(period_deliveries),
        "delivery_sales": delivery_sales,
        "commission_earned": commission_earned
    }

# -----------------------------
# HELPER FUNCTIONS
# -----------------------------
async def get_or_create_org_stat(
    db: AsyncSession, 
    org_id: int, 
    period_month: int, 
    period_year: int,
    updated_by: int
) -> OrganizationStatistic:
    """Get or create organization statistics for a specific period"""
    from sqlalchemy import select
    
    result = await db.execute(
        select(OrganizationStatistic).where(
            OrganizationStatistic.org_id == org_id,
            OrganizationStatistic.period_month == period_month,
            OrganizationStatistic.period_year == period_year
        )
    )
    org_stat = result.scalar_one_or_none()
    
    if not org_stat:
        org_stat = OrganizationStatistic(
            org_id=org_id,
            period_month=period_month,
            period_year=period_year,
            created_by=updated_by,
            updated_by=updated_by
        )
        db.add(org_stat)
        await db.commit()
        await db.refresh(org_stat)
    
    return org_stat

async def list_orders_by_driver(
    db: AsyncSession, 
    driver_id: int, 
    org_id: int
) -> List[Any]:
    """Get orders delivered by a specific driver"""
    from sqlalchemy import select
    from models import Order
    
    result = await db.execute(
        select(Order).where(
            Order.driver_id == driver_id,
            Order.org_id == org_id
        )
    )
    return result.scalars().all()

async def list_orders_by_user(
    db: AsyncSession, 
    user_id: int, 
    org_ids: List[int]
) -> List[Any]:
    """Get orders placed by a specific user"""
    from sqlalchemy import select
    from models import Order
    
    result = await db.execute(
        select(Order).where(
            Order.user_id == user_id,
            Order.org_id.in_(org_ids)
        )
    )
    return result.scalars().all()

async def get_org_statistics(
    db: AsyncSession, 
    org_id: int, 
    period_month: Optional[int] = None, 
    period_year: Optional[int] = None
) -> List[OrganizationStatistic]:
    """Get organization statistics for a specific period"""
    from sqlalchemy import select, and_
    
    conditions = [OrganizationStatistic.org_id == org_id]
    
    if period_month:
        conditions.append(OrganizationStatistic.period_month == period_month)
    if period_year:
        conditions.append(OrganizationStatistic.period_year == period_year)
    
    result = await db.execute(
        select(OrganizationStatistic)
        .where(and_(*conditions))
        .order_by(
            OrganizationStatistic.period_year.desc(), 
            OrganizationStatistic.period_month.desc()
        )
    )
    return result.scalars().all()

async def get_employee_statistics(
    db: AsyncSession,
    user_id: int,
    org_id: int,
    period_year: Optional[int] = None,
    period_month: Optional[int] = None,
    period_day: Optional[int] = None
) -> Optional[EmployeeStatistic]:
    """Get employee statistics for a specific period"""
    from sqlalchemy import select, and_
    
    conditions = [
        EmployeeStatistic.user_id == user_id,
        EmployeeStatistic.org_id == org_id
    ]
    
    if period_year:
        conditions.append(EmployeeStatistic.period_year == period_year)
    if period_month:
        conditions.append(EmployeeStatistic.period_month == period_month)
    if period_day:
        conditions.append(EmployeeStatistic.period_day == period_day)
    
    result = await db.execute(
        select(EmployeeStatistic)
        .where(and_(*conditions))
        .order_by(
            EmployeeStatistic.period_year.desc(), 
            EmployeeStatistic.period_month.desc(),
            EmployeeStatistic.period_day.desc()
        )
    )
    return result.scalar_one_or_none()

async def get_employee_commission(
    db: AsyncSession,
    user_id: int,
    org_id: int,
    period_month: Optional[int] = None,
    period_year: Optional[int] = None
) -> Optional[EmployeeCommission]:
    """Get employee commission for a specific period"""
    from sqlalchemy import select, and_
    
    conditions = [
        EmployeeCommission.user_id == user_id,
        EmployeeCommission.org_id == org_id
    ]
    
    if period_month:
        conditions.append(EmployeeCommission.period_month == period_month)
    if period_year:
        conditions.append(EmployeeCommission.period_year == period_year)
    
    result = await db.execute(
        select(EmployeeCommission)
        .where(and_(*conditions))
        .order_by(
            EmployeeCommission.period_year.desc(), 
            EmployeeCommission.period_month.desc()
        )
    )
    return result.scalar_one_or_none()