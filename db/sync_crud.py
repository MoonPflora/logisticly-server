from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import and_
from sqlalchemy.exc import SQLAlchemyError
from models import (
    OrgSyncState, User, Product, Order, EmployeeSalary, EmployeeStatistic, 
    EmployeeCommission, OrganizationStatistic, OrganizationExpense,
    EmployeeSalaryHistory, EmployeeSalaryAudit, OrganizationExpenseAudit,
    Organization
)
from typing import List, Optional, Dict, Any


async def get_sync_hashes(
    db: AsyncSession, 
    org_id: str, 
    table_names: List[str]
) -> Dict[str, str]:
    """Get master hashes for multiple tables"""
    try:
        result = await db.execute(
            select(OrgSyncState)
            .where(
                and_(
                    OrgSyncState.org_id == org_id,
                    OrgSyncState.table_name.in_(table_names)
                )
            )
        )
        states = result.scalars().all()
        
        return {state.table_name: state.master_hash for state in states}
    except SQLAlchemyError:
        return {}


async def get_token_strings(
    db: AsyncSession, 
    org_id: str, 
    table_names: List[str]
) -> Dict[str, str]:
    """Get token strings for multiple tables"""
    try:
        result = await db.execute(
            select(OrgSyncState)
            .where(
                and_(
                    OrgSyncState.org_id == org_id,
                    OrgSyncState.table_name.in_(table_names)
                )
            )
        )
        states = result.scalars().all()
        
        return {state.table_name: state.token_string for state in states}
    except SQLAlchemyError:
        return {}


async def get_table_data(
    db: AsyncSession, 
    org_id: str, 
    table_name: str, 
    ids: List[int]
) -> List[Any]:
    """Get specific rows from a table by IDs"""
    try:
        if table_name == "users":
            result = await db.execute(
                select(User)
                .where(User.id.in_(ids))
            )
        elif table_name == "products":
            result = await db.execute(
                select(Product)
                .where(
                    and_(
                        Product.org_id == int(org_id),
                        Product.id.in_(ids)
                    )
                )
            )
        elif table_name == "orders":
            result = await db.execute(
                select(Order)
                .where(
                    and_(
                        Order.org_id == int(org_id),
                        Order.id.in_(ids)
                    )
                )
            )
        elif table_name == "employee_salaries":
            result = await db.execute(
                select(EmployeeSalary)
                .where(
                    and_(
                        EmployeeSalary.org_id == int(org_id),
                        EmployeeSalary.id.in_(ids)
                    )
                )
            )
        elif table_name == "employee_statistics":
            result = await db.execute(
                select(EmployeeStatistic)
                .where(
                    and_(
                        EmployeeStatistic.org_id == int(org_id),
                        EmployeeStatistic.id.in_(ids)
                    )
                )
            )
        elif table_name == "employee_commission":
            result = await db.execute(
                select(EmployeeCommission)
                .where(
                    and_(
                        EmployeeCommission.org_id == int(org_id),
                        EmployeeCommission.id.in_(ids)
                    )
                )
            )
        elif table_name == "organization_statistics":
            result = await db.execute(
                select(OrganizationStatistic)
                .where(
                    and_(
                        OrganizationStatistic.org_id == int(org_id),
                        OrganizationStatistic.id.in_(ids)
                    )
                )
            )
        elif table_name == "organization_expenses":
            result = await db.execute(
                select(OrganizationExpense)
                .where(
                    and_(
                        OrganizationExpense.org_id == int(org_id),
                        OrganizationExpense.id.in_(ids)
                    )
                )
            )
        elif table_name == "employee_salary_history":
            result = await db.execute(
                select(EmployeeSalaryHistory)
                .where(
                    and_(
                        EmployeeSalaryHistory.org_id == int(org_id),
                        EmployeeSalaryHistory.id.in_(ids)
                    )
                )
            )
        elif table_name == "employee_salary_audit":
            result = await db.execute(
                select(EmployeeSalaryAudit)
                .where(
                    and_(
                        EmployeeSalaryAudit.org_id == int(org_id),
                        EmployeeSalaryAudit.id.in_(ids)
                    )
                )
            )
        elif table_name == "organization_expense_audit":
            result = await db.execute(
                select(OrganizationExpenseAudit)
                .where(
                    and_(
                        OrganizationExpenseAudit.org_id == int(org_id),
                        OrganizationExpenseAudit.id.in_(ids)
                    )
                )
            )
        elif table_name == "organizations":
            result = await db.execute(
                select(Organization)
                .where(Organization.id.in_(ids))
            )
        else:
            return []
            
        return result.scalars().all()
    except SQLAlchemyError:
        return []


async def get_sync_state(
    db: AsyncSession,
    org_id: str,
    table_name: str
) -> Optional[OrgSyncState]:
    """Get specific sync state"""
    try:
        result = await db.execute(
            select(OrgSyncState)
            .where(
                and_(
                    OrgSyncState.org_id == org_id,
                    OrgSyncState.table_name == table_name
                )
            )
        )
        return result.scalar_one_or_none()
    except SQLAlchemyError:
        return None


# View-based table mappings for efficient sync
VIEW_TABLES = {
    "home": ["users", "products", "orders", "organization_statistics"],
    "user": ["users", "employee_salaries", "employee_statistics", "employee_commission"],
    "admin": [
        "users", "organizations", "employee_salaries", "organization_expenses", 
        "organization_statistics", "employee_commission", "employee_salary_audit"
    ],
    "owner": [
        "organizations", "organization_expenses", "organization_statistics", 
        "employee_salaries", "organization_expense_audit"
    ],
    "dispatcher": ["orders", "users", "products", "employee_statistics"],
    "driver": ["orders", "products", "employee_commission"],
    "operator": ["products", "orders", "employee_statistics"]
}