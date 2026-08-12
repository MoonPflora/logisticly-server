# services/user_service.py
from ..routes.schemas import UserOrgInfo  # import from schemas, not routes

# ---------------------------
# Role-based data filter
# ---------------------------
def filter_data_by_role(user_role: str, org_data: UserOrgInfo) -> UserOrgInfo:
    """
    Filters organization data based on the user's role for testing purposes.

    user_role: str -> 'admin', 'driver', 'dispatcher', 'operator'
    org_data: UserOrgInfo object
    """
    # Create a copy to avoid modifying original
    filtered = org_data.copy()

    if user_role == "admin":
        # Admin sees everything
        return filtered
    elif user_role == "dispatcher":
        # Hide role field for dispatcher
        filtered.role = "hidden-for-dispatcher"
    elif user_role == "driver":
        # Driver sees only org name
        filtered.role = "driver"
        filtered.org_id = 0  # hide ID for testing
    elif user_role == "operator":
        # Operator sees limited info
        filtered.role = "operator"
        # org_id and org_name remain
    else:
        # fallback for unknown roles
        filtered.role = "unknown"

    return filtered
