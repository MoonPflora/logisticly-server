# models.py
import enum
from sqlalchemy.dialects.postgresql import ENUM as PG_ENUM
from datetime import datetime
from sqlalchemy import (
    Column, Integer, String, Float, DateTime, Boolean, ForeignKey, JSON,
    Index, UniqueConstraint, Text, Sequence, CheckConstraint
)
from sqlalchemy.orm import relationship
from db import Base

# ---------------------
# ENUMS (PostgreSQL ENUMs) - UNCHANGED
# ---------------------
class OrgRole(enum.Enum):
    admin = "admin"
    dispatcher = "dispatcher"
    driver = "driver"
    operator = "operator"
    owner = "owner"

org_role_enum = PG_ENUM(
    "admin", "dispatcher", "driver", "operator", "owner",
    name="orgrole",
    create_type=False
)

invitation_status_enum = PG_ENUM(
    "pending", "accepted", "declined",
    name="invitationstatus",
    create_type=False
)

order_status_enum = PG_ENUM(
    "pending", "accepted", "in_progress", "completed", "cancelled",
    name="orderstatus",
    create_type=False
)

commission_status_enum = PG_ENUM(
    "pending", "paid", "cancelled",
    name="commissionstatus",
    create_type=False
)

audit_action_enum = PG_ENUM(
    "created", "updated", "deleted", "archived",
    name="auditaction",
    create_type=False
)

# ---------------------
# SYNC STATE
# ---------------------
class OrgSyncState(Base):
    __tablename__ = "org_sync_state"

    org_id = Column(String(100), primary_key=True)
    table_name = Column(String, primary_key=True)
    token_string = Column(Text, nullable=False, default="")
    master_hash = Column(String(12), nullable=False, default="")
    updated_at = Column(DateTime, default=datetime.utcnow)
    created_at = Column(DateTime, default=datetime.utcnow)

# ---------------------
# USERS
# ---------------------
class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    phone_number = Column(String, unique=True, nullable=False, index=True)
    email = Column(String, unique=True, nullable=False)
    firebase_uid = Column(String, unique=True, index=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    password_changed_at = Column(DateTime, nullable=True)

    organizations = relationship(
        "Organization",
        secondary="user_organizations",
        back_populates="users",
        overlaps="user_organizations",
        passive_deletes=True
    )
    user_organizations = relationship(
        "UserOrganization",
        back_populates="user",
        overlaps="organizations",
        cascade="all, delete-orphan"
    )
    refresh_tokens = relationship(
        "RefreshToken",
        foreign_keys="[RefreshToken.user_id]",
        back_populates="user",
        cascade="all, delete-orphan"
    )
    orders_placed = relationship(
        "Order",
        foreign_keys="[Order.user_id]",
        back_populates="user",
        cascade="all, delete-orphan"
    )
    orders_driven = relationship(
        "Order",
        foreign_keys="[Order.driver_id]",
        back_populates="driver",
        cascade="all, delete-orphan"
    )
    salaries = relationship(
        "EmployeeSalary",
        foreign_keys="[EmployeeSalary.user_id]",
        back_populates="user",
        cascade="all, delete-orphan"
    )
    salary_audits_created = relationship(
        "EmployeeSalaryAudit",
        foreign_keys="[EmployeeSalaryAudit.created_by]",
        back_populates="creator"
    )
    salary_audits_updated = relationship(
        "EmployeeSalaryAudit",
        foreign_keys="[EmployeeSalaryAudit.updated_by]",
        back_populates="updater"
    )
    statistics = relationship(
        "EmployeeStatistic",
        foreign_keys="[EmployeeStatistic.user_id]",
        back_populates="user",
        cascade="all, delete-orphan"
    )
    commissions = relationship(
        "EmployeeCommission",
        foreign_keys="[EmployeeCommission.user_id]",
        back_populates="user",
        cascade="all, delete-orphan"
    )
    invitations_sent = relationship(
        "Invitation",
        foreign_keys="[Invitation.inviter_id]",
        back_populates="inviter",
        cascade="all, delete-orphan"
    )
    invitations_received = relationship(
        "Invitation",
        foreign_keys="[Invitation.invitee_id]",
        back_populates="invitee",
        cascade="all, delete-orphan"
    )
    expense_audits = relationship(
        "OrganizationExpenseAudit",
        foreign_keys="[OrganizationExpenseAudit.user_id]",
        back_populates="user"
    )
    salary_histories = relationship(
        "EmployeeSalaryHistory",
        foreign_keys="[EmployeeSalaryHistory.user_id]",
        back_populates="user"
    )

# ---------------------
# REFRESH TOKENS
# ---------------------
class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token = Column(String, nullable=False, unique=True)
    device_info = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=False)
    revoked = Column(Boolean, default=False)

    user = relationship("User", foreign_keys=[user_id], back_populates="refresh_tokens")

# ---------------------
# ORGANIZATIONS
# ---------------------
class Organization(Base):
    __tablename__ = "organizations"

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    default_location = Column(String)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), index=True)

    users = relationship(
        "User",
        secondary="user_organizations",
        back_populates="organizations",
        overlaps="user_organizations"
    )
    user_organizations = relationship(
        "UserOrganization",
        back_populates="org",
        overlaps="users,organizations",
        cascade="all, delete-orphan"
    )
    orders = relationship("Order", back_populates="org", cascade="all, delete-orphan")
    products = relationship("Product", back_populates="org", cascade="all, delete-orphan")
    salaries = relationship("EmployeeSalary", back_populates="org", cascade="all, delete-orphan")
    statistics = relationship("OrganizationStatistic", back_populates="org", cascade="all, delete-orphan")
    expenses = relationship("OrganizationExpense", back_populates="org", cascade="all, delete-orphan")
    invitations = relationship("Invitation", back_populates="org", cascade="all, delete-orphan")
    salary_audits = relationship("EmployeeSalaryAudit", back_populates="org")
    expense_audits = relationship("OrganizationExpenseAudit", back_populates="org")

# ---------------------
# USER ORGANIZATIONS
# ---------------------
class UserOrganization(Base):
    __tablename__ = "user_organizations"
    __table_args__ = (
        UniqueConstraint("user_id", "org_id", name="uq_user_org"),
        Index("idx_user_org_user", "user_id"),
        Index("idx_user_org_org", "org_id"),
    )

    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    org_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True)
    role = Column(org_role_enum, nullable=False, default="operator", server_default="operator")
    joined_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user = relationship("User", back_populates="user_organizations", overlaps="organizations")
    org = relationship("Organization", back_populates="user_organizations", overlaps="users,organizations")

# ---------------------
# PRODUCTS
# ---------------------
class Product(Base):
    __tablename__ = "products"

    id = Column(Integer, primary_key=True)
    org_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String, nullable=False)
    sku = Column(String, unique=True, nullable=True)
    description = Column(String, nullable=True)
    quantity = Column(Integer, default=0)
    price = Column(Float, nullable=True)
    image_url = Column(String, nullable=True)
    expiration_date = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    stock = Column(Integer, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)

    org = relationship("Organization", back_populates="products")
    creator = relationship("User", foreign_keys=[created_by])

# ---------------------
# ORDERS
# ---------------------
class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        Index("idx_order_org", "org_id"),
        Index("idx_order_user", "user_id"),
        Index("idx_order_driver", "driver_id"),
        Index("idx_order_status", "status"),
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    org_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False)
    driver_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    product_details = Column(JSON, nullable=False)
    total_price = Column(Float, nullable=False)
    default_location = Column(String, nullable=False)
    manual_location_text = Column(String, nullable=True)
    manual_location_coord = Column(String, nullable=True)
    status = Column(order_status_enum, default="pending", server_default="pending", nullable=False)
    customer_name = Column(String, nullable=False)
    customer_phone = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)

    user = relationship("User", foreign_keys=[user_id], back_populates="orders_placed")
    driver = relationship("User", foreign_keys=[driver_id], back_populates="orders_driven")
    org = relationship("Organization", back_populates="orders")
    creator = relationship("User", foreign_keys=[created_by])

# ---------------------
# EMPLOYEE STATISTICS (DAY GRANULAR)
# ---------------------
class EmployeeStatistic(Base):
    __tablename__ = "employee_statistics"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "org_id", "period_year", "period_month", "period_day",
            name="uq_employee_stat_period"
        ),
        Index("idx_employee_stat_org", "org_id", "period_year", "period_month", "period_day"),
        Index("idx_employee_stat_user", "user_id"),
        CheckConstraint("period_month BETWEEN 1 AND 12", name="ck_employee_stat_month"),
        CheckConstraint("period_day BETWEEN 1 AND 31", name="ck_employee_stat_day"),
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    org_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    period_year = Column(Integer, nullable=False)
    period_month = Column(Integer, nullable=False)
    period_day = Column(Integer, nullable=False)
    archived = Column(Boolean, default=False, nullable=False)

    orders_placed = Column(Integer)
    total_sales = Column(Float)
    deliveries_completed = Column(Integer)
    orders_processed = Column(Integer)
    commission_earned = Column(Float)

    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    updated_by = Column(Integer, ForeignKey("users.id"), nullable=True)

    user = relationship("User", back_populates="statistics")
    org = relationship("Organization")
    updater = relationship("User", foreign_keys=[updated_by])

# ---------------------
# EMPLOYEE COMMISSION
# ---------------------
class EmployeeCommission(Base):
    __tablename__ = "employee_commission"
    __table_args__ = (
        UniqueConstraint("user_id", "org_id", "period_year", "period_month", name="uq_employee_commission_period"),
        Index("idx_commission_org_period", "org_id", "period_year", "period_month"),
        Index("idx_commission_user", "user_id"),
        CheckConstraint("period_month BETWEEN 1 AND 12", name="ck_employee_commission_month"),
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    org_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    period_year = Column(Integer, nullable=False)
    period_month = Column(Integer, nullable=False)
    archived = Column(Boolean, default=False, nullable=False)

    commission_total = Column(Float)
    orders_completed = Column(Integer)
    deliveries_completed = Column(Integer)
    status = Column(commission_status_enum, default="pending", server_default="pending", nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    updated_by = Column(Integer, ForeignKey("users.id"), nullable=True)

    user = relationship("User", back_populates="commissions")
    org = relationship("Organization")
    updater = relationship("User", foreign_keys=[updated_by])

# ---------------------
# EMPLOYEE SALARIES
# ---------------------
class EmployeeSalary(Base):
    __tablename__ = "employee_salaries"
    __table_args__ = (
        UniqueConstraint("user_id", "org_id", name="uq_user_org_salary"),
        Index("idx_salary_org", "org_id"),
        Index("idx_salary_user", "user_id"),
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    org_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    role = Column(org_role_enum, nullable=False)
    salary = Column(Float, nullable=False)
    active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    updated_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    change_reason = Column(String, nullable=True)

    org = relationship("Organization", back_populates="salaries")
    user = relationship("User", back_populates="salaries")
    creator = relationship("User", foreign_keys=[created_by], backref="created_salaries")
    updater = relationship("User", foreign_keys=[updated_by], backref="updated_salaries")

# ---------------------
# EMPLOYEE SALARY HISTORY
# ---------------------
class EmployeeSalaryHistory(Base):
    __tablename__ = "employee_salary_history"
    __table_args__ = (
        Index("idx_salary_history_user", "user_id"),
        Index("idx_salary_history_org", "org_id"),
        Index("idx_salary_history_date", "changed_at"),
    )

    id = Column(Integer, primary_key=True)
    salary_id = Column(Integer, ForeignKey("employee_salaries.id"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    org_id = Column(Integer, ForeignKey("organizations.id"), nullable=False)
    old_salary = Column(Float)
    new_salary = Column(Float, nullable=False)
    old_role = Column(org_role_enum)
    new_role = Column(org_role_enum, nullable=False)
    changed_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    change_reason = Column(String)
    action = Column(audit_action_enum, nullable=False)
    changed_at = Column(DateTime, default=datetime.utcnow)
    audit_metadata = Column(JSON)

    user = relationship("User", back_populates="salary_histories")
    org = relationship("Organization")
    changer = relationship("User", foreign_keys=[changed_by], backref="changed_salary_histories")
    salary = relationship("EmployeeSalary", foreign_keys=[salary_id])

# ---------------------
# EMPLOYEE SALARY AUDIT
# ---------------------
class EmployeeSalaryAudit(Base):
    __tablename__ = "employee_salary_audit"
    __table_args__ = (
        Index("idx_salary_audit_org", "org_id"),
        Index("idx_salary_audit_date", "created_at"),
    )

    id = Column(Integer, primary_key=True)
    org_id = Column(Integer, ForeignKey("organizations.id"), nullable=False)
    employee_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    employee_name = Column(String, nullable=False)
    employee_phone = Column(String, nullable=False)
    old_salary = Column(Float)
    new_salary = Column(Float, nullable=False)
    change_reason = Column(String)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    updated_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    org = relationship("Organization", back_populates="salary_audits")
    employee = relationship("User", foreign_keys=[employee_user_id], backref="salary_audits_as_employee")
    creator = relationship("User", foreign_keys=[created_by], back_populates="salary_audits_created")
    updater = relationship("User", foreign_keys=[updated_by], back_populates="salary_audits_updated")

# ---------------------
# ORGANIZATION STATISTICS (MONTH GRANULAR)
# ---------------------
class OrganizationStatistic(Base):
    __tablename__ = "organization_statistics"
    __table_args__ = (
        UniqueConstraint("org_id", "period_year", "period_month", name="uq_org_stat_period"),
        Index("idx_org_stat_period", "org_id", "period_year", "period_month"),
        CheckConstraint("period_month BETWEEN 1 AND 12", name="ck_org_stat_month"),
    )

    id = Column(Integer, primary_key=True)
    org_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    period_year = Column(Integer, nullable=False)
    period_month = Column(Integer, nullable=False)
    archived = Column(Boolean, default=False, nullable=False)

    total_sales = Column(Float, default=0.0)
    total_orders = Column(Integer, default=0)
    processed_orders = Column(Integer, default=0)
    cancelled_orders = Column(Integer, default=0)
    fuel_spending = Column(Float, default=0.0)
    repair_spending = Column(Float, default=0.0)
    utility_spending = Column(Float, default=0.0)
    other_expenses = Column(Float, default=0.0)
    total_salaries_paid = Column(Float, default=0.0)
    total_commissions = Column(Float, default=0.0)
    net_profit = Column(Float, default=0.0)

    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    updated_by = Column(Integer, ForeignKey("users.id"), nullable=True)

    org = relationship("Organization", back_populates="statistics")
    updater = relationship("User", foreign_keys=[updated_by])

# ---------------------
# ORGANIZATION EXPENSES
# ---------------------
class OrganizationExpense(Base):
    __tablename__ = "organization_expenses"
    __table_args__ = (
        Index("idx_expense_org", "org_id"),
        Index("idx_expense_period", "period_year", "period_month"),
        CheckConstraint("period_month BETWEEN 1 AND 12", name="ck_expense_month"),
    )

    id = Column(Integer, primary_key=True)
    org_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    category = Column(String)
    amount = Column(Float, nullable=False)
    period_month = Column(Integer, nullable=False)
    period_year = Column(Integer, nullable=False)
    description = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    updated_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    archived = Column(Boolean, default=False, nullable=False)

    org = relationship("Organization", back_populates="expenses")
    creator = relationship("User", foreign_keys=[created_by], backref="created_expenses")
    updater = relationship("User", foreign_keys=[updated_by], backref="updated_expenses")

# ---------------------
# ORGANIZATION EXPENSE AUDIT
# ---------------------
class OrganizationExpenseAudit(Base):
    __tablename__ = "organization_expense_audit"
    __table_args__ = (
        Index("idx_expense_audit_org", "org_id"),
        Index("idx_expense_audit_date", "created_at"),
    )

    id = Column(Integer, primary_key=True)
    org_id = Column(Integer, ForeignKey("organizations.id"), nullable=False)
    expense_id = Column(Integer, ForeignKey("organization_expenses.id"), nullable=False)
    category = Column(String, nullable=False)
    amount = Column(Float, nullable=False)
    description = Column(Text)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    user_name = Column(String, nullable=False)
    user_phone = Column(String, nullable=False)
    action = Column(audit_action_enum, nullable=False)
    change_reason = Column(String)
    created_at = Column(DateTime, default=datetime.utcnow)
    audit_metadata = Column(JSON)

    org = relationship("Organization", back_populates="expense_audits")
    expense = relationship("OrganizationExpense")
    user = relationship("User", back_populates="expense_audits")

# ---------------------
# INVITATIONS
# ---------------------
class Invitation(Base):
    __tablename__ = "invitations"
    __table_args__ = (
        UniqueConstraint("invitee_id", "org_id", "status", name="uq_pending_invitation"),
        Index("idx_invitation_invitee", "invitee_id"),
        Index("idx_invitation_org", "org_id"),
        Index("idx_invitation_status", "status"),
        Index("idx_invitation_expiry", "created_at"),
    )

    id = Column(Integer, primary_key=True)
    org_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    inviter_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    invitee_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    role = Column(org_role_enum, nullable=False, default="operator", server_default="operator")
    status = Column(invitation_status_enum, default="pending", server_default="pending", nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    responded_at = Column(DateTime)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    inviter = relationship("User", foreign_keys=[inviter_id], back_populates="invitations_sent")
    invitee = relationship("User", foreign_keys=[invitee_id], back_populates="invitations_received")
    org = relationship("Organization", back_populates="invitations")

# ---------------------
# GLOBAL INDEXES
# ---------------------
Index("idx_user_phone", User.phone_number)
Index("idx_user_email", User.email)
Index("idx_user_firebase", User.firebase_uid)
Index("idx_order_created", Order.created_at)
Index("idx_product_org", Product.org_id)
Index("idx_invitation_created", Invitation.created_at)
Index("idx_salary_created", EmployeeSalary.created_at)
Index("idx_expense_created", OrganizationExpense.created_at)
Index("idx_salary_history_changed", EmployeeSalaryHistory.changed_at)
