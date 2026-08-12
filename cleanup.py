# cleanup.py
import asyncio
import os
import shutil
import subprocess
from datetime import datetime, timedelta
from typing import Set, List
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete, and_, or_
from db import async_session
from models import (
    Product, Organization, UserOrganization, Order, 
    OrganizationStatistic, EmployeeStatistic, OrganizationExpense,
    Invitation, EmployeeCommission, EmployeeSalary, EmployeeSalaryHistory,
    EmployeeSalaryAudit, OrganizationExpenseAudit, User
)
from file_cleanup import safe_delete, safe_delete_directory

# ---------------- CONFIG ----------------
PRODUCT_IMAGE_ROOT = "products"
STATS_ROOT = "statistics"
BACKUP_ROOT = "backups"
ARCHIVE_DAYS = 30
DELETE_DAYS = 60
ORG_INACTIVITY_DAYS = 90
INVITATION_EXPIRY_DAYS = 7  # Delete pending invitations after 7 days
LOG_RETENTION_DAYS = 7

# Backup retention
HOURLY_BACKUP_HOURS = 24  # Keep hourly backups for 24 hours
DAILY_BACKUP_DAYS = 7     # Keep daily backups for 7 days

# ---------------- LOGGING ----------------
import logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(f"cleanup_{datetime.utcnow().strftime('%Y%m%d')}.log"),
        logging.StreamHandler()
    ]
)
LOG = logging.getLogger("cleanup")

# ---------------- BACKUP FUNCTIONS ----------------
def get_db_backup_path(backup_type: str, timestamp: datetime = None) -> str:
    """Generate backup file path based on type and timestamp."""
    if timestamp is None:
        timestamp = datetime.utcnow()
    
    os.makedirs(BACKUP_ROOT, exist_ok=True)
    
    if backup_type == "hourly":
        filename = f"backup_hourly_{timestamp.strftime('%Y%m%d_%H')}.db"
    elif backup_type == "daily":
        filename = f"backup_daily_{timestamp.strftime('%Y%m%d')}.db"
    else:
        filename = f"backup_{timestamp.strftime('%Y%m%d_%H%M%S')}.db"
    
    return os.path.join(BACKUP_ROOT, filename)

async def create_database_backup(backup_type: str):
    """Create a database backup and replace old backup of the same type."""
    try:
        # Get your database configuration from environment variables or config
        # Adjust these according to your database setup
        db_host = os.getenv("DB_HOST", "localhost")
        db_name = os.getenv("DB_NAME", "your_database_name")
        db_user = os.getenv("DB_USER", "your_username")
        db_pass = os.getenv("DB_PASSWORD", "your_password")
        
        backup_path = get_db_backup_path(backup_type)
        
        # Example for SQLite (simple file copy)
        if db_name.endswith('.db') or db_name.endswith('.sqlite'):
            import shutil
            shutil.copy2(db_name, backup_path)
            LOG.info(f"💾 {backup_type.capitalize()} backup created: {backup_path}")
            return True
        
        # Example for PostgreSQL (using pg_dump)
        else:
            # You'll need to install and configure pg_dump for PostgreSQL
            env = os.environ.copy()
            env['PGPASSWORD'] = db_pass
            
            command = [
                'pg_dump',
                '-h', db_host,
                '-U', db_user,
                '-d', db_name,
                '-f', backup_path,
                '-w'  # no password prompt
            ]
            
            result = subprocess.run(command, env=env, capture_output=True, text=True)
            
            if result.returncode == 0:
                LOG.info(f"💾 {backup_type.capitalize()} backup created: {backup_path}")
                return True
            else:
                LOG.error(f"❌ {backup_type.capitalize()} backup failed: {result.stderr}")
                return False
                
    except Exception as e:
        LOG.error(f"❌ {backup_type.capitalize()} backup error: {e}")
        return False

async def cleanup_old_backups():
    """Remove old backups based on retention policy."""
    try:
        if not os.path.exists(BACKUP_ROOT):
            return
        
        current_time = datetime.utcnow()
        deleted_count = 0
        
        for filename in os.listdir(BACKUP_ROOT):
            file_path = os.path.join(BACKUP_ROOT, filename)
            
            if not filename.startswith('backup_') or not filename.endswith('.db'):
                continue
            
            # Get file modification time
            stat = os.stat(file_path)
            file_time = datetime.fromtimestamp(stat.st_mtime)
            
            # Calculate age
            if filename.startswith('backup_hourly_'):
                age_hours = (current_time - file_time).total_seconds() / 3600
                if age_hours > HOURLY_BACKUP_HOURS:
                    if safe_delete(file_path):
                        deleted_count += 1
                        LOG.info(f"🗑️ Deleted old hourly backup: {filename}")
            
            elif filename.startswith('backup_daily_'):
                age_days = (current_time - file_time).days
                if age_days > DAILY_BACKUP_DAYS:
                    if safe_delete(file_path):
                        deleted_count += 1
                        LOG.info(f"🗑️ Deleted old daily backup: {filename}")
        
        if deleted_count > 0:
            LOG.info(f"🎯 Cleaned up {deleted_count} old backups")
            
    except Exception as e:
        LOG.error(f"❌ Backup cleanup error: {e}")

async def run_hourly_backup():
    """Run hourly backup - replaces previous hourly backup."""
    await create_database_backup("hourly")

async def run_daily_backup():
    """Run daily backup - replaces previous daily backup."""
    await create_database_backup("daily")
    await cleanup_old_backups()

# ---------------- ENHANCED PATH HELPERS ----------------
def product_image_path(org_id: int, filename: str) -> str:
    """Return full path to product image for an org."""
    return os.path.join(PRODUCT_IMAGE_ROOT, f"org_{org_id}", "images", filename)

def org_image_directory(org_id: int) -> str:
    """Return the image directory path for an organization."""
    return os.path.join(PRODUCT_IMAGE_ROOT, f"org_{org_id}", "images")

def archive_stats_path(org_id: int, month: str) -> str:
    """Return path for archived stats DB."""
    folder = os.path.join(STATS_ROOT, f"org_{org_id}")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, f"{month}.db")

# ---------------- INVITATION CLEANUP ----------------
async def cleanup_expired_invitations(db: AsyncSession):
    """Delete invitations that are pending for more than 7 days or already accepted/declined."""
    cutoff_date = datetime.utcnow() - timedelta(days=INVITATION_EXPIRY_DAYS)
    
    # Delete old pending invitations (expired)
    result = await db.execute(
        delete(Invitation).where(
            and_(
                Invitation.status == "pending",
                Invitation.created_at < cutoff_date
            )
        )
    )
    expired_pending = result.rowcount
    
    # Delete already accepted/declined invitations (no need to keep them)
    result = await db.execute(
        delete(Invitation).where(
            Invitation.status.in_(["accepted", "declined"])
        )
    )
    processed_invitations = result.rowcount
    
    await db.commit()
    
    if expired_pending > 0 or processed_invitations > 0:
        LOG.info(f"🗑️ Cleared {expired_pending} expired pending invitations and {processed_invitations} processed invitations")
    
    return expired_pending + processed_invitations

# ---------------- ORGANIZATION ANALYSIS ----------------
async def get_orgs_with_active_admins(db: AsyncSession) -> Set[int]:
    """Get set of organization IDs that have active admin/owner users."""
    result = await db.execute(
        select(UserOrganization.org_id).distinct().where(
            UserOrganization.role.in_(['admin', 'owner'])
        )
    )
    return {org_id for org_id, in result.all()}

async def get_orgs_with_recent_orders(db: AsyncSession, days: int) -> Set[int]:
    """Get set of organization IDs with recent orders."""
    cutoff_date = datetime.utcnow() - timedelta(days=days)
    result = await db.execute(
        select(Order.org_id).distinct().where(
            Order.created_at > cutoff_date
        )
    )
    return {org_id for org_id, in result.all()}

async def get_orgs_with_members(db: AsyncSession) -> Set[int]:
    """Get set of organization IDs that have any members."""
    result = await db.execute(
        select(UserOrganization.org_id).distinct()
    )
    return {org_id for org_id, in result.all()}

async def identify_inactive_orgs(db: AsyncSession) -> List[Organization]:
    """Identify organizations that are truly inactive (no admins AND no recent orders)."""
    # Get all organizations
    result = await db.execute(select(Organization))
    all_orgs = result.scalars().all()
    
    # Get active sets
    orgs_with_admins = await get_orgs_with_active_admins(db)
    orgs_with_recent_orders = await get_orgs_with_recent_orders(db, ORG_INACTIVITY_DAYS)
    orgs_with_members = await get_orgs_with_members(db)
    
    inactive_orgs = []
    for org in all_orgs:
        has_admins = org.id in orgs_with_admins
        has_recent_orders = org.id in orgs_with_recent_orders
        has_members = org.id in orgs_with_members
        
        # Only delete if: no admins/owners AND no recent orders AND no members
        # This ensures orgs with active management are never deleted
        if not has_admins and not has_recent_orders and not has_members:
            inactive_orgs.append(org)
            LOG.info(f"🏷️ Marked org {org.id} ({org.name}) as inactive - no admins, no recent orders, no members")
        elif not has_admins and not has_recent_orders:
            LOG.info(f"⚠️ Org {org.id} has members but no admins/owners and no recent orders")
    
    return inactive_orgs

# ---------------- DATA DELETION FUNCTIONS ----------------
async def delete_org_products(db: AsyncSession, org_id: int):
    """Delete all products and their images for an org."""
    result = await db.execute(select(Product).where(Product.org_id == org_id))
    products = result.scalars().all()
    
    deleted_count = 0
    for product in products:
        if product.image_url:
            filename = os.path.basename(product.image_url)
            if safe_delete(product_image_path(org_id, filename)):
                deleted_count += 1
        await db.delete(product)
    
    await db.commit()
    LOG.info(f"🗑️ Deleted {len(products)} products and {deleted_count} images for org {org_id}")

async def delete_org_statistics(db: AsyncSession, org_id: int):
    """Delete all statistics, expenses, and related data for an org."""
    # Delete organization statistics
    result = await db.execute(
        delete(OrganizationStatistic).where(OrganizationStatistic.org_id == org_id)
    )
    org_stats_deleted = result.rowcount
    
    # Delete employee statistics
    result = await db.execute(
        delete(EmployeeStatistic).where(EmployeeStatistic.org_id == org_id)
    )
    emp_stats_deleted = result.rowcount
    
    # Delete employee commissions
    result = await db.execute(
        delete(EmployeeCommission).where(EmployeeCommission.org_id == org_id)
    )
    commissions_deleted = result.rowcount
    
    # Delete organization expenses
    result = await db.execute(
        delete(OrganizationExpense).where(OrganizationExpense.org_id == org_id)
    )
    expenses_deleted = result.rowcount
    
    # Delete salary audits
    result = await db.execute(
        delete(EmployeeSalaryAudit).where(EmployeeSalaryAudit.org_id == org_id)
    )
    salary_audits_deleted = result.rowcount
    
    # Delete expense audits
    result = await db.execute(
        delete(OrganizationExpenseAudit).where(OrganizationExpenseAudit.org_id == org_id)
    )
    expense_audits_deleted = result.rowcount
    
    # Delete salary history
    result = await db.execute(
        delete(EmployeeSalaryHistory).where(EmployeeSalaryHistory.org_id == org_id)
    )
    salary_history_deleted = result.rowcount
    
    # Delete salaries
    result = await db.execute(
        delete(EmployeeSalary).where(EmployeeSalary.org_id == org_id)
    )
    salaries_deleted = result.rowcount
    
    await db.commit()
    LOG.info(f"📊 Deleted statistics for org {org_id}: {org_stats_deleted} org stats, {emp_stats_deleted} employee stats, {commissions_deleted} commissions, {expenses_deleted} expenses")

async def delete_org_related_data(db: AsyncSession, org_id: int):
    """Delete all related data for an organization before deleting the org itself."""
    # Delete invitations
    result = await db.execute(
        delete(Invitation).where(Invitation.org_id == org_id)
    )
    invitations_deleted = result.rowcount
    
    # Delete user organization memberships
    result = await db.execute(
        delete(UserOrganization).where(UserOrganization.org_id == org_id)
    )
    memberships_deleted = result.rowcount
    
    # Delete orders
    result = await db.execute(
        delete(Order).where(Order.org_id == org_id)
    )
    orders_deleted = result.rowcount
    
    await db.commit()
    LOG.info(f"🔗 Deleted related data for org {org_id}: {invitations_deleted} invitations, {memberships_deleted} memberships, {orders_deleted} orders")

async def delete_organization_completely(db: AsyncSession, org: Organization):
    """Completely delete an organization and all its data."""
    org_id = org.id
    org_name = org.name
    
    try:
        LOG.info(f"🚮 Starting complete deletion of organization {org_id} ({org_name})")
        
        # Step 1: Delete products and images
        await delete_org_products(db, org_id)
        
        # Step 2: Delete statistics and financial data
        await delete_org_statistics(db, org_id)
        
        # Step 3: Delete other related data
        await delete_org_related_data(db, org_id)
        
        # Step 4: Finally delete the organization itself
        await db.delete(org)
        await db.commit()
        
        # Step 5: Clean up filesystem
        folder = os.path.join(PRODUCT_IMAGE_ROOT, f"org_{org_id}")
        if safe_delete_directory(folder):
            LOG.info(f"📁 Deleted product image folder: {folder}")
        
        # Clean up statistics archive folder
        stats_folder = os.path.join(STATS_ROOT, f"org_{org_id}")
        safe_delete_directory(stats_folder)
        
        LOG.info(f"✅ Successfully deleted organization {org_id} ({org_name}) and all related data")
        return True
        
    except Exception as e:
        LOG.error(f"❌ Failed to delete organization {org_id}: {e}")
        await db.rollback()
        return False

# ---------------- STATISTICS ARCHIVING ----------------
async def archive_old_statistics(db: AsyncSession):
    """Archive statistics older than 30 days and delete older than 60 days."""
    cutoff_archive = datetime.utcnow() - timedelta(days=ARCHIVE_DAYS)
    cutoff_delete = datetime.utcnow() - timedelta(days=DELETE_DAYS)

    # Archive organization statistics
    result = await db.execute(
        select(OrganizationStatistic).where(
            OrganizationStatistic.updated_at < cutoff_archive,
            OrganizationStatistic.archived == False
        )
    )
    org_stats = result.scalars().all()

    archived_org = 0
    for stat in org_stats:
        stat.archived = True
        archived_org += 1

    # Archive employee statistics
    result = await db.execute(
        select(EmployeeStatistic).where(
            EmployeeStatistic.updated_at < cutoff_archive,
            EmployeeStatistic.archived == False
        )
    )
    emp_stats = result.scalars().all()

    archived_emp = 0
    for stat in emp_stats:
        stat.archived = True
        archived_emp += 1

    await db.commit()

    # Delete very old archived statistics
    result = await db.execute(
        delete(OrganizationStatistic).where(
            OrganizationStatistic.archived == True,
            OrganizationStatistic.updated_at < cutoff_delete
        )
    )
    deleted_org = result.rowcount

    result = await db.execute(
        delete(EmployeeStatistic).where(
            EmployeeStatistic.archived == True,
            EmployeeStatistic.updated_at < cutoff_delete
        )
    )
    deleted_emp = result.rowcount

    await db.commit()
    
    if archived_org > 0 or archived_emp > 0:
        LOG.info(f"📦 Archived {archived_org} org stats and {archived_emp} employee stats")
    
    if deleted_org > 0 or deleted_emp > 0:
        LOG.info(f"🗑️ Deleted {deleted_org} old org stats and {deleted_emp} old employee stats")

# ---------------- ORPHANED FILE CLEANUP ----------------
async def cleanup_orphaned_files(db: AsyncSession):
    """Clean up product image files that don't have corresponding database records."""
    if not os.path.exists(PRODUCT_IMAGE_ROOT):
        return

    # Get all product image URLs from database
    result = await db.execute(select(Product.image_url))
    db_image_urls = {url for url, in result.all() if url}
    
    db_filenames = set()
    for url in db_image_urls:
        filename = os.path.basename(url)
        db_filenames.add(filename)

    # Scan filesystem for orphaned files
    orphaned_count = 0
    for org_folder in os.listdir(PRODUCT_IMAGE_ROOT):
        org_path = os.path.join(PRODUCT_IMAGE_ROOT, org_folder)
        if os.path.isdir(org_path):
            images_path = os.path.join(org_path, "images")
            if os.path.exists(images_path):
                for filename in os.listdir(images_path):
                    if filename not in db_filenames:
                        file_path = os.path.join(images_path, filename)
                        if safe_delete(file_path):
                            orphaned_count += 1
                            LOG.info(f"🧹 Deleted orphaned file: {file_path}")

    if orphaned_count > 0:
        LOG.info(f"🎯 Cleaned up {orphaned_count} orphaned files")

# ---------------- MAIN CLEANUP TASKS ----------------
async def run_cleanup():
    """Run all cleanup tasks once."""
    LOG.info(f"🚮 Starting cleanup at {datetime.utcnow().isoformat()}")
    
    async with async_session() as db:
        try:
            # 1. Run daily backup first (before any cleanup)
            await run_daily_backup()
            
            # 2. Clean up expired invitations
            invitations_cleaned = await cleanup_expired_invitations(db)
            
            # 3. Archive old statistics
            await archive_old_statistics(db)
            
            # 4. Identify and delete truly inactive organizations
            inactive_orgs = await identify_inactive_orgs(db)
            orgs_deleted = 0
            for org in inactive_orgs:
                if await delete_organization_completely(db, org):
                    orgs_deleted += 1
            
            # 5. Clean up orphaned files
            await cleanup_orphaned_files(db)
            
            # Summary
            LOG.info(f"✅ Cleanup completed: {invitations_cleaned} invitations, {orgs_deleted} orgs deleted")
            
        except Exception as e:
            LOG.error(f"❌ Cleanup error: {e}")
            await db.rollback()
    
    LOG.info("🎊 Cleanup process finished")

async def cleanup_loop():
    """Continuous cleanup loop running daily with hourly backups."""
    while True:
        # Run daily cleanup and backup
        await run_cleanup()
        
        # Wait for 1 hour and run hourly backup
        await asyncio.sleep(60 * 60)  # 1 hour
        await run_hourly_backup()
        
        # Wait for remaining 23 hours for next daily run
        await asyncio.sleep(23 * 60 * 60)

async def hourly_backup_loop():
    """Dedicated hourly backup loop (alternative approach)."""
    while True:
        await run_hourly_backup()
        await asyncio.sleep(60 * 60)  # 1 hour

# ---------------- RUNNER ----------------
if __name__ == "__main__":
    import sys
    
    if len(sys.argv) > 1:
        if sys.argv[1] == "once":
            # Run cleanup once
            asyncio.run(run_cleanup())
        elif sys.argv[1] == "hourly":
            # Run hourly backup once
            asyncio.run(run_hourly_backup())
        elif sys.argv[1] == "daily":
            # Run daily backup once
            asyncio.run(run_daily_backup())
        elif sys.argv[1] == "backup-only":
            # Run both backups once
            asyncio.run(run_hourly_backup())
            asyncio.run(run_daily_backup())
    else:
        # Run as continuous loop with both daily cleanup and hourly backups
        LOG.info("🔄 Starting continuous cleanup loop (runs daily with hourly backups)")
        asyncio.run(cleanup_loop())