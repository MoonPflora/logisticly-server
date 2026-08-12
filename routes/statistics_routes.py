# routes/statistics_routes.py
import asyncio
from datetime import datetime
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, validator

from fastapi import APIRouter, Depends, HTTPException, Query, Path, Body
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, func
from db.order_crud import list_orders_by_user, list_orders_by_driver
from db.audit_crud import get_or_create_org_stat
from db import async_session
from db.audit_crud import (
    create_or_update_statistics,
    list_statistics, 
    update_org_statistics,
    get_org_statistics,
    create_or_update_commission,
    list_commissions,
    get_salary_by_user_org,
    create_or_update_salary,
    get_employee_statistics,
    get_employee_commission,
    calculate_employee_sales_and_commission,
    list_salaries_with_users,
    get_salary_history,
    get_employee_statistics_with_user
)
from db.organization_statistics_crud import (
    get_org_expenses_by_period,
    get_expense_summary_by_category,
    create_expense,
    get_organization_financial_summary,
    update_organization_expense_totals
)
# Archive CRUD imports
from db.archive_crud import (
    get_org_statistics_from_archive,
    get_employee_statistics_from_archive,
    get_employee_commissions_from_archive,
    get_organization_expenses_from_archive,
    get_financial_summary_from_archive,
    archive_exists
)
from schemas import (
    EmployeeStatisticResponse, 
    OrganizationStatisticResponse, 
    OrganizationExpenseResponse,
    SuccessResponse
)
from models import (
    OrgRole, User, EmployeeStatistic, EmployeeCommission, 
    OrganizationExpense, OrganizationStatistic, Organization
)
from dependencies.security import get_current_user, org_permission_required, require_org_member

router = APIRouter(prefix="/orgs/{org_id}/statistics", tags=["statistics"])

# ---------------------------
# Enhanced Response Schemas with User Info (UPDATED with period_day)
# ---------------------------
class EmployeeStatisticsWithUserResponse(BaseModel):
    id: int
    user_id: int
    org_id: int
    period_year: int
    period_month: int
    period_day: int  # NEW FIELD
    orders_placed: Optional[int] = None
    total_sales: Optional[float] = None
    deliveries_completed: Optional[int] = None
    orders_processed: Optional[int] = None
    commission_earned: Optional[float] = None
    updated_at: datetime
    employee_name: str
    employee_phone: str
    source: Optional[str] = "database"

    class Config:
        from_attributes = True

class EmployeeCommissionWithUserResponse(BaseModel):
    id: int
    user_id: int
    org_id: int
    period_month: int
    period_year: int
    commission_total: Optional[float] = None
    orders_completed: Optional[int] = None
    deliveries_completed: Optional[int] = None
    status: str
    created_at: datetime
    updated_at: datetime
    employee_name: str
    employee_phone: str
    source: Optional[str] = "database"

    class Config:
        from_attributes = True

class OrganizationExpenseWithUserResponse(BaseModel):
    id: int
    org_id: int
    category: str
    amount: float
    period_month: int
    period_year: int
    description: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    created_by: int
    creator_name: str
    creator_phone: str
    source: Optional[str] = "database"

    class Config:
        from_attributes = True

class OrganizationStatisticWithSourceResponse(OrganizationStatisticResponse):
    source: Optional[str] = "database"

    class Config:
        from_attributes = True

# ---------------------------
# Request Schemas (UPDATED with period_day)
# ---------------------------
class StatisticsRequest(BaseModel):
    user_id: int
    period_year: int
    period_month: int
    period_day: int  # NEW FIELD
    orders_placed: Optional[int] = None
    total_sales: Optional[float] = None
    deliveries_completed: Optional[int] = None
    orders_processed: Optional[int] = None
    commission_earned: Optional[float] = None

class CommissionRequest(BaseModel):
    user_id: int
    period_month: int
    period_year: int
    commission_total: Optional[float] = None
    orders_completed: Optional[int] = None
    deliveries_completed: Optional[int] = None

class OrgStatsRequest(BaseModel):
    period_month: int
    period_year: int

class EmployeeSalaryRequest(BaseModel):
    base_salary: float
    role: str
    change_reason: Optional[str] = None
    
    @validator('role')
    def validate_role(cls, v):
        valid_roles = ['admin', 'dispatcher', 'driver', 'operator', 'owner']
        if v not in valid_roles:
            raise ValueError(f'Role must be one of: {", ".join(valid_roles)}')
        return v

class EmployeePayrollRequest(BaseModel):
    period_month: int
    period_year: int

class ExpenseCreateRequest(BaseModel):
    category: str
    amount: float
    period_month: int
    period_year: int
    description: Optional[str] = None

# ============================================================================
# ENHANCED SERVICE FUNCTIONS WITH ARCHIVE FALLBACK (UPDATED for period_day)
# ============================================================================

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
    period_month: int,
    period_year: int,
    period_day: Optional[int] = None,  # ADDED: Optional period_day
    commission_rate: float = 0.1
) -> Dict[str, Any]:
    """Calculate employee sales and commission for a period (daily or monthly)"""
    from db.order_crud import list_orders_by_user
    user_orders = await list_orders_by_user(db, user_id, [org_id])
    
    # Filter by period with optional day
    if period_day:
        period_orders = [
            order for order in user_orders 
            if (order.created_at.month == period_month and 
                order.created_at.year == period_year and
                order.created_at.day == period_day)
        ]
    else:
        period_orders = [
            order for order in user_orders 
            if order.created_at.month == period_month and order.created_at.year == period_year
        ]
    
    # Get orders delivered by user
    driver_orders = await list_orders_by_driver(db, user_id, org_id)
    
    if period_day:
        period_deliveries = [
            order for order in driver_orders
            if (order.created_at.month == period_month and 
                order.created_at.year == period_year and
                order.created_at.day == period_day)
        ]
    else:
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
        "commission_earned": commission_earned,
        "granularity": "daily" if period_day else "monthly"
    }

async def list_statistics_with_users(
    db: AsyncSession, 
    org_id: int, 
    period_year: Optional[int] = None,
    period_month: Optional[int] = None, 
    period_day: Optional[int] = None  # NEW PARAMETER
) -> List[Dict[str, Any]]:
    """Get statistics with user information - INCLUDES ALL EMPLOYEES (UPDATED for period_day)"""
    conditions = [EmployeeStatistic.org_id == org_id]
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
            EmployeeStatistic.period_day.desc(),
            EmployeeStatistic.user_id
        )
    )
    
    stats_with_users = []
    for stat, user in result.all():
        stats_with_users.append({
            "id": stat.id,
            "user_id": stat.user_id,
            "org_id": stat.org_id,
            "period_year": stat.period_year,
            "period_month": stat.period_month,
            "period_day": stat.period_day,
            "orders_placed": stat.orders_placed,
            "total_sales": stat.total_sales,
            "deliveries_completed": stat.deliveries_completed,
            "orders_processed": stat.orders_processed,
            "commission_earned": stat.commission_earned,
            "updated_at": stat.updated_at,
            "employee_name": user.name,
            "employee_phone": user.phone_number
        })
    
    return stats_with_users

async def list_commissions_with_users(
    db: AsyncSession, 
    org_id: int, 
    period_month: Optional[int] = None, 
    period_year: Optional[int] = None
) -> List[Dict[str, Any]]:
    """Get commissions with user information - INCLUDES ALL EMPLOYEES"""
    conditions = [EmployeeCommission.org_id == org_id]
    if period_month:
        conditions.append(EmployeeCommission.period_month == period_month)
    if period_year:
        conditions.append(EmployeeCommission.period_year == period_year)
    
    result = await db.execute(
        select(EmployeeCommission, User)
        .join(User, EmployeeCommission.user_id == User.id)
        .where(and_(*conditions))
        .order_by(
            EmployeeCommission.period_year.desc(), 
            EmployeeCommission.period_month.desc(), 
            EmployeeCommission.user_id
        )
    )
    
    commissions_with_users = []
    for commission, user in result.all():
        commissions_with_users.append({
            "id": commission.id,
            "user_id": commission.user_id,
            "org_id": commission.org_id,
            "period_month": commission.period_month,
            "period_year": commission.period_year,
            "commission_total": commission.commission_total,
            "orders_completed": commission.orders_completed,
            "deliveries_completed": commission.deliveries_completed,
            "status": commission.status,
            "created_at": commission.created_at,
            "updated_at": commission.updated_at,
            "employee_name": user.name,
            "employee_phone": user.phone_number
        })
    
    return commissions_with_users

async def get_org_expenses_with_creators(
    session: AsyncSession, 
    org_id: int, 
    year: int, 
    month: Optional[int] = None
) -> List[Dict[str, Any]]:
    """Get organization expenses with creator information"""
    conditions = [
        OrganizationExpense.org_id == org_id,
        OrganizationExpense.period_year == year
    ]
    if month is not None:
        conditions.append(OrganizationExpense.period_month == month)
    
    result = await session.execute(
        select(OrganizationExpense, User)
        .join(User, OrganizationExpense.created_by == User.id)
        .where(and_(*conditions))
        .order_by(OrganizationExpense.period_month, OrganizationExpense.created_at.desc())
    )
    
    expenses_with_creators = []
    for expense, creator in result.all():
        expenses_with_creators.append({
            "id": expense.id,
            "org_id": expense.org_id,
            "category": expense.category,
            "amount": expense.amount,
            "period_month": expense.period_month,
            "period_year": expense.period_year,
            "description": expense.description,
            "created_at": expense.created_at,
            "updated_at": expense.updated_at,
            "created_by": expense.created_by,
            "creator_name": creator.name,
            "creator_phone": creator.phone_number
        })
    
    return expenses_with_creators

# Archive fallback service functions (UPDATED for period_day)
async def list_statistics_with_users_archive_fallback(
    db: AsyncSession, 
    org_id: int,
    period_year: Optional[int] = None,
    period_month: Optional[int] = None, 
    period_day: Optional[int] = None
) -> Dict[str, Any]:
    """Get statistics with user information - WITH ARCHIVE FALLBACK (UPDATED for period_day)"""
    stats_with_users = await list_statistics_with_users(db, org_id, period_year, period_month, period_day)
    
    if stats_with_users:
        return {
            "data": stats_with_users,
            "source": "database",
            "period_year": period_year,
            "period_month": period_month,
            "period_day": period_day
        }
    
    # For archive fallback
    if period_month and period_year:
        archive_result = await get_employee_statistics_from_archive(
            org_id, period_month, period_year, period_day  # FIXED: Pass period_day parameter
        )
        if archive_result["data"]:
            return archive_result
    
    return {
        "data": [],
        "source": "none",
        "period_year": period_year,
        "period_month": period_month,
        "period_day": period_day
    }

async def list_commissions_with_users_archive_fallback(
    db: AsyncSession, 
    org_id: int, 
    period_month: Optional[int] = None, 
    period_year: Optional[int] = None
) -> Dict[str, Any]:
    """Get commissions with user information - WITH ARCHIVE FALLBACK"""
    commissions_with_users = await list_commissions_with_users(db, org_id, period_month, period_year)
    
    if commissions_with_users:
        return {
            "data": commissions_with_users,
            "source": "database",
            "period_month": period_month,
            "period_year": period_year
        }
    
    if period_month and period_year:
        archive_result = await get_employee_commissions_from_archive(org_id, period_month, period_year)
        if archive_result["data"]:
            return archive_result
    
    return {
        "data": [],
        "source": "none",
        "period_month": period_month,
        "period_year": period_year
    }

async def get_org_expenses_with_creators_archive_fallback(
    session: AsyncSession, 
    org_id: int, 
    year: int, 
    month: Optional[int] = None
) -> Dict[str, Any]:
    """Get organization expenses with creator information - WITH ARCHIVE FALLBACK"""
    expenses_with_creators = await get_org_expenses_with_creators(session, org_id, year, month)
    
    if expenses_with_creators:
        return {
            "data": expenses_with_creators,
            "source": "database",
            "period_month": month,
            "period_year": year
        }
    
    if month:
        archive_result = await get_organization_expenses_from_archive(org_id, month, year)
        if archive_result["data"]:
            return archive_result
    
    return {
        "data": [],
        "source": "none",
        "period_month": month,
        "period_year": year
    }

async def get_org_statistics_archive_fallback(
    db: AsyncSession, 
    org_id: int, 
    period_month: Optional[int] = None, 
    period_year: Optional[int] = None
) -> Dict[str, Any]:
    """Get organization statistics - WITH ARCHIVE FALLBACK"""
    org_stats = await get_org_statistics(db, org_id, period_month, period_year)
    
    if org_stats:
        return {
            "data": org_stats,
            "source": "database",
            "period_month": period_month,
            "period_year": period_year
        }
    
    if period_month and period_year:
        archive_result = await get_org_statistics_from_archive(org_id, period_month, period_year)
        if archive_result["data"]:
            return archive_result
    
    return {
        "data": [],
        "source": "none",
        "period_month": period_month,
        "period_year": period_year
    }

async def get_financial_summary_archive_fallback(
    db: AsyncSession,
    org_id: int,
    period_month: int,
    period_year: int
) -> Dict[str, Any]:
    """Get comprehensive financial summary - WITH ARCHIVE FALLBACK"""
    try:
        financial_summary = await get_organization_financial_summary(db, org_id, period_month, period_year)
        financial_summary['source'] = 'database'
        return financial_summary
    except Exception:
        pass
    
    archive_result = await get_financial_summary_from_archive(org_id, period_month, period_year)
    return archive_result

# ============================================================================
# EMPLOYEE STATISTICS ENDPOINTS (UPDATED for period_day)
# ============================================================================

@router.post("/employee", response_model=EmployeeStatisticResponse)
async def update_employee_statistics(
    org_id: int,
    data: StatisticsRequest = Body(...),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Update employee statistics - Requires org membership (UPDATED for period_day)"""
    try:
        stats = await create_or_update_statistics(
            db=db,
            user_id=data.user_id,
            org_id=org_id,
            period_year=data.period_year,
            period_month=data.period_month,
            period_day=data.period_day,
            orders_placed=data.orders_placed,
            total_sales=data.total_sales,
            deliveries_completed=data.deliveries_completed,
            orders_processed=data.orders_processed,
            commission_earned=data.commission_earned,
            updated_by=current_user["user_id"]
        )
        return EmployeeStatisticResponse.model_validate(stats)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to update statistics: {str(e)}")

@router.get("/employee", response_model=List[EmployeeStatisticsWithUserResponse])
async def get_employee_statistics_list(
    org_id: int,
    period_year: Optional[int] = Query(None),
    period_month: Optional[int] = Query(None),
    period_day: Optional[int] = Query(None),  # NEW PARAMETER
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get employee statistics for an organization with user info - WITH ARCHIVE FALLBACK (UPDATED for period_day)"""
    try:
        result = await list_statistics_with_users_archive_fallback(
            db=db,
            org_id=org_id,
            period_year=period_year,
            period_month=period_month,
            period_day=period_day
        )
        
        response_data = result["data"]
        for item in response_data:
            item["source"] = result["source"]
        
        return response_data
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch statistics: {str(e)}")

# ============================================================================
# EMPLOYEE-SPECIFIC ENDPOINTS (UPDATED for period_day)
# ============================================================================

@router.get("/employees/{employee_id}/salary")
async def get_employee_salary(
    org_id: int,
    employee_id: int,
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get employee salary information - Requires org membership"""
    try:
        salary = await get_salary_by_user_org(db, employee_id, org_id)
        if not salary:
            raise HTTPException(status_code=404, detail="Salary not found for this employee")
        
        user_result = await db.execute(
            select(User.name, User.phone_number).where(User.id == employee_id)
        )
        user_data = user_result.first()
        
        return {
            "salary": salary,
            "employee_name": user_data.name if user_data else "Unknown",
            "employee_phone": user_data.phone_number if user_data else "Unknown"
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch salary: {str(e)}")

@router.post("/employees/{employee_id}/salary")
async def set_employee_salary(
    org_id: int,
    employee_id: int,
    data: EmployeeSalaryRequest = Body(...),
    current_user: dict = Depends(org_permission_required("update_users")),
    db: AsyncSession = Depends(async_session)
):
    """Set or update employee salary - Requires update_users permission"""
    try:
        try:
            role_enum = OrgRole(data.role)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid role: {data.role}")

        salary = await create_or_update_salary(
            db=db,
            user_id=employee_id,
            org_id=org_id,
            role=role_enum,
            salary=data.base_salary,
            updated_by=current_user["user_id"],
            change_reason=data.change_reason
        )
        
        user_result = await db.execute(
            select(User.name, User.phone_number).where(User.id == employee_id)
        )
        user_data = user_result.first()
        
        return {
            "salary": salary,
            "employee_name": user_data.name if user_data else "Unknown",
            "employee_phone": user_data.phone_number if user_data else "Unknown"
        }
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to update salary: {str(e)}")

@router.get("/employees/{employee_id}/statistics", response_model=List[EmployeeStatisticsWithUserResponse])
async def get_employee_statistics_detail(
    org_id: int,
    employee_id: int,
    period_year: Optional[int] = Query(None),
    period_month: Optional[int] = Query(None),
    period_day: Optional[int] = Query(None),  # NEW PARAMETER
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get statistics for a specific employee with user info - WITH ARCHIVE FALLBACK (UPDATED for period_day)"""
    try:
        stats_with_users = await get_employee_statistics_with_user(
            db=db,
            user_id=employee_id,
            org_id=org_id,
            period_year=period_year,
            period_month=period_month,
            period_day=period_day
        )
        
        if stats_with_users:
            formatted_stats = []
            for stat_data in stats_with_users:
                formatted_stats.append({
                    "id": stat_data["statistics"].id,
                    "user_id": employee_id,
                    "org_id": org_id,
                    "period_year": stat_data["statistics"].period_year,
                    "period_month": stat_data["statistics"].period_month,
                    "period_day": stat_data["statistics"].period_day,
                    "orders_placed": stat_data["statistics"].orders_placed,
                    "total_sales": stat_data["statistics"].total_sales,
                    "deliveries_completed": stat_data["statistics"].deliveries_completed,
                    "orders_processed": stat_data["statistics"].orders_processed,
                    "commission_earned": stat_data["statistics"].commission_earned,
                    "updated_at": stat_data["statistics"].updated_at,
                    "employee_name": stat_data["employee_name"],
                    "employee_phone": stat_data["employee_phone"],
                    "source": "database"
                })
            return formatted_stats
        
        # Archive fallback for monthly aggregates
        if period_month and period_year and not period_day:
            archive_result = await get_employee_statistics_from_archive(
                org_id, period_month, period_year, None  # FIXED: Pass None for period_day
            )
            if archive_result["data"]:
                employee_archive_data = [
                    stat for stat in archive_result["data"] 
                    if stat.get("user_id") == employee_id
                ]
                for stat in employee_archive_data:
                    stat["source"] = "archive"
                return employee_archive_data
        
        return []
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch employee statistics: {str(e)}")

@router.get("/employees/{employee_id}/commission", response_model=List[EmployeeCommissionWithUserResponse])
async def get_employee_commissions(
    org_id: int,
    employee_id: int,
    period_month: Optional[int] = Query(None),
    period_year: Optional[int] = Query(None),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get commission data for a specific employee with user info - WITH ARCHIVE FALLBACK"""
    try:
        stats_with_users = await get_employee_statistics_with_user(
            db=db,
            user_id=employee_id,
            org_id=org_id,
            period_year=period_year,
            period_month=period_month,
            period_day=None
        )
        
        if stats_with_users:
            commissions_with_user = []
            for stat_data in stats_with_users:
                commissions_with_user.append({
                    "id": stat_data["statistics"].id,
                    "user_id": employee_id,
                    "org_id": org_id,
                    "period_month": stat_data["statistics"].period_month,
                    "period_year": stat_data["statistics"].period_year,
                    "commission_total": stat_data["statistics"].commission_earned,
                    "orders_completed": stat_data["statistics"].orders_processed,
                    "deliveries_completed": stat_data["statistics"].deliveries_completed,
                    "status": "pending",
                    "created_at": stat_data["statistics"].updated_at,
                    "updated_at": stat_data["statistics"].updated_at,
                    "employee_name": stat_data["employee_name"],
                    "employee_phone": stat_data["employee_phone"],
                    "source": "database"
                })
            return commissions_with_user
        
        if period_month and period_year:
            archive_result = await get_employee_commissions_from_archive(org_id, period_month, period_year)
            if archive_result["data"]:
                employee_archive_data = [
                    comm for comm in archive_result["data"] 
                    if comm.get("user_id") == employee_id
                ]
                for comm in employee_archive_data:
                    comm["source"] = "archive"
                return employee_archive_data
        
        return []
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch commissions: {str(e)}")

@router.post("/employees/{employee_id}/payroll")
async def calculate_employee_payroll(
    org_id: int,
    employee_id: int,
    data: EmployeePayrollRequest = Body(...),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Calculate total payroll (salary + commission) for an employee - Requires org membership"""
    try:
        salary_data = await get_salary_by_user_org(db, employee_id, org_id)
        if not salary_data:
            raise HTTPException(status_code=404, detail="Salary not found for this employee")

        user_result = await db.execute(
            select(User.name, User.phone_number).where(User.id == employee_id)
        )
        user_data = user_result.first()

        sales_data = await calculate_employee_sales_and_commission(
            db=db,
            user_id=employee_id,
            org_id=org_id,
            period_month=data.period_month,
            period_year=data.period_year,
            period_day=None,  # Monthly calculation for payroll
            commission_rate=0.1
        )

        commission_record = await create_or_update_commission(
            db=db,
            user_id=employee_id,
            org_id=org_id,
            period_month=data.period_month,
            period_year=data.period_year,
            commission_total=sales_data["commission_earned"],
            deliveries_completed=sales_data["deliveries_completed"],
            updated_by=current_user["user_id"]
        )

        total_payroll = salary_data.salary + sales_data["commission_earned"]

        return {
            "employee_id": employee_id,
            "employee_name": user_data.name if user_data else "Unknown",
            "employee_phone": user_data.phone_number if user_data else "Unknown",
            "period": f"{data.period_year}-{data.period_month:02d}",
            "base_salary": salary_data.salary,
            "commission_earned": sales_data["commission_earned"],
            "deliveries_completed": sales_data["deliveries_completed"],
            "total_sales_delivered": sales_data["delivery_sales"],
            "orders_placed": sales_data["orders_placed"],
            "sales_from_orders": sales_data["placed_sales"],
            "total_payroll": total_payroll,
            "commission_record": commission_record
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to calculate payroll: {str(e)}")

# ============================================================================
# COMMISSION ENDPOINTS
# ============================================================================

@router.post("/commission")
async def update_employee_commission(
    org_id: int,
    data: CommissionRequest = Body(...),
    current_user: dict = Depends(org_permission_required("update_orders")),
    db: AsyncSession = Depends(async_session)
):
    """Update employee commission data - Requires update_orders permission"""
    try:
        commission = await create_or_update_commission(
            db=db,
            user_id=data.user_id,
            org_id=org_id,
            period_month=data.period_month,
            period_year=data.period_year,
            commission_total=data.commission_total,
            orders_completed=data.orders_completed,
            deliveries_completed=data.deliveries_completed,
            updated_by=current_user["user_id"]
        )
        
        user_result = await db.execute(
            select(User.name, User.phone_number).where(User.id == data.user_id)
        )
        user_data = user_result.first()
        
        return {
            "commission": commission,
            "employee_name": user_data.name if user_data else "Unknown",
            "employee_phone": user_data.phone_number if user_data else "Unknown"
        }
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to update commission: {str(e)}")

@router.get("/commission", response_model=List[EmployeeCommissionWithUserResponse])
async def get_employee_commissions_list(
    org_id: int,
    period_month: Optional[int] = Query(None),
    period_year: Optional[int] = Query(None),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get commission data for an organization with user info - WITH ARCHIVE FALLBACK"""
    try:
        result = await list_commissions_with_users_archive_fallback(
            db=db,
            org_id=org_id,
            period_month=period_month,
            period_year=period_year
        )
        
        response_data = result["data"]
        for item in response_data:
            item["source"] = result["source"]
        
        return response_data
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch commissions: {str(e)}")

# ============================================================================
# ORGANIZATION STATISTICS ENDPOINTS
# ============================================================================

@router.post("/organization", response_model=OrganizationStatisticResponse)
async def update_organization_statistics(
    org_id: int,
    data: OrgStatsRequest = Body(...),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Update organization statistics - Requires org membership"""
    try:
        org_stats = await update_org_statistics(
            db=db,
            org_id=org_id,
            period_month=data.period_month,
            period_year=data.period_year,
            updated_by=current_user["user_id"]
        )
        return OrganizationStatisticResponse.model_validate(org_stats)
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to update organization statistics: {str(e)}")

@router.get("/organization", response_model=List[OrganizationStatisticWithSourceResponse])
async def get_organization_statistics_list(
    org_id: int,
    period_month: Optional[int] = Query(None),
    period_year: Optional[int] = Query(None),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get organization statistics - WITH ARCHIVE FALLBACK"""
    try:
        result = await get_org_statistics_archive_fallback(
            db=db,
            org_id=org_id,
            period_month=period_month,
            period_year=period_year
        )
        
        response_data = []
        for stat in result["data"]:
            stat_dict = OrganizationStatisticResponse.model_validate(stat).dict()
            stat_dict["source"] = result["source"]
            response_data.append(stat_dict)
        
        return response_data
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch organization statistics: {str(e)}")

# ============================================================================
# EXPENSE ENDPOINTS
# ============================================================================

@router.post("/expenses", response_model=OrganizationExpenseWithUserResponse)
async def create_organization_expense(
    org_id: int,
    data: ExpenseCreateRequest = Body(...),
    current_user: dict = Depends(org_permission_required("update_orders")),
    db: AsyncSession = Depends(async_session)
):
    """Create a new organization expense with creator info - Requires update_orders permission"""
    try:
        expense = await create_expense(
            session=db,
            org_id=org_id,
            category=data.category,
            amount=data.amount,
            month=data.period_month,
            year=data.period_year,
            created_by=current_user["user_id"],
            description=data.description
        )
        
        await update_organization_expense_totals(db, org_id, data.period_month, data.period_year, current_user["user_id"])
        
        user_result = await db.execute(
            select(User.name, User.phone_number).where(User.id == current_user["user_id"])
        )
        user_data = user_result.first()
        
        return {
            "id": expense.id,
            "org_id": expense.org_id,
            "category": expense.category,
            "amount": expense.amount,
            "period_month": expense.period_month,
            "period_year": expense.period_year,
            "description": expense.description,
            "created_at": expense.created_at,
            "updated_at": expense.updated_at,
            "created_by": expense.created_by,
            "creator_name": user_data.name if user_data else "Unknown",
            "creator_phone": user_data.phone_number if user_data else "Unknown",
            "source": "database"
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to create expense: {str(e)}")

@router.get("/expenses", response_model=List[OrganizationExpenseWithUserResponse])
async def get_organization_expenses_list(
    org_id: int,
    period_year: int = Query(...),
    period_month: Optional[int] = Query(None),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get organization expenses with creator info - WITH ARCHIVE FALLBACK"""
    try:
        result = await get_org_expenses_with_creators_archive_fallback(
            session=db,
            org_id=org_id,
            year=period_year,
            month=period_month
        )
        
        response_data = result["data"]
        for item in response_data:
            item["source"] = result["source"]
        
        return response_data
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch expenses: {str(e)}")

@router.get("/expenses/summary")
async def get_expense_summary(
    org_id: int,
    period_month: int = Query(...),
    period_year: int = Query(...),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get expense summary by category - Requires org membership"""
    try:
        summary = await get_expense_summary_by_category(
            session=db,
            org_id=org_id,
            month=period_month,
            year=period_year
        )
        return summary
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch expense summary: {str(e)}")

# ============================================================================
# FINANCIAL & DASHBOARD ENDPOINTS (UPDATED for period_day awareness)
# ============================================================================

@router.get("/financial-summary")
async def get_organization_financial_summary_endpoint(
    org_id: int,
    period_month: int = Query(...),
    period_year: int = Query(...),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get comprehensive financial summary for organization - WITH ARCHIVE FALLBACK"""
    try:
        financial_summary = await get_financial_summary_archive_fallback(
            db=db,
            org_id=org_id,
            period_month=period_month,
            period_year=period_year
        )
        return financial_summary
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch financial summary: {str(e)}")

@router.get("/dashboard")
async def get_dashboard_stats(
    org_id: int,
    period_year: Optional[int] = Query(None),
    period_month: Optional[int] = Query(None),
    period_day: Optional[int] = Query(None),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get comprehensive dashboard statistics - WITH ARCHIVE FALLBACK (UPDATED for period_day)"""
    try:
        now = datetime.utcnow()
        current_year = period_year or now.year
        current_month = period_month or now.month
        current_day = period_day
        
        # Organization stats (monthly only)
        org_stats_result = await get_org_statistics_archive_fallback(db, org_id, current_month, current_year)
        org_stats = org_stats_result["data"][0] if org_stats_result["data"] else None
        
        # Employee stats (daily or aggregated monthly)
        employee_stats_result = await list_statistics_with_users_archive_fallback(
            db, org_id, current_year, current_month, current_day
        )
        employee_stats = employee_stats_result["data"]
        
        # Commissions (monthly only)
        commissions_result = await list_commissions_with_users_archive_fallback(db, org_id, current_month, current_year)
        commissions = commissions_result["data"]
        
        # Expenses (monthly)
        expenses_result = await get_org_expenses_with_creators_archive_fallback(db, org_id, current_year, current_month)
        expenses = expenses_result["data"]
        
        return {
            "organization_stats": OrganizationStatisticWithSourceResponse.model_validate(org_stats) if org_stats else None,
            "employee_count": len(employee_stats),
            "employee_stats": employee_stats,
            "active_commissions": len([c for c in commissions if c["status"] == "pending"]),
            "commissions": commissions,
            "total_expenses": sum(exp["amount"] for exp in expenses),
            "expenses": expenses,
            "period": {
                "year": current_year,
                "month": current_month,
                "day": current_day
            },
            "data_source": org_stats_result["source"],
            "granularity": "daily" if current_day else "monthly"
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch dashboard statistics: {str(e)}")

# ============================================================================
# ADMINISTRATIVE ENDPOINTS
# ============================================================================

@router.post("/refresh", response_model=SuccessResponse)
async def refresh_statistics(
    org_id: int,
    period_month: int = Query(...),
    period_year: int = Query(...),
    current_user: dict = Depends(org_permission_required("read_employee_updates")),
    db: AsyncSession = Depends(async_session)
):
    """Manually refresh statistics for a period - Requires read_employee_updates permission"""
    try:
        org_stats = await update_org_statistics(db, org_id, period_month, period_year, current_user["user_id"])
        return SuccessResponse(
            message="Statistics refreshed successfully",
            data={
                "period": f"{period_year}-{period_month:02d}",
                "stats": OrganizationStatisticResponse.model_validate(org_stats)
            }
        )
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to refresh statistics: {str(e)}")

@router.get("/salaries")
async def list_organization_salaries(
    org_id: int,
    active_only: bool = Query(True),
    current_user: dict = Depends(org_permission_required("read_all_users")),
    db: AsyncSession = Depends(async_session)
):
    """List all salaries in the organization with user info - Includes ALL employees"""
    try:
        salaries = await list_salaries_with_users(db, org_id, active_only)
        return salaries
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch salaries: {str(e)}")

@router.get("/employees/{employee_id}/salary-history")
async def get_employee_salary_history(
    org_id: int,
    employee_id: int,
    limit: int = Query(50, ge=1, le=100),
    current_user: dict = Depends(org_permission_required("read_all_users")),
    db: AsyncSession = Depends(async_session)
):
    """Get salary change history for an employee - Requires read_all_users permission"""
    try:
        history = await get_salary_history(db, employee_id, org_id, limit)
        
        user_result = await db.execute(
            select(User.name, User.phone_number).where(User.id == employee_id)
        )
        user_data = user_result.first()
        
        return {
            "employee_id": employee_id,
            "employee_name": user_data.name if user_data else "Unknown",
            "employee_phone": user_data.phone_number if user_data else "Unknown",
            "salary_history": history
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch salary history: {str(e)}")