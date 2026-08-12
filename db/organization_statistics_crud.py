from datetime import datetime
from typing import List, Optional, Dict, Any
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import and_
from sqlalchemy.exc import IntegrityError

from models import OrganizationExpense, OrganizationStatistic


# ---------------------
# ORGANIZATION EXPENSES
# ---------------------
async def create_expense(
    session: AsyncSession, 
    org_id: int, 
    category: str, 
    amount: float, 
    month: int, 
    year: int,
    created_by: int,
    description: Optional[str] = None
) -> OrganizationExpense:
    expense = OrganizationExpense(
        org_id=org_id,
        category=category,
        amount=amount,
        period_month=month,
        period_year=year,
        created_by=created_by,
        description=description
    )
    session.add(expense)
    try:
        await session.commit()
        await session.refresh(expense)
        return expense
    except IntegrityError:
        await session.rollback()
        raise ValueError("Failed to create expense")


async def get_expenses(
    session: AsyncSession, 
    org_id: int, 
    month: int, 
    year: int
) -> List[OrganizationExpense]:
    result = await session.execute(
        select(OrganizationExpense)
        .where(
            and_(
                OrganizationExpense.org_id == org_id,
                OrganizationExpense.period_month == month,
                OrganizationExpense.period_year == year
            )
        )
        .order_by(OrganizationExpense.created_at.desc())
    )
    return result.scalars().all()


async def get_expense_by_id(session: AsyncSession, expense_id: int) -> Optional[OrganizationExpense]:
    result = await session.execute(select(OrganizationExpense).where(OrganizationExpense.id == expense_id))
    return result.scalar_one_or_none()


async def update_expense(
    session: AsyncSession, 
    expense: OrganizationExpense, 
    updated_by: int,
    **kwargs
) -> OrganizationExpense:
    for key, value in kwargs.items():
        if hasattr(expense, key):
            setattr(expense, key, value)
    
    expense.updated_by = updated_by
    expense.updated_at = datetime.utcnow()
    
    session.add(expense)
    try:
        await session.commit()
        await session.refresh(expense)
        return expense
    except IntegrityError:
        await session.rollback()
        raise ValueError("Failed to update expense")


async def delete_expense(session: AsyncSession, expense: OrganizationExpense) -> bool:
    await session.delete(expense)
    try:
        await session.commit()
        return True
    except IntegrityError:
        await session.rollback()
        return False


async def get_org_expenses_by_period(
    session: AsyncSession, 
    org_id: int, 
    year: int, 
    month: Optional[int] = None
) -> List[OrganizationExpense]:
    conditions = [
        OrganizationExpense.org_id == org_id,
        OrganizationExpense.period_year == year
    ]
    if month is not None:
        conditions.append(OrganizationExpense.period_month == month)
    
    result = await session.execute(
        select(OrganizationExpense)
        .where(and_(*conditions))
        .order_by(OrganizationExpense.period_month, OrganizationExpense.created_at.desc())
    )
    return result.scalars().all()


async def get_expense_summary_by_category(
    session: AsyncSession, 
    org_id: int, 
    month: int, 
    year: int
) -> Dict[str, float]:
    expenses = await get_expenses(session, org_id, month, year)
    summary = {}
    for expense in expenses:
        category = expense.category or "Uncategorized"
        summary[category] = summary.get(category, 0.0) + expense.amount
    return summary


# ---------------------
# ORGANIZATION STATISTICS
# ---------------------
async def create_org_stat(
    session: AsyncSession, 
    org_id: int, 
    month: int, 
    year: int,
    updated_by: Optional[int] = None
) -> OrganizationStatistic:
    stat = OrganizationStatistic(
        org_id=org_id,
        period_month=month,
        period_year=year,
        updated_by=updated_by
    )
    session.add(stat)
    try:
        await session.commit()
        await session.refresh(stat)
        return stat
    except IntegrityError:
        await session.rollback()
        raise ValueError("Failed to create organization statistic")


async def get_org_stat(
    session: AsyncSession, 
    org_id: int, 
    month: int, 
    year: int
) -> Optional[OrganizationStatistic]:
    result = await session.execute(
        select(OrganizationStatistic)
        .where(
            and_(
                OrganizationStatistic.org_id == org_id,
                OrganizationStatistic.period_month == month,
                OrganizationStatistic.period_year == year
            )
        )
    )
    return result.scalar_one_or_none()


async def get_org_stats_by_period(
    session: AsyncSession, 
    org_id: int, 
    year: int, 
    month: Optional[int] = None
) -> List[OrganizationStatistic]:
    conditions = [
        OrganizationStatistic.org_id == org_id,
        OrganizationStatistic.period_year == year
    ]
    if month is not None:
        conditions.append(OrganizationStatistic.period_month == month)
    
    result = await session.execute(
        select(OrganizationStatistic)
        .where(and_(*conditions))
        .order_by(OrganizationStatistic.period_month.desc())
    )
    return result.scalars().all()


async def update_org_stat(
    session: AsyncSession, 
    stat: OrganizationStatistic, 
    updated_by: int,
    **kwargs
) -> OrganizationStatistic:
    for key, value in kwargs.items():
        if hasattr(stat, key):
            setattr(stat, key, value)
    
    stat.updated_by = updated_by
    stat.updated_at = datetime.utcnow()
    
    session.add(stat)
    try:
        await session.commit()
        await session.refresh(stat)
        return stat
    except IntegrityError:
        await session.rollback()
        raise ValueError("Failed to update organization statistic")


async def get_or_create_org_stat(
    session: AsyncSession, 
    org_id: int, 
    month: int, 
    year: int,
    updated_by: Optional[int] = None
) -> OrganizationStatistic:
    stat = await get_org_stat(session, org_id, month, year)
    if not stat:
        stat = await create_org_stat(session, org_id, month, year, updated_by)
    return stat


# ---------------------
# FINANCIAL SUMMARY
# ---------------------
async def get_organization_financial_summary(
    session: AsyncSession,
    org_id: int,
    month: int,
    year: int
) -> Dict[str, Any]:
    org_stat = await get_org_stat(session, org_id, month, year)
    expenses = await get_expenses(session, org_id, month, year)
    total_expenses = sum(exp.amount for exp in expenses)
    expense_summary = await get_expense_summary_by_category(session, org_id, month, year)
    
    if not org_stat:
        return {
            "total_sales": 0.0,
            "total_orders": 0,
            "total_commissions": 0.0,
            "total_salaries_paid": 0.0,
            "total_expenses": total_expenses,
            "net_profit": -total_expenses,
            "expense_breakdown": expense_summary,
            "period": f"{year}-{month:02d}",
            "data_granularity": "monthly"
        }
    
    return {
        "total_sales": org_stat.total_sales or 0.0,
        "total_orders": org_stat.total_orders or 0,
        "total_commissions": org_stat.total_commissions or 0.0,
        "total_salaries_paid": org_stat.total_salaries_paid or 0.0,
        "total_expenses": total_expenses,
        "net_profit": (org_stat.net_profit or 0.0) - total_expenses,
        "expense_breakdown": expense_summary,
        "period": f"{year}-{month:02d}",
        "data_granularity": "monthly"
    }


async def update_organization_expense_totals(
    session: AsyncSession,
    org_id: int,
    month: int,
    year: int,
    updated_by: int
) -> Optional[OrganizationStatistic]:
    expense_summary = await get_expense_summary_by_category(session, org_id, month, year)
    stat = await get_or_create_org_stat(session, org_id, month, year, updated_by)
    
    if stat:
        stat.fuel_spending = expense_summary.get("fuel", 0.0)
        stat.repair_spending = expense_summary.get("repair", 0.0)
        stat.utility_spending = expense_summary.get("utility", 0.0)
        stat.other_expenses = expense_summary.get("other", 0.0) + expense_summary.get("Uncategorized", 0.0)
        
        total_expenses = stat.fuel_spending + stat.repair_spending + stat.utility_spending + stat.other_expenses
        stat.net_profit = (stat.total_sales or 0.0) - (stat.total_commissions or 0.0) - (stat.total_salaries_paid or 0.0) - total_expenses
        stat.updated_by = updated_by
        
        try:
            await session.commit()
            await session.refresh(stat)
            return stat
        except IntegrityError:
            await session.rollback()
            return None
    
    return stat