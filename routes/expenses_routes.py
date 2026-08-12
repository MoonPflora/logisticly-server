# routes/expense_routes.py
import asyncio
import logging
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, HTTPException, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from db import async_session
from db.organization_statistics_crud import (
    create_expense, get_expenses, get_expense_by_id,
    update_expense, delete_expense, get_org_expenses_by_period,
    update_organization_expense_totals, get_expense_summary_by_category,
    get_organization_financial_summary
)
from db.archive_crud import (
    get_organization_expenses_from_archive,
    get_financial_summary_from_archive
)
from schemas import SuccessResponse
from dependencies.security import org_permission_required, require_org_member
from pydantic import BaseModel

router = APIRouter(prefix="/orgs/{org_id}/expenses", tags=["expenses"])
logger = logging.getLogger(__name__)


# ---------------------------
# Pydantic Schemas
# ---------------------------
class ExpenseCreateRequest(BaseModel):
    category: str
    amount: float
    period_month: int
    period_year: int
    description: Optional[str] = None

class ExpenseUpdateRequest(BaseModel):
    category: Optional[str] = None
    amount: Optional[float] = None
    description: Optional[str] = None


# ---------------------------
# Financial Calculation Integration
# ---------------------------
async def trigger_expense_financial_calculation(org_id: int, period_month: int, period_year: int):
    """Trigger financial calculations in calc.py when expenses change"""
    try:
        from services.calc import recalculate_financials_for_period
        # Run in background - don't block expense response
        asyncio.create_task(recalculate_financials_for_period(org_id, period_month, period_year))
        logger.info(f"Triggered financial calculation for org {org_id}, period {period_year}-{period_month}")
    except ImportError as e:
        logger.warning(f"Financial calculation service not available: {e}")
    except Exception as e:
        logger.error(f"Financial calculation failed: {e}")


# ---------------------------
# Service Functions with Archive Fallback
# ---------------------------
async def get_expenses_with_archive_fallback(
    db: AsyncSession, 
    org_id: int, 
    period_month: int, 
    period_year: int
) -> Dict[str, Any]:
    """Get expenses with archive fallback"""
    try:
        # First try main database
        expenses = await get_expenses(db, org_id, period_month, period_year)
        if expenses:
            return {
                "data": expenses,
                "source": "database",
                "period_month": period_month,
                "period_year": period_year
            }
        
        # Fallback to archive
        archive_result = await get_organization_expenses_from_archive(org_id, period_month, period_year)
        return archive_result
        
    except Exception as e:
        logger.error(f"Error fetching expenses: {e}")
        return {
            "data": [],
            "source": "none",
            "period_month": period_month,
            "period_year": period_year
        }


# ---------------------------
# Expense Endpoints with Financial Calculation Triggers
# ---------------------------

@router.post("/", response_model=SuccessResponse)
async def create_expense_route(
    org_id: int,
    data: ExpenseCreateRequest,
    current_user: dict = Depends(org_permission_required("update_finances")),
    db: AsyncSession = Depends(async_session)
):
    """Create a new expense and automatically update organization statistics"""
    try:
        if data.amount <= 0:
            raise HTTPException(status_code=400, detail="Amount must be positive")

        # Create the expense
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

        # Automatically update organization statistics with new expense totals
        await update_organization_expense_totals(db, org_id, data.period_month, data.period_year, current_user["user_id"])

        # Trigger financial calculations for this period
        asyncio.create_task(trigger_expense_financial_calculation(org_id, data.period_month, data.period_year))

        return SuccessResponse(
            message="Expense created successfully",
            data={
                "expense_id": expense.id,
                "category": expense.category,
                "amount": expense.amount,
                "period": f"{data.period_year}-{data.period_month:02d}",
                "organization_stats_updated": True,
                "financial_calculations_triggered": True
            }
        )
        
    except Exception as e:
        await db.rollback()
        logger.error(f"Failed to create expense: {e}")
        raise HTTPException(status_code=500, detail="Failed to create expense")


@router.get("/", response_model=SuccessResponse)
async def list_expenses_route(
    org_id: int,
    period_month: int = Query(...),
    period_year: int = Query(...),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get expenses for a specific period with archive fallback"""
    try:
        result = await get_expenses_with_archive_fallback(db, org_id, period_month, period_year)
        
        return SuccessResponse(
            message=f"Found {len(result['data'])} expenses ({result['source']})",
            data={
                "expenses": [
                    {
                        "id": exp.id,
                        "category": exp.category,
                        "amount": exp.amount,
                        "description": exp.description,
                        "created_at": exp.created_at.isoformat(),
                        "created_by": exp.created_by
                    } for exp in result["data"]
                ],
                "period": f"{period_year}-{period_month:02d}",
                "total_amount": sum(exp.amount for exp in result["data"]),
                "source": result["source"]
            }
        )
        
    except Exception as e:
        logger.error(f"Failed to fetch expenses: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch expenses")


@router.get("/{expense_id}", response_model=SuccessResponse)
async def get_expense_route(
    org_id: int,
    expense_id: int,
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get a specific expense by ID"""
    try:
        expense = await get_expense_by_id(db, expense_id)
        if not expense or expense.org_id != org_id:
            raise HTTPException(status_code=404, detail="Expense not found")

        return SuccessResponse(
            message="Expense found",
            data={
                "id": expense.id,
                "category": expense.category,
                "amount": expense.amount,
                "period_month": expense.period_month,
                "period_year": expense.period_year,
                "description": expense.description,
                "created_at": expense.created_at.isoformat(),
                "created_by": expense.created_by
            }
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to fetch expense: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch expense")


@router.put("/{expense_id}", response_model=SuccessResponse)
async def update_expense_route(
    org_id: int,
    expense_id: int,
    data: ExpenseUpdateRequest,
    current_user: dict = Depends(org_permission_required("update_finances")),
    db: AsyncSession = Depends(async_session)
):
    """Update an expense and recalculate organization statistics"""
    try:
        expense = await get_expense_by_id(db, expense_id)
        if not expense or expense.org_id != org_id:
            raise HTTPException(status_code=404, detail="Expense not found")

        # Store old amount for financial calculation trigger
        old_amount = expense.amount
        
        # Update the expense
        updated_expense = await update_expense(
            session=db,
            expense=expense,
            updated_by=current_user["user_id"],
            **data.dict(exclude_unset=True)
        )

        # Recalculate organization statistics with updated expense totals
        await update_organization_expense_totals(db, org_id, expense.period_month, expense.period_year, current_user["user_id"])

        # Trigger financial calculations if amount changed
        if data.amount is not None and data.amount != old_amount:
            asyncio.create_task(trigger_expense_financial_calculation(org_id, expense.period_month, expense.period_year))

        return SuccessResponse(
            message="Expense updated successfully",
            data={
                "expense_id": updated_expense.id,
                "category": updated_expense.category,
                "amount": updated_expense.amount,
                "period": f"{expense.period_year}-{expense.period_month:02d}",
                "organization_stats_updated": True,
                "financial_calculations_triggered": data.amount is not None and data.amount != old_amount
            }
        )
        
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        logger.error(f"Failed to update expense: {e}")
        raise HTTPException(status_code=500, detail="Failed to update expense")


@router.delete("/{expense_id}", response_model=SuccessResponse)
async def delete_expense_route(
    org_id: int,
    expense_id: int,
    current_user: dict = Depends(org_permission_required("update_finances")),
    db: AsyncSession = Depends(async_session)
):
    """Delete an expense and recalculate organization statistics"""
    try:
        expense = await get_expense_by_id(db, expense_id)
        if not expense or expense.org_id != org_id:
            raise HTTPException(status_code=404, detail="Expense not found")

        # Store period info before deletion
        period_month = expense.period_month
        period_year = expense.period_year

        # Delete the expense
        success = await delete_expense(db, expense)
        if not success:
            raise HTTPException(status_code=500, detail="Failed to delete expense")

        # Recalculate organization statistics after deletion
        await update_organization_expense_totals(db, org_id, period_month, period_year, current_user["user_id"])

        # Trigger financial calculations for this period
        asyncio.create_task(trigger_expense_financial_calculation(org_id, period_month, period_year))

        return SuccessResponse(
            message="Expense deleted successfully",
            data={
                "expense_id": expense_id,
                "period": f"{period_year}-{period_month:02d}",
                "organization_stats_updated": True,
                "financial_calculations_triggered": True
            }
        )
        
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        logger.error(f"Failed to delete expense: {e}")
        raise HTTPException(status_code=500, detail="Failed to delete expense")


@router.get("/period/{year}", response_model=SuccessResponse)
async def get_expenses_by_year_route(
    org_id: int,
    year: int,
    month: Optional[int] = Query(None),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get expenses for a year or specific month with archive fallback"""
    try:
        if month:
            # Specific month
            result = await get_expenses_with_archive_fallback(db, org_id, month, year)
            expenses = result["data"]
            source = result["source"]
        else:
            # Entire year - get from main database only
            expenses = await get_org_expenses_by_period(db, org_id, year)
            source = "database"
        
        return SuccessResponse(
            message=f"Found {len(expenses)} expenses ({source})",
            data={
                "expenses": [
                    {
                        "id": exp.id,
                        "category": exp.category,
                        "amount": exp.amount,
                        "period_month": exp.period_month,
                        "period_year": exp.period_year,
                        "description": exp.description,
                        "created_at": exp.created_at.isoformat()
                    } for exp in expenses
                ],
                "period": f"{year}" + (f"-{month:02d}" if month else ""),
                "total_amount": sum(exp.amount for exp in expenses),
                "source": source
            }
        )
        
    except Exception as e:
        logger.error(f"Failed to fetch expenses: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch expenses")


@router.get("/summary/category", response_model=SuccessResponse)
async def get_expense_summary_route(
    org_id: int,
    period_month: int = Query(...),
    period_year: int = Query(...),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get expense summary by category for a specific period"""
    try:
        summary = await get_expense_summary_by_category(db, org_id, period_month, period_year)
        
        return SuccessResponse(
            message="Expense summary by category",
            data={
                "summary": summary,
                "period": f"{period_year}-{period_month:02d}",
                "total_expenses": sum(summary.values())
            }
        )
        
    except Exception as e:
        logger.error(f"Failed to fetch expense summary: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to fetch expense summary")


@router.get("/financial-summary", response_model=SuccessResponse)
async def get_financial_summary_route(
    org_id: int,
    period_month: int = Query(...),
    period_year: int = Query(...),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get comprehensive financial summary with archive fallback"""
    try:
        # First try main database
        try:
            financial_summary = await get_organization_financial_summary(db, org_id, period_month, period_year)
            financial_summary['source'] = 'database'
            return SuccessResponse(
                message="Financial summary retrieved",
                data=financial_summary
            )
        except Exception:
            pass
        
        # Fallback to archive
        archive_result = await get_financial_summary_from_archive(org_id, period_month, period_year)
        return SuccessResponse(
            message="Financial summary retrieved from archive",
            data=archive_result
        )
        
    except Exception as e:
        logger.error(f"Failed to fetch financial summary: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch financial summary")