# routes/schemas.py
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from datetime import datetime
from models import OrgRole

# ---------------------------
# User organization info
# ---------------------------
class UserOrgInfo(BaseModel):
    org_id: int
    org_name: str
    role: str

    class Config:
        from_attributes = True

# ---------------------------
# Employee info & invitation
# ---------------------------
class EmployeeResponse(BaseModel):
    user_id: int
    name: str
    phone_number: str
    email: str
    role: OrgRole
    joined_at: Optional[datetime] = None

    class Config:
        from_attributes = True

class InvitationResponse(BaseModel):
    invitation_id: int
    org_id: int
    org_name: str
    inviter_id: int
    role: OrgRole
    created_at: datetime
    status: str

    class Config:
        from_attributes = True

class InvitationInfo(BaseModel):
    email: str
    name: Optional[str]
    invited_by: Optional[int]
    org_id: int
    role: str

    class Config:
        from_attributes = True

# ---------------------------
# Product schemas (UPDATED with audit fields)
# ---------------------------
class ProductBase(BaseModel):
    org_id: int
    name: str
    sku: Optional[str] = None
    description: Optional[str] = None
    quantity: int = 0
    stock: Optional[int] = None
    price: Optional[float] = None
    image_url: Optional[str] = None
    expiration_date: Optional[datetime] = None

    class Config:
        from_attributes = True

class ProductCreate(ProductBase):
    org_id: int

class ProductUpdate(BaseModel):
    name: Optional[str] = None
    sku: Optional[str] = None
    description: Optional[str] = None
    quantity: Optional[int] = None
    stock: Optional[int] = None
    price: Optional[float] = None
    image_url: Optional[str] = None
    expiration_date: Optional[datetime] = None

    class Config:
        from_attributes = True

class ProductResponse(ProductBase):
    id: int
    org_id: int
    created_by: Optional[int] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

# ---------------------------
# Organization Statistics (UPDATED with audit fields)
# ---------------------------
class OrganizationStatisticResponse(BaseModel):
    id: int
    org_id: int
    period_month: int
    period_year: int
    total_sales: float = 0.0
    total_orders: int = 0
    processed_orders: int = 0
    cancelled_orders: int = 0
    fuel_spending: float = 0.0
    repair_spending: float = 0.0
    utility_spending: float = 0.0
    other_expenses: float = 0.0
    total_salaries_paid: float = 0.0
    total_commissions: float = 0.0
    net_profit: float = 0.0
    archived: bool = False
    updated_by: Optional[int] = None
    updated_at: datetime

    class Config:
        from_attributes = True

class EmployeeStatisticResponse(BaseModel):
    id: int
    user_id: int
    org_id: int
    period_year: int
    period_month: int
    period_day: int  # NEW FIELD - added for daily granularity
    orders_placed: Optional[int] = None
    total_sales: Optional[float] = None
    deliveries_completed: Optional[int] = None
    orders_processed: Optional[int] = None
    commission_earned: Optional[float] = None
    archived: bool = False
    updated_by: Optional[int] = None
    updated_at: datetime

    class Config:
        from_attributes = True

class OrganizationExpenseResponse(BaseModel):
    id: int
    org_id: int
    category: Optional[str] = None
    amount: float
    period_month: int
    period_year: int
    description: Optional[str] = None
    created_by: int
    updated_by: Optional[int] = None
    created_at: datetime
    updated_at: datetime
    archived: bool = False

    class Config:
        from_attributes = True

# ---------------------------
# Orders (UPDATED with audit fields)
# ---------------------------
class OrderBase(BaseModel):
    product_details: Dict[str, Any]
    total_price: float
    default_location: str
    manual_location_text: Optional[str] = None
    manual_location_coord: Optional[str] = None
    customer_name: str
    customer_phone: str

    class Config:
        from_attributes = True

class OrderCreate(OrderBase):
    org_id: int

class OrderResponse(OrderBase):
    id: int
    user_id: int
    org_id: int
    driver_id: Optional[int] = None
    status: str
    created_by: Optional[int] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

# ---------------------------
# Employee Salaries & Commissions (UPDATED with audit fields)
# ---------------------------
class EmployeeSalaryResponse(BaseModel):
    id: int
    user_id: int
    org_id: int
    role: OrgRole
    salary: float
    active: bool = True
    created_by: Optional[int] = None
    updated_by: Optional[int] = None
    change_reason: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

class EmployeeCommissionResponse(BaseModel):
    id: int
    user_id: int
    org_id: int
    period_month: int
    period_year: int
    commission_total: Optional[float] = None
    orders_completed: Optional[int] = None
    deliveries_completed: Optional[int] = None
    status: str
    archived: bool = False
    updated_by: Optional[int] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

# ---------------------------
# NEW: Salary History & Audit Schemas
# ---------------------------
class EmployeeSalaryHistoryResponse(BaseModel):
    id: int
    salary_id: int
    user_id: int
    org_id: int
    old_salary: Optional[float] = None
    new_salary: float
    old_role: Optional[str] = None
    new_role: str
    changed_by: int
    change_reason: Optional[str] = None
    action: str
    changed_at: datetime
    metadata: Optional[Dict[str, Any]] = None

    class Config:
        from_attributes = True

class EmployeeSalaryAuditResponse(BaseModel):
    id: int
    org_id: int
    employee_user_id: int
    employee_name: str
    employee_phone: str
    old_salary: Optional[float] = None
    new_salary: float
    change_reason: Optional[str] = None
    created_by: int
    updated_by: Optional[int] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

class OrganizationExpenseAuditResponse(BaseModel):
    id: int
    org_id: int
    expense_id: int
    category: str
    amount: float
    description: Optional[str] = None
    user_id: int
    user_name: str
    user_phone: str
    action: str
    change_reason: Optional[str] = None
    created_at: datetime
    metadata: Optional[Dict[str, Any]] = None

    class Config:
        from_attributes = True

# ---------------------------
# User Management (FIXED to match your models)
# ---------------------------
class UserResponse(BaseModel):
    id: int
    name: str
    phone_number: str
    email: str
    firebase_uid: str
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

# ---------------------------
# Organization Management (FIXED)
# ---------------------------
class OrganizationResponse(BaseModel):
    id: int
    name: str
    default_location: Optional[str] = None
    created_by: Optional[int] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

class UserOrganizationResponse(BaseModel):
    user_id: int
    org_id: int
    role: OrgRole
    joined_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

# ---------------------------
# Refresh Token
# ---------------------------
class RefreshTokenResponse(BaseModel):
    id: int
    user_id: int
    token: str
    device_info: Optional[str] = None
    created_at: datetime
    expires_at: datetime
    revoked: bool = False

    class Config:
        from_attributes = True

# ---------------------------
# Multi-org user support
# ---------------------------
class MultiOrgUser(BaseModel):
    user_id: int
    name: str
    email: str
    phone_number: str
    roles: Dict[int, str]

    class Config:
        from_attributes = True

# ---------------------------
# NEW: Enhanced Responses with User Details
# ---------------------------
class EmployeeSalaryWithUserResponse(BaseModel):
    salary: EmployeeSalaryResponse
    employee_name: str
    employee_phone: str
    created_by_name: Optional[str] = None
    updated_by_name: Optional[str] = None

    class Config:
        from_attributes = True

class OrganizationExpenseWithUserResponse(BaseModel):
    expense: OrganizationExpenseResponse
    created_by_name: str
    created_by_phone: str
    updated_by_name: Optional[str] = None

    class Config:
        from_attributes = True

class EmployeeStatisticsWithUserResponse(BaseModel):
    statistics: EmployeeStatisticResponse
    employee_name: str
    employee_phone: str
    updated_by_name: Optional[str] = None

    class Config:
        from_attributes = True

# ---------------------------
# NEW: Audit Summary Schemas
# ---------------------------
class SalaryChangeSummary(BaseModel):
    period_month: int
    period_year: int
    total_changes: int
    total_salary_increase: float
    total_salary_decrease: float
    changes_by_role: Dict[str, int]

    class Config:
        from_attributes = True

class ExpenseAuditSummary(BaseModel):
    period_month: int
    period_year: int
    total_expenses_logged: int
    total_amount: float
    expenses_by_category: Dict[str, float]
    actions_count: Dict[str, int]

    class Config:
        from_attributes = True

# ---------------------------
# Utility Schemas
# ---------------------------
class PaginatedResponse(BaseModel):
    items: List[Any]
    total: int
    page: int
    size: int
    pages: int

    class Config:
        from_attributes = True

class SuccessResponse(BaseModel):
    message: str
    data: Optional[Any] = None

class ErrorResponse(BaseModel):
    error: str
    details: Optional[Any] = None