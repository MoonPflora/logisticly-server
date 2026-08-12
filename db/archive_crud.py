# db/archive_crud.py
import os
import sqlite3
import json
from datetime import datetime
from typing import Dict, Any, List, Optional
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_

from models import (
    OrganizationStatistic, EmployeeStatistic, EmployeeCommission, 
    OrganizationExpense, Organization, User, EmployeeSalary
)

class ArchiveManager:
    def __init__(self, base_path: str = "statistics"):
        self.base_path = base_path
        Path(base_path).mkdir(exist_ok=True)
    
    def get_archive_path(self, org_id: int, year: int, month: int) -> str:
        """Get path for archive file: statistics/org_1/2024_01.db"""
        month_str = f"{year}_{month:02d}"
        folder = os.path.join(self.base_path, f"org_{org_id}")
        Path(folder).mkdir(parents=True, exist_ok=True)
        return os.path.join(folder, f"{month_str}.db")
    
    def archive_exists(self, org_id: int, year: int, month: int) -> bool:
        """Check if archive file exists for given period."""
        archive_path = self.get_archive_path(org_id, year, month)
        return os.path.exists(archive_path)
    
    def load_archive_data(self, org_id: int, year: int, month: int) -> Dict[str, Any]:
        """Load archived data from SQLite file."""
        archive_path = self.get_archive_path(org_id, year, month)
        if not os.path.exists(archive_path):
            raise FileNotFoundError(f"Archive not found for {year}-{month:02d}")
        
        conn = sqlite3.connect(archive_path)
        try:
            data = {}
            
            # Load metadata
            cursor = conn.execute("SELECT key, value FROM metadata")
            data['metadata'] = {row[0]: self._parse_value(row[1]) for row in cursor.fetchall()}
            
            # Load organization statistics
            cursor = conn.execute("SELECT data FROM organization_statistics")
            data['organization_statistics'] = [json.loads(row[0]) for row in cursor.fetchall()]
            
            # Load employee statistics
            cursor = conn.execute("SELECT data FROM employee_statistics")
            data['employee_statistics'] = [json.loads(row[0]) for row in cursor.fetchall()]
            
            # Load employee commissions
            cursor = conn.execute("SELECT data FROM employee_commissions")
            data['employee_commissions'] = [json.loads(row[0]) for row in cursor.fetchall()]
            
            # Load organization expenses
            cursor = conn.execute("SELECT data FROM organization_expenses")
            data['organization_expenses'] = [json.loads(row[0]) for row in cursor.fetchall()]
            
            return data
            
        finally:
            conn.close()
    
    def _parse_value(self, value: str):
        """Parse string value back to appropriate type."""
        try:
            return json.loads(value)
        except:
            return value

    async def create_archive(self, db: AsyncSession, org_id: int, year: int, month: int) -> str:
        """Create archive file for a specific period."""
        archive_data = await self._gather_month_data(db, org_id, year, month)
        archive_path = self.get_archive_path(org_id, year, month)
        
        self._save_to_sqlite(archive_path, archive_data)
        return archive_path
    
    async def _gather_month_data(self, db: AsyncSession, org_id: int, year: int, month: int) -> Dict[str, Any]:
        """Gather all relevant data for the month."""
        # Get organization info
        org_result = await db.execute(
            select(Organization).where(Organization.id == org_id)
        )
        org = org_result.scalar_one_or_none()
        
        # Get organization statistics
        org_stats_result = await db.execute(
            select(OrganizationStatistic).where(
                and_(
                    OrganizationStatistic.org_id == org_id,
                    OrganizationStatistic.period_year == year,
                    OrganizationStatistic.period_month == month
                )
            )
        )
        org_stats = org_stats_result.scalars().all()
        
        # Get employee statistics with user info (for the entire month)
        emp_stats_result = await db.execute(
            select(EmployeeStatistic, User).join(
                User, EmployeeStatistic.user_id == User.id
            ).where(
                and_(
                    EmployeeStatistic.org_id == org_id,
                    EmployeeStatistic.period_year == year,
                    EmployeeStatistic.period_month == month
                )
            )
        )
        
        # Get employee commissions with user info
        emp_commissions_result = await db.execute(
            select(EmployeeCommission, User).join(
                User, EmployeeCommission.user_id == User.id
            ).where(
                and_(
                    EmployeeCommission.org_id == org_id,
                    EmployeeCommission.period_year == year,
                    EmployeeCommission.period_month == month
                )
            )
        )
        
        # Get organization expenses with creator info
        expenses_result = await db.execute(
            select(OrganizationExpense, User).join(
                User, OrganizationExpense.created_by == User.id
            ).where(
                and_(
                    OrganizationExpense.org_id == org_id,
                    OrganizationExpense.period_year == year,
                    OrganizationExpense.period_month == month
                )
            )
        )
        
        return {
            "metadata": {
                "org_id": org_id,
                "org_name": org.name if org else "Unknown",
                "period_month": month,
                "period_year": year,
                "archived_at": datetime.utcnow().isoformat(),
                "data_version": "1.1",  # Updated version for period_day
                "granularity": {
                    "organization_statistics": "monthly",
                    "employee_statistics": "daily",  # Now daily granularity
                    "employee_commissions": "monthly",
                    "organization_expenses": "monthly"
                }
            },
            "organization_statistics": [
                {
                    "id": stat.id,
                    "org_id": stat.org_id,
                    "period_month": stat.period_month,
                    "period_year": stat.period_year,
                    "total_sales": stat.total_sales,
                    "total_orders": stat.total_orders,
                    "processed_orders": stat.processed_orders,
                    "cancelled_orders": stat.cancelled_orders,
                    "fuel_spending": stat.fuel_spending,
                    "repair_spending": stat.repair_spending,
                    "utility_spending": stat.utility_spending,
                    "other_expenses": stat.other_expenses,
                    "total_salaries_paid": stat.total_salaries_paid,
                    "total_commissions": stat.total_commissions,
                    "net_profit": stat.net_profit,
                    "updated_at": stat.updated_at.isoformat() if stat.updated_at else None,
                    "updated_by": stat.updated_by
                }
                for stat in org_stats
            ],
            "employee_statistics": [
                {
                    "id": stat.id,
                    "user_id": stat.user_id,
                    "org_id": stat.org_id,
                    "period_year": stat.period_year,
                    "period_month": stat.period_month,
                    "period_day": stat.period_day,  # NEW: Added period_day
                    "orders_placed": stat.orders_placed,
                    "total_sales": stat.total_sales,
                    "deliveries_completed": stat.deliveries_completed,
                    "orders_processed": stat.orders_processed,
                    "commission_earned": stat.commission_earned,
                    "updated_at": stat.updated_at.isoformat() if stat.updated_at else None,
                    "employee_name": user.name,
                    "employee_phone": user.phone_number
                }
                for stat, user in emp_stats_result
            ],
            "employee_commissions": [
                {
                    "id": comm.id,
                    "user_id": comm.user_id,
                    "org_id": comm.org_id,
                    "period_month": comm.period_month,
                    "period_year": comm.period_year,
                    "commission_total": comm.commission_total,
                    "orders_completed": comm.orders_completed,
                    "deliveries_completed": comm.deliveries_completed,
                    "status": comm.status,
                    "created_at": comm.created_at.isoformat() if comm.created_at else None,
                    "updated_at": comm.updated_at.isoformat() if comm.updated_at else None,
                    "employee_name": user.name,
                    "employee_phone": user.phone_number
                }
                for comm, user in emp_commissions_result
            ],
            "organization_expenses": [
                {
                    "id": exp.id,
                    "org_id": exp.org_id,
                    "category": exp.category,
                    "amount": exp.amount,
                    "period_month": exp.period_month,
                    "period_year": exp.period_year,
                    "description": exp.description,
                    "created_at": exp.created_at.isoformat() if exp.created_at else None,
                    "updated_at": exp.updated_at.isoformat() if exp.updated_at else None,
                    "created_by": exp.created_by,
                    "creator_name": user.name,
                    "creator_phone": user.phone_number
                }
                for exp, user in expenses_result
            ]
        }
    
    def _save_to_sqlite(self, archive_path: str, data: Dict[str, Any]):
        """Save data to SQLite database with proper schema."""
        conn = sqlite3.connect(archive_path)
        try:
            # Create tables
            conn.execute('''
                CREATE TABLE IF NOT EXISTS metadata (
                    key TEXT PRIMARY KEY,
                    value TEXT
                )
            ''')
            
            conn.execute('''
                CREATE TABLE IF NOT EXISTS organization_statistics (
                    id INTEGER PRIMARY KEY,
                    data JSON
                )
            ''')
            
            conn.execute('''
                CREATE TABLE IF NOT EXISTS employee_statistics (
                    id INTEGER PRIMARY KEY,
                    data JSON
                )
            ''')
            
            conn.execute('''
                CREATE TABLE IF NOT EXISTS employee_commissions (
                    id INTEGER PRIMARY KEY,
                    data JSON
                )
            ''')
            
            conn.execute('''
                CREATE TABLE IF NOT EXISTS organization_expenses (
                    id INTEGER PRIMARY KEY,
                    data JSON
                )
            ''')
            
            # Clear existing data
            conn.execute("DELETE FROM metadata")
            conn.execute("DELETE FROM organization_statistics")
            conn.execute("DELETE FROM employee_statistics")
            conn.execute("DELETE FROM employee_commissions")
            conn.execute("DELETE FROM organization_expenses")
            
            # Insert metadata
            for key, value in data['metadata'].items():
                conn.execute(
                    "INSERT INTO metadata (key, value) VALUES (?, ?)",
                    (key, json.dumps(value) if isinstance(value, (dict, list)) else str(value))
                )
            
            # Insert organization statistics
            for stat in data['organization_statistics']:
                conn.execute(
                    "INSERT INTO organization_statistics (id, data) VALUES (?, ?)",
                    (stat['id'], json.dumps(stat))
                )
            
            # Insert employee statistics
            for stat in data['employee_statistics']:
                conn.execute(
                    "INSERT INTO employee_statistics (id, data) VALUES (?, ?)",
                    (stat['id'], json.dumps(stat))
                )
            
            # Insert employee commissions
            for comm in data['employee_commissions']:
                conn.execute(
                    "INSERT INTO employee_commissions (id, data) VALUES (?, ?)",
                    (comm['id'], json.dumps(comm))
                )
            
            # Insert organization expenses
            for exp in data['organization_expenses']:
                conn.execute(
                    "INSERT INTO organization_expenses (id, data) VALUES (?, ?)",
                    (exp['id'], json.dumps(exp))
                )
            
            conn.commit()
            
        finally:
            conn.close()

# Create global archive manager instance
archive_manager = ArchiveManager()

# ---------------------
# ARCHIVE CRUD FUNCTIONS
# ---------------------

async def get_org_statistics_from_archive(
    org_id: int, 
    period_month: int, 
    period_year: int
) -> Dict[str, Any]:
    """Get organization statistics from archive."""
    try:
        archive_data = archive_manager.load_archive_data(org_id, period_year, period_month)
        return {
            "data": archive_data.get('organization_statistics', []),
            "source": "archive",
            "period_month": period_month,
            "period_year": period_year
        }
    except FileNotFoundError:
        return {
            "data": [],
            "source": "none",
            "period_month": period_month,
            "period_year": period_year,
            "error": f"No archive found for {period_year}-{period_month:02d}"
        }

async def get_employee_statistics_from_archive(
    org_id: int, 
    period_month: int, 
    period_year: int,
    period_day: Optional[int] = None  # NEW: Added optional period_day
) -> Dict[str, Any]:
    """Get employee statistics from archive."""
    try:
        archive_data = archive_manager.load_archive_data(org_id, period_year, period_month)
        all_stats = archive_data.get('employee_statistics', [])
        
        # Filter by day if specified
        if period_day is not None:
            all_stats = [stat for stat in all_stats if stat.get('period_day') == period_day]
        
        return {
            "data": all_stats,
            "source": "archive",
            "period_month": period_month,
            "period_year": period_year,
            "period_day": period_day
        }
    except FileNotFoundError:
        return {
            "data": [],
            "source": "none",
            "period_month": period_month,
            "period_year": period_year,
            "error": f"No archive found for {period_year}-{period_month:02d}"
        }

async def get_employee_commissions_from_archive(
    org_id: int, 
    period_month: int, 
    period_year: int
) -> Dict[str, Any]:
    """Get employee commissions from archive."""
    try:
        archive_data = archive_manager.load_archive_data(org_id, period_year, period_month)
        return {
            "data": archive_data.get('employee_commissions', []),
            "source": "archive",
            "period_month": period_month,
            "period_year": period_year
        }
    except FileNotFoundError:
        return {
            "data": [],
            "source": "none",
            "period_month": period_month,
            "period_year": period_year,
            "error": f"No archive found for {period_year}-{period_month:02d}"
        }

async def get_organization_expenses_from_archive(
    org_id: int, 
    period_month: int, 
    period_year: int
) -> Dict[str, Any]:
    """Get organization expenses from archive."""
    try:
        archive_data = archive_manager.load_archive_data(org_id, period_year, period_month)
        return {
            "data": archive_data.get('organization_expenses', []),
            "source": "archive",
            "period_month": period_month,
            "period_year": period_year
        }
    except FileNotFoundError:
        return {
            "data": [],
            "source": "none",
            "period_month": period_month,
            "period_year": period_year,
            "error": f"No archive found for {period_year}-{period_month:02d}"
        }

async def get_daily_employee_statistics_from_archive(
    org_id: int,
    period_year: int,
    period_month: int,
    period_day: int
) -> Dict[str, Any]:
    """Get employee statistics for a specific day from archive."""
    try:
        archive_data = archive_manager.load_archive_data(org_id, period_year, period_month)
        all_stats = archive_data.get('employee_statistics', [])
        
        # Filter by day
        daily_stats = [stat for stat in all_stats if stat.get('period_day') == period_day]
        
        return {
            "data": daily_stats,
            "source": "archive",
            "period_year": period_year,
            "period_month": period_month,
            "period_day": period_day,
            "total_employees": len(daily_stats),
            "total_sales": sum(stat.get('total_sales', 0) for stat in daily_stats),
            "total_orders": sum(stat.get('orders_placed', 0) for stat in daily_stats),
            "total_deliveries": sum(stat.get('deliveries_completed', 0) for stat in daily_stats)
        }
    except FileNotFoundError:
        return {
            "data": [],
            "source": "none",
            "period_year": period_year,
            "period_month": period_month,
            "period_day": period_day,
            "error": f"No archive found for {period_year}-{period_month:02d}"
        }

async def aggregate_daily_stats_from_archive(
    org_id: int,
    period_year: int,
    period_month: int
) -> Dict[str, Any]:
    """Aggregate daily statistics to monthly totals from archive."""
    try:
        archive_data = archive_manager.load_archive_data(org_id, period_year, period_month)
        all_stats = archive_data.get('employee_statistics', [])
        
        # Aggregate by user
        aggregated = {}
        for stat in all_stats:
            user_id = stat.get('user_id')
            if user_id not in aggregated:
                aggregated[user_id] = {
                    "user_id": user_id,
                    "employee_name": stat.get('employee_name'),
                    "employee_phone": stat.get('employee_phone'),
                    "total_orders": 0,
                    "total_sales": 0.0,
                    "total_deliveries": 0,
                    "total_commission": 0.0,
                    "days_worked": 0
                }
            
            user_stats = aggregated[user_id]
            user_stats["total_orders"] += stat.get('orders_placed', 0)
            user_stats["total_sales"] += stat.get('total_sales', 0.0)
            user_stats["total_deliveries"] += stat.get('deliveries_completed', 0)
            user_stats["total_commission"] += stat.get('commission_earned', 0.0)
            if any([
                stat.get('orders_placed', 0) > 0,
                stat.get('total_sales', 0) > 0,
                stat.get('deliveries_completed', 0) > 0
            ]):
                user_stats["days_worked"] += 1
        
        return {
            "data": list(aggregated.values()),
            "source": "archive",
            "period_year": period_year,
            "period_month": period_month,
            "total_employees": len(aggregated)
        }
    except FileNotFoundError:
        return {
            "data": [],
            "source": "none",
            "period_year": period_year,
            "period_month": period_month,
            "error": f"No archive found for {period_year}-{period_month:02d}"
        }

async def get_financial_summary_from_archive(
    org_id: int, 
    period_month: int, 
    period_year: int
) -> Dict[str, Any]:
    """Get comprehensive financial summary from archive."""
    try:
        archive_data = archive_manager.load_archive_data(org_id, period_year, period_month)
        
        org_stats = archive_data.get('organization_statistics', [{}])[0] if archive_data.get('organization_statistics') else {}
        expenses = archive_data.get('organization_expenses', [])
        employee_stats = archive_data.get('employee_statistics', [])
        
        total_expenses = sum(exp.get('amount', 0) for exp in expenses)
        expense_summary = {}
        for exp in expenses:
            category = exp.get('category', 'Uncategorized')
            expense_summary[category] = expense_summary.get(category, 0.0) + exp.get('amount', 0.0)
        
        # Calculate daily activity from employee statistics
        daily_activity = {}
        for stat in employee_stats:
            day = stat.get('period_day')
            if day:
                if day not in daily_activity:
                    daily_activity[day] = {
                        "day": day,
                        "total_sales": 0.0,
                        "total_orders": 0,
                        "active_employees": 0
                    }
                daily_activity[day]["total_sales"] += stat.get('total_sales', 0.0)
                daily_activity[day]["total_orders"] += stat.get('orders_placed', 0)
                daily_activity[day]["active_employees"] += 1
        
        return {
            "total_sales": org_stats.get('total_sales', 0.0),
            "total_orders": org_stats.get('total_orders', 0),
            "total_commissions": org_stats.get('total_commissions', 0.0),
            "total_salaries_paid": org_stats.get('total_salaries_paid', 0.0),
            "total_expenses": total_expenses,
            "net_profit": org_stats.get('net_profit', 0.0),
            "expense_breakdown": expense_summary,
            "daily_activity": sorted(daily_activity.values(), key=lambda x: x['day']),
            "period": f"{period_year}-{period_month:02d}",
            "source": "archive",
            "data_version": archive_data.get('metadata', {}).get('data_version', '1.0')
        }
    except FileNotFoundError:
        return {
            "error": f"No archive found for period {period_year}-{period_month:02d}",
            "source": "none",
            "period": f"{period_year}-{period_month:02d}"
        }

async def create_month_archive(db: AsyncSession, org_id: int, year: int, month: int) -> str:
    """Create archive for a specific month."""
    return await archive_manager.create_archive(db, org_id, year, month)

async def archive_exists(org_id: int, year: int, month: int) -> bool:
    """Check if archive exists for given period."""
    return archive_manager.archive_exists(org_id, year, month)

async def list_available_archives(org_id: int) -> List[Dict[str, int]]:
    """List all available archives for an organization."""
    archives = []
    org_folder = os.path.join(archive_manager.base_path, f"org_{org_id}")
    
    if os.path.exists(org_folder):
        for filename in os.listdir(org_folder):
            if filename.endswith('.db'):
                try:
                    # Extract year and month from filename (format: YYYY_MM.db)
                    year_str, month_str = filename.replace('.db', '').split('_')
                    archives.append({
                        "year": int(year_str),
                        "month": int(month_str),
                        "filename": filename
                    })
                except ValueError:
                    continue
    
    return sorted(archives, key=lambda x: (x['year'], x['month']), reverse=True)