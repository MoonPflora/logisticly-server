# services/calc.py
import logging
from datetime import datetime
from typing import Optional, Dict, Any
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import and_

from db import async_session
from models import (
    Order,
    EmployeeStatistic,
    EmployeeCommission,
    OrganizationStatistic,
    EmployeeSalary,
    UserOrganization,
)
from db.order_crud import get_order_by_id
from db.audit_crud import (
    create_or_update_statistics,  # CHANGED: was update_statistics
    create_or_update_commission,  # CHANGED: was get_or_create_org_stat? Actually this is correct
    get_or_create_org_stat,
    get_employee_statistics,  # ADDED
    get_employee_commission,  # ADDED
)

logger = logging.getLogger(__name__)


class FinancialCalculator:
    """Handles financial calculations for completed orders"""

    async def recalculate_order_financials(self, order_id: int) -> bool:
        try:
            async with async_session() as db:
                order = await get_order_by_id(db, order_id)
                if not order:
                    logger.error(f"Order {order_id} not found")
                    return False

                if order.status.value != "completed":
                    logger.warning(f"Order {order_id} not completed")
                    return False

                current_date = datetime.utcnow()
                period_year = current_date.year
                period_month = current_date.month
                period_day = current_date.day

                await self._calculate_order_impact(
                    db,
                    order,
                    period_year,
                    period_month,
                    period_day,
                )

                logger.info(f"Financials recalculated for order {order_id}")
                return True

        except Exception as e:
            logger.error(f"Financial calculation failed for order {order_id}: {e}")
            return False

    async def _get_employee_salary_and_commission(
        self,
        db: AsyncSession,
        user_id: int,
        org_id: int,
    ) -> Optional[EmployeeSalary]:
        result = await db.execute(
            select(EmployeeSalary).where(
                and_(
                    EmployeeSalary.user_id == user_id,
                    EmployeeSalary.org_id == org_id,
                    EmployeeSalary.active.is_(True),
                )
            )
        )
        return result.scalar_one_or_none()

    async def _get_organization_commission_settings(
        self,
        db: AsyncSession,
        org_id: int,
    ) -> Dict[str, Any]:
        return {
            "min_commission_amount": Decimal("0.0"),
            "max_commission_amount": Decimal("999999.99"),
        }

    async def _calculate_order_impact(
        self,
        db: AsyncSession,
        order: Order,
        period_year: int,
        period_month: int,
        period_day: int,
    ) -> None:
        org_settings = await self._get_organization_commission_settings(db, order.org_id)

        if order.driver_id:
            await self._update_driver_financials(
                db,
                order,
                order.driver_id,
                period_year,
                period_month,
                period_day,
                org_settings,
            )

        await self._update_creator_financials(
            db,
            order,
            order.user_id,
            period_year,
            period_month,
            period_day,
        )

        await self._update_organization_financials(
            db,
            order,
            period_year,
            period_month,
        )

        if order.created_by and order.created_by != order.user_id:
            await self._update_dispatcher_financials(
                db,
                order,
                order.created_by,
                period_year,
                period_month,
                period_day,
                org_settings,
            )

    async def _update_driver_financials(
        self,
        db: AsyncSession,
        order: Order,
        driver_id: int,
        period_year: int,
        period_month: int,
        period_day: int,
        org_settings: Dict[str, Any],
    ) -> None:
        salary = await self._get_employee_salary_and_commission(
            db, driver_id, order.org_id
        )
        if not salary:
            return

        commission_amount = await self._calculate_individual_commission(
            order.total_price, salary, org_settings
        )

        stats = await self._get_or_create_employee_stats(
            db,
            driver_id,
            order.org_id,
            period_year,
            period_month,
            period_day,
        )

        # CHANGED: update_statistics → create_or_update_statistics
        await create_or_update_statistics(
            db,
            user_id=driver_id,
            org_id=order.org_id,
            period_year=period_year,
            period_month=period_month,
            period_day=period_day,
            deliveries_completed=(stats.deliveries_completed or 0) + 1,
            commission_earned=(stats.commission_earned or 0) + float(commission_amount),
            updated_by=order.created_by or order.user_id,
        )

        commission = await self._get_or_create_employee_commission(
            db,
            driver_id,
            order.org_id,
            period_year,
            period_month,
        )

        await create_or_update_commission(
            db,
            user_id=driver_id,
            org_id=order.org_id,
            period_year=period_year,
            period_month=period_month,
            commission_total=(commission.commission_total or 0)
            + float(commission_amount),
            deliveries_completed=(commission.deliveries_completed or 0) + 1,
            orders_completed=commission.orders_completed or 0,
            updated_by=order.created_by or order.user_id,
        )

    async def _update_creator_financials(
        self,
        db: AsyncSession,
        order: Order,
        creator_id: int,
        period_year: int,
        period_month: int,
        period_day: int,
    ) -> None:
        stats = await self._get_or_create_employee_stats(
            db,
            creator_id,
            order.org_id,
            period_year,
            period_month,
            period_day,
        )

        # CHANGED: update_statistics → create_or_update_statistics
        await create_or_update_statistics(
            db,
            user_id=creator_id,
            org_id=order.org_id,
            period_year=period_year,
            period_month=period_month,
            period_day=period_day,
            orders_placed=(stats.orders_placed or 0) + 1,
            total_sales=(stats.total_sales or 0) + order.total_price,
            updated_by=creator_id,
        )

    async def _update_dispatcher_financials(
        self,
        db: AsyncSession,
        order: Order,
        dispatcher_id: int,
        period_year: int,
        period_month: int,
        period_day: int,
        org_settings: Dict[str, Any],
    ) -> None:
        salary = await self._get_employee_salary_and_commission(
            db, dispatcher_id, order.org_id
        )
        if not salary:
            return

        commission_amount = await self._calculate_individual_commission(
            order.total_price, salary, org_settings
        )

        stats = await self._get_or_create_employee_stats(
            db,
            dispatcher_id,
            order.org_id,
            period_year,
            period_month,
            period_day,
        )

        # CHANGED: update_statistics → create_or_update_statistics
        await create_or_update_statistics(
            db,
            user_id=dispatcher_id,
            org_id=order.org_id,
            period_year=period_year,
            period_month=period_month,
            period_day=period_day,
            orders_processed=(stats.orders_processed or 0) + 1,
            commission_earned=(stats.commission_earned or 0)
            + float(commission_amount),
            updated_by=order.created_by or order.user_id,
        )

    async def _update_organization_financials(
        self,
        db: AsyncSession,
        order: Order,
        period_year: int,
        period_month: int,
    ) -> None:
        org_stats = await get_or_create_org_stat(
            db,
            order.org_id,
            period_month,
            period_year,
            updated_by=order.created_by or order.user_id,
        )

        # CHANGED: Need to use the correct function to update organization stats
        from db.organization_statistics_crud import update_org_stat
        await update_org_stat(
            db,
            stat=org_stats,
            updated_by=order.created_by or order.user_id,
            total_sales=(org_stats.total_sales or 0) + order.total_price,
            total_orders=(org_stats.total_orders or 0) + 1,
            processed_orders=(org_stats.processed_orders or 0) + 1,
        )

    async def _calculate_individual_commission(
        self,
        order_total: float,
        employee_salary: EmployeeSalary,
        org_settings: Dict[str, Any],
    ) -> Decimal:
        commission_rate = Decimal("0.0")
        amount = Decimal(str(order_total)) * commission_rate

        amount = max(amount, org_settings["min_commission_amount"])
        amount = min(amount, org_settings["max_commission_amount"])

        return amount.quantize(Decimal("0.01"))

    async def _get_or_create_employee_stats(
        self,
        db: AsyncSession,
        user_id: int,
        org_id: int,
        period_year: int,
        period_month: int,
        period_day: int,
    ) -> EmployeeStatistic:
        # CHANGED: get_employee_statistics returns Optional[EmployeeStatistic], not List
        stats = await get_employee_statistics(
            db,
            user_id,
            org_id,
            period_year,
            period_month,
            period_day,
        )

        if stats:
            return stats

        # CHANGED: update_statistics → create_or_update_statistics
        return await create_or_update_statistics(
            db,
            user_id=user_id,
            org_id=org_id,
            period_year=period_year,
            period_month=period_month,
            period_day=period_day,
            orders_placed=0,
            total_sales=0.0,
            deliveries_completed=0,
            orders_processed=0,
            commission_earned=0.0,
            updated_by=user_id,
        )

    async def _get_or_create_employee_commission(
        self,
        db: AsyncSession,
        user_id: int,
        org_id: int,
        period_year: int,
        period_month: int,
    ) -> EmployeeCommission:
        # CHANGED: get_employee_commission returns Optional[EmployeeCommission], not List
        commission = await get_employee_commission(
            db,
            user_id,
            org_id,
            period_year,
            period_month,
        )

        if commission:
            return commission

        return await create_or_update_commission(
            db,
            user_id=user_id,
            org_id=org_id,
            period_year=period_year,
            period_month=period_month,
            commission_total=0.0,
            orders_completed=0,
            deliveries_completed=0,
            updated_by=user_id,
        )


financial_calculator = FinancialCalculator()


async def recalculate_order_financials(order_id: int) -> bool:
    return await financial_calculator.recalculate_order_financials(order_id)