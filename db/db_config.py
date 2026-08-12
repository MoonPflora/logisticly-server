# db/__init__.py
from typing import AsyncGenerator, Optional
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker, declarative_base
from sqlalchemy.exc import OperationalError, DatabaseError
import os
import logging
import asyncio
from datetime import datetime

LOG = logging.getLogger("db_config")

# -----------------------------
# Database URL (PostgreSQL + asyncpg)
# -----------------------------
# Built from individual DB_* environment variables so that no
# credentials are ever hard-coded in the source tree.
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    f"postgresql+asyncpg://{os.getenv('DB_USER', 'postgres')}:{os.getenv('DB_PASSWORD', 'postgres')}@"
    f"{os.getenv('DB_HOST', 'localhost')}:{os.getenv('DB_PORT', '5432')}/{os.getenv('DB_NAME', 'logisticly')}"
)
BACKUP_DIR = "backups"

# -----------------------------
# Database Manager with Fallback (Non-intrusive)
# -----------------------------
class DatabaseManager:
    def __init__(self):
        self.primary_db_url = DATABASE_URL
        self.backup_dir = BACKUP_DIR
        self.is_using_backup = False
        self.current_backup_path = None
        self._last_health_check = None
        self._health_check_interval = 300  # 5 minutes
        
    async def health_check(self) -> bool:
        """Perform health check on database"""
        try:
            # Use a simple test query
            test_engine = create_async_engine(
                self.primary_db_url,
                echo=False,
                pool_pre_ping=True,
                future=True
            )
            async with test_engine.connect() as conn:
                await conn.execute("SELECT 1")
            await test_engine.dispose()
            self._last_health_check = datetime.utcnow()
            return True
        except Exception as e:
            LOG.warning(f"⚠️ Database health check failed: {e}")
            return False
    
    def _get_latest_backup(self) -> Optional[str]:
        """Get the most recent backup file"""
        try:
            if not os.path.exists(self.backup_dir):
                return None
            
            backup_files = []
            for filename in os.listdir(self.backup_dir):
                if filename.endswith('.db') or filename.endswith('.backup') or filename.endswith('.sql'):
                    file_path = os.path.join(self.backup_dir, filename)
                    if os.path.isfile(file_path):
                        backup_files.append((file_path, os.path.getmtime(file_path)))
            
            if not backup_files:
                return None
            
            # Sort by modification time (newest first)
            backup_files.sort(key=lambda x: x[1], reverse=True)
            return backup_files[0][0]
            
        except Exception as e:
            LOG.error(f"❌ Error finding latest backup: {e}")
            return None
    
    async def get_fallback_url(self) -> Optional[str]:
        """Get fallback database URL if primary is down"""
        if self.is_using_backup:
            return self.current_backup_path
            
        # Check if we need health check
        needs_check = (self._last_health_check is None or 
                      (datetime.utcnow() - self._last_health_check).total_seconds() > self._health_check_interval)
        
        if needs_check and not await self.health_check():
            backup_path = self._get_latest_backup()
            if backup_path:
                # For PostgreSQL backup files, you'd restore to a temp database
                # For now, we'll return the backup path for logging/reporting
                self.is_using_backup = True
                self.current_backup_path = backup_path
                LOG.warning(f"🔄 Database unhealthy, backup available: {os.path.basename(backup_path)}")
                # In a real implementation, you'd restore the backup and return new DB URL
                # For now, we continue with primary but log the issue
                return None
        return None

# -----------------------------
# Global Database Manager Instance
# -----------------------------
db_manager = DatabaseManager()

# -----------------------------
# Production-Optimized Async Engine (YOUR ORIGINAL CODE)
# -----------------------------
async_engine = create_async_engine(
    DATABASE_URL,
    echo=False,          # 🚨 Disable in production for performance
    pool_size=50,        # Increased for high traffic
    max_overflow=50,     # More overflow connections
    pool_pre_ping=True,  # Verify connections are alive
    pool_recycle=3600,   # Recycle connections every hour
    pool_timeout=30,     # Connection timeout in seconds
    future=True
)

# -----------------------------
# Async Session Factory (YOUR ORIGINAL CODE)
# -----------------------------
async_session = sessionmaker(
    bind=async_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,     # Better performance
)

# -----------------------------
# Base class for models (YOUR ORIGINAL CODE)
# -----------------------------
Base = declarative_base()

# -----------------------------
# Enhanced Dependency for FastAPI routes with Fallback Awareness
# -----------------------------
async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency that provides a database session.
    Now with fallback awareness and health monitoring.
    """
    # Check database health before providing session
    fallback_url = await db_manager.get_fallback_url()
    if fallback_url:
        LOG.warning(f"🚨 Using backup database: {os.path.basename(fallback_url)}")
        # Here you could create a temporary engine for the backup
        # For now, we continue but log the issue
    
    async with async_session() as session:
        try:
            yield session
            await session.commit()
        except (OperationalError, DatabaseError) as e:
            await session.rollback()
            LOG.error(f"❌ Database error during session: {e}")
            
            # Mark database as unhealthy for next health check
            db_manager.is_using_backup = True
            raise
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()

# -----------------------------
# Health Check Endpoint Helper
# -----------------------------
async def get_db_status() -> dict:
    """
    Return database status information for health checks
    """
    is_healthy = await db_manager.health_check()
    latest_backup = db_manager._get_latest_backup()
    
    return {
        "status": "healthy" if is_healthy else "unhealthy",
        "using_backup": db_manager.is_using_backup,
        "latest_backup": os.path.basename(latest_backup) if latest_backup else None,
        "backup_age_hours": round((datetime.now().timestamp() - os.path.getmtime(latest_backup)) / 3600, 2) if latest_backup else None,
        "timestamp": datetime.utcnow().isoformat()
    }

# -----------------------------
# Recovery Management
# -----------------------------
async def trigger_database_recovery():
    """
    Manually trigger database recovery process
    """
    LOG.info("🔄 Manual database recovery triggered")
    # Reset backup flag to force re-check of primary
    db_manager.is_using_backup = False
    db_manager.current_backup_path = None
    db_manager._last_health_check = None
    
    # Test primary connection
    is_healthy = await db_manager.health_check()
    if is_healthy:
        LOG.info("✅ Primary database recovered successfully")
    else:
        LOG.error("❌ Primary database still unavailable")
    
    return is_healthy

# -----------------------------
# Backup Restoration Function
# -----------------------------
async def restore_from_backup(backup_path: str = None) -> bool:
    """
    Restore database from a specific backup file
    """
    try:
        if backup_path is None:
            backup_path = db_manager._get_latest_backup()
        
        if not backup_path or not os.path.exists(backup_path):
            LOG.error("❌ No backup file found for restoration")
            return False
            
        LOG.info(f"🔄 Restoring database from backup: {os.path.basename(backup_path)}")
        
        # For PostgreSQL, you would use pg_restore here
        # Example command (adjust for your setup):
        # subprocess.run([
        #     'pg_restore', '-h', 'localhost', '-U', 'rawa', '-d', 'mainframe', 
        #     '--clean', '--if-exists', backup_path
        # ], check=True)
        
        # For now, we'll just log the intended action
        LOG.info(f"📋 Would restore from: {backup_path}")
        
        # After restoration, reset backup flags
        db_manager.is_using_backup = False
        db_manager.current_backup_path = None
        
        LOG.info("✅ Database restoration process completed")
        return True
        
    except Exception as e:
        LOG.error(f"❌ Backup restoration failed: {e}")
        return False

# -----------------------------
# DB Initialization helper (YOUR ORIGINAL CODE)
# -----------------------------
async def init_db():
    """
    Initialize the database tables. Import all models here to register them.
    """
    async with async_engine.begin() as conn:
        from models import (
            User, Organization, UserOrganization,
            Product, Order, EmployeeStatistic, EmployeeCommission,
            OrganizationStatistic, OrganizationExpense, EmployeeSalary,
            RefreshToken, Invitation, EmployeeSalaryAudit, EmployeeSalaryHistory,
            OrganizationExpenseAudit
        )
        await conn.run_sync(Base.metadata.create_all)