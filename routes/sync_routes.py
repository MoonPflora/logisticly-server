import asyncio
from fastapi import APIRouter, HTTPException, Depends, Body, Path
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List, Dict, Any
from pydantic import BaseModel
import hashlib

from db import async_session
from dependencies.security import (
    get_current_user, 
    require_org_member,
    org_permission_required
)
from db.sync_crud import (
    get_sync_hashes, 
    get_token_strings, 
    get_table_data,
    VIEW_TABLES
)
from db.product_crud import get_product_by_id, list_products_by_org

router = APIRouter(prefix="/sync", tags=["sync"])

# ---------------------------
# Request/Response Schemas
# ---------------------------
class TablesRequest(BaseModel):
    tables: List[str]

class TokenRequest(BaseModel):
    tables: List[str]

class DataRequestItem(BaseModel):
    table: str
    ids: List[int]

class DataRequest(BaseModel):
    requests: List[DataRequestItem]

class ImageDataRequest(BaseModel):
    product_ids: List[int]

class SyncResponse(BaseModel):
    hashes: Dict[str, str]

class TokenResponse(BaseModel):
    tokens: Dict[str, str]

class DataResponse(BaseModel):
    data: Dict[str, List[Dict[str, Any]]]

class ImageDataResponse(BaseModel):
    images: Dict[str, str]  # {product_id: image_url}

class SuccessResponse(BaseModel):
    message: str
    data: Dict[str, Any] = {}

# ---------------------------
# Rate Limiting
# ---------------------------
class RateLimiter:
    def __init__(self):
        self.requests = {}
    
    async def check_rate_limit(self, user_id: int, endpoint: str):
        import time
        current_time = time.time()
        key = f"{user_id}:{endpoint}"
        
        if key in self.requests:
            last_time, count = self.requests[key]
            if current_time - last_time < 60:  # 1 minute window
                if count >= 30:  # 30 requests per minute
                    raise HTTPException(
                        status_code=429, 
                        detail="Rate limit exceeded. Please try again later."
                    )
                self.requests[key] = (last_time, count + 1)
            else:
                self.requests[key] = (current_time, 1)
        else:
            self.requests[key] = (current_time, 1)

rate_limiter = RateLimiter()

# ============================================================================
# IMAGE-SPECIFIC SYNC ENDPOINTS
# ============================================================================

@router.get("/{user_id}/{org_id}/product-images", response_model=SyncResponse)
async def get_product_images_hashes(
    user_id: int = Path(..., description="User ID"),
    org_id: int = Path(..., description="Organization ID"),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get sync hashes for product images"""
    try:
        await rate_limiter.check_rate_limit(current_user["user_id"], "product_images")
        
        # Use CRUD function to get product_images sync hashes
        hashes = await get_sync_hashes(db, str(org_id), ["product_images"])
        
        if not hashes:
            # Return empty if no product images exist yet
            return SyncResponse(hashes={})
        
        return SyncResponse(hashes=hashes)
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch product images hashes: {str(e)}")

@router.post("/{user_id}/{org_id}/product-images/master-token", response_model=TokenResponse)
async def get_product_images_tokens(
    user_id: int = Path(..., description="User ID"),
    org_id: int = Path(..., description="Organization ID"),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get token strings for product images"""
    try:
        await rate_limiter.check_rate_limit(current_user["user_id"], "product_images_tokens")
        
        # Use CRUD function to get product_images token strings
        tokens = await get_token_strings(db, str(org_id), ["product_images"])
        
        if not tokens:
            raise HTTPException(status_code=404, detail="No product images token data found")
        
        return TokenResponse(tokens=tokens)
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch product images tokens: {str(e)}")

@router.post("/{user_id}/{org_id}/product-images/get-data", response_model=ImageDataResponse)
async def get_product_images_data(
    user_id: int = Path(..., description="User ID"),
    org_id: int = Path(..., description="Organization ID"),
    request: ImageDataRequest = Body(...),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get actual image URLs for specific product IDs"""
    try:
        await rate_limiter.check_rate_limit(current_user["user_id"], "product_images_data")
        
        if not request.product_ids:
            raise HTTPException(status_code=400, detail="At least one product ID must be specified")
        
        response_data = {}
        
        for product_id in request.product_ids:
            # Use product CRUD to get product data
            product = await get_product_by_id(db, product_id)
            
            if product and product.image_url:
                # Only include products that belong to this org and have images
                if product.org_id == org_id:
                    response_data[str(product_id)] = product.image_url
        
        return ImageDataResponse(images=response_data)
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch product images data: {str(e)}")

@router.get("/{user_id}/{org_id}/all-product-images", response_model=ImageDataResponse)
async def get_all_product_images(
    user_id: int = Path(..., description="User ID"),
    org_id: int = Path(..., description="Organization ID"),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get all product images for an organization"""
    try:
        await rate_limiter.check_rate_limit(current_user["user_id"], "all_product_images")
        
        # Use product CRUD to get all products for this org
        products = await list_products_by_org(db, org_id)
        
        response_data = {}
        
        for product in products:
            if product.image_url:
                response_data[str(product.id)] = product.image_url
        
        return ImageDataResponse(images=response_data)
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch all product images: {str(e)}")

# ============================================================================
# USER-SPECIFIC ENDPOINTS (No org membership required)
# ============================================================================

@router.get("/{user_id}/home", response_model=SyncResponse)
async def get_sync_hashes_home(
    user_id: int = Path(..., description="User ID"),
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(async_session)
):
    """Get sync hashes for home view across all user's organizations"""
    try:
        await rate_limiter.check_rate_limit(current_user["user_id"], "sync_home")
        
        if current_user["user_id"] != user_id:
            raise HTTPException(status_code=403, detail="Access denied")
        
        # Get user's organizations
        from sqlalchemy import select
        from models import UserOrganization
        
        result = await db.execute(
            select(UserOrganization).where(UserOrganization.user_id == user_id)
        )
        memberships = result.scalars().all()
        
        if not memberships:
            return SyncResponse(hashes={})
        
        # Get home view tables from CRUD
        home_tables = VIEW_TABLES["home"]
        all_hashes = {}
        
        for membership in memberships:
            # Use CRUD function to get sync hashes
            org_hashes = await get_sync_hashes(db, str(membership.org_id), home_tables)
            for table, hash_val in org_hashes.items():
                all_hashes[f"{membership.org_id}_{table}"] = hash_val
        
        return SyncResponse(hashes=all_hashes)
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch home sync hashes: {str(e)}")

@router.get("/{user_id}/settings", response_model=SyncResponse)
async def get_sync_hashes_settings(
    user_id: int = Path(..., description="User ID"),
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(async_session)
):
    """Get sync hashes for user settings"""
    try:
        await rate_limiter.check_rate_limit(current_user["user_id"], "sync_settings")
        
        if current_user["user_id"] != user_id:
            raise HTTPException(status_code=403, detail="Access denied")
        
        # Use CRUD to get user-specific sync data
        # Assuming you have user-specific tables in your sync system
        user_tables = ["user_profile", "user_settings"]
        all_hashes = {}
        
        for table in user_tables:
            # This would use your existing sync infrastructure but for user-specific data
            # For now, create a simple hash based on user data
            user_hash = hashlib.md5(f"user_{user_id}_{table}".encode()).hexdigest()[:12]
            all_hashes[table] = user_hash
        
        return SyncResponse(hashes=all_hashes)
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch settings sync hashes: {str(e)}")

@router.get("/{user_id}/me", response_model=SyncResponse)
async def get_user_sync_hashes(
    user_id: int = Path(..., description="User ID"),
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(async_session)
):
    """Get sync hashes for current user's personal data"""
    try:
        await rate_limiter.check_rate_limit(current_user["user_id"], "user_sync")
        
        if current_user["user_id"] != user_id:
            raise HTTPException(status_code=403, detail="Access denied")
        
        # Use the same pattern as settings for user personal data
        user_tables = ["user_data", "user_preferences"]
        all_hashes = {}
        
        for table in user_tables:
            user_hash = hashlib.md5(f"personal_{user_id}_{table}".encode()).hexdigest()[:12]
            all_hashes[table] = user_hash
        
        return SyncResponse(hashes=all_hashes)
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch user sync hashes: {str(e)}")

# ============================================================================
# ORGANIZATION-SPECIFIC ENDPOINTS (Require org membership)
# ============================================================================

@router.post("/{user_id}/{org_id}/get-tables", response_model=SyncResponse)
async def get_tables_hashes(
    user_id: int = Path(..., description="User ID"),
    org_id: int = Path(..., description="Organization ID"),
    request: TablesRequest = Body(...),
    current_user: dict = Depends(org_permission_required("read_basic_data")),
    db: AsyncSession = Depends(async_session)
):
    """Get sync hashes for specific tables"""
    try:
        await rate_limiter.check_rate_limit(current_user["user_id"], "get_tables")
        
        if not request.tables:
            raise HTTPException(status_code=400, detail="At least one table must be specified")
        
        # Use CRUD function to get sync hashes
        hashes = await get_sync_hashes(db, str(org_id), request.tables)
        
        if not hashes:
            raise HTTPException(status_code=404, detail="No sync data found for the specified tables")
        
        return SyncResponse(hashes=hashes)
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch table hashes: {str(e)}")

@router.get("/{user_id}/{org_id}/user", response_model=SyncResponse)
async def get_sync_hashes_user(
    user_id: int = Path(..., description="User ID"),
    org_id: int = Path(..., description="Organization ID"), 
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get sync hashes for user view"""
    try:
        await rate_limiter.check_rate_limit(current_user["user_id"], "sync_user")
        
        # Use CRUD function with predefined user view tables
        tables = VIEW_TABLES["user"]
        hashes = await get_sync_hashes(db, str(org_id), tables)
        
        if not hashes:
            raise HTTPException(status_code=404, detail="No sync data found for this organization")
        
        return SyncResponse(hashes=hashes)
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch sync hashes: {str(e)}")

# Role-protected endpoints using CRUD functions
@router.get("/{user_id}/{org_id}/admin", response_model=SyncResponse)
async def get_sync_hashes_admin(
    user_id: int = Path(..., description="User ID"),
    org_id: int = Path(..., description="Organization ID"),
    current_user: dict = Depends(org_permission_required("read_all_users")),
    db: AsyncSession = Depends(async_session)
):
    """Get sync hashes for admin view"""
    try:
        await rate_limiter.check_rate_limit(current_user["user_id"], "sync_admin")
        
        tables = VIEW_TABLES["admin"]
        hashes = await get_sync_hashes(db, str(org_id), tables)
        
        if not hashes:
            raise HTTPException(status_code=404, detail="No sync data found for this organization")
        
        return SyncResponse(hashes=hashes)
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch sync hashes: {str(e)}")

@router.get("/{user_id}/{org_id}/owner", response_model=SyncResponse)
async def get_sync_hashes_owner(
    user_id: int = Path(..., description="User ID"),
    org_id: int = Path(..., description="Organization ID"),
    current_user: dict = Depends(org_permission_required("read_all_users")),
    db: AsyncSession = Depends(async_session)
):
    """Get sync hashes for owner view"""
    try:
        await rate_limiter.check_rate_limit(current_user["user_id"], "sync_owner")
        
        tables = VIEW_TABLES["owner"]
        hashes = await get_sync_hashes(db, str(org_id), tables)
        
        if not hashes:
            raise HTTPException(status_code=404, detail="No sync data found for this organization")
        
        return SyncResponse(hashes=hashes)
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch sync hashes: {str(e)}")

@router.get("/{user_id}/{org_id}/dispatcher", response_model=SyncResponse)
async def get_sync_hashes_dispatcher(
    user_id: int = Path(..., description="User ID"),
    org_id: int = Path(..., description="Organization ID"),
    current_user: dict = Depends(org_permission_required("read_team_users")),
    db: AsyncSession = Depends(async_session)
):
    """Get sync hashes for dispatcher view"""
    try:
        await rate_limiter.check_rate_limit(current_user["user_id"], "sync_dispatcher")
        
        tables = VIEW_TABLES["dispatcher"]
        hashes = await get_sync_hashes(db, str(org_id), tables)
        
        if not hashes:
            raise HTTPException(status_code=404, detail="No sync data found for this organization")
        
        return SyncResponse(hashes=hashes)
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch sync hashes: {str(e)}")

@router.get("/{user_id}/{org_id}/driver", response_model=SyncResponse)
async def get_sync_hashes_driver(
    user_id: int = Path(..., description="User ID"),
    org_id: int = Path(..., description="Organization ID"),
    current_user: dict = Depends(org_permission_required("read_my_orders")),
    db: AsyncSession = Depends(async_session)
):
    """Get sync hashes for driver view"""
    try:
        await rate_limiter.check_rate_limit(current_user["user_id"], "sync_driver")
        
        tables = VIEW_TABLES["driver"]
        hashes = await get_sync_hashes(db, str(org_id), tables)
        
        if not hashes:
            raise HTTPException(status_code=404, detail="No sync data found for this organization")
        
        return SyncResponse(hashes=hashes)
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch sync hashes: {str(e)}")

@router.get("/{user_id}/{org_id}/operator", response_model=SyncResponse)
async def get_sync_hashes_operator(
    user_id: int = Path(..., description="User ID"),
    org_id: int = Path(..., description="Organization ID"),
    current_user: dict = Depends(org_permission_required("read_region_orders")),
    db: AsyncSession = Depends(async_session)
):
    """Get sync hashes for operator view"""
    try:
        await rate_limiter.check_rate_limit(current_user["user_id"], "sync_operator")
        
        tables = VIEW_TABLES["operator"]
        hashes = await get_sync_hashes(db, str(org_id), tables)
        
        if not hashes:
            raise HTTPException(status_code=404, detail="No sync data found for this organization")
        
        return SyncResponse(hashes=hashes)
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch sync hashes: {str(e)}")

# ============================================================================
# SYNC DATA ENDPOINTS (Using CRUD functions)
# ============================================================================

@router.post("/{user_id}/{org_id}/master-token", response_model=TokenResponse)
async def get_master_tokens(
    user_id: int = Path(..., description="User ID"),
    org_id: int = Path(..., description="Organization ID"),
    request: TokenRequest = Body(...),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get token strings for specific tables"""
    try:
        await rate_limiter.check_rate_limit(current_user["user_id"], "master_tokens")
        
        if not request.tables:
            raise HTTPException(status_code=400, detail="At least one table must be specified")
        
        # Use CRUD function to get token strings
        tokens = await get_token_strings(db, str(org_id), request.tables)
        
        if not tokens:
            raise HTTPException(status_code=404, detail="No token data found for the specified tables")
        
        return TokenResponse(tokens=tokens)
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch token strings: {str(e)}")

@router.post("/{user_id}/{org_id}/get-data", response_model=DataResponse)
async def get_sync_data(
    user_id: int = Path(..., description="User ID"),
    org_id: int = Path(..., description="Organization ID"),
    request: DataRequest = Body(...),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get actual row data for changed IDs"""
    try:
        await rate_limiter.check_rate_limit(current_user["user_id"], "sync_data")
        
        if not request.requests:
            raise HTTPException(status_code=400, detail="At least one request item must be specified")
        
        response_data = {}
        
        for req_item in request.requests:
            if not req_item.ids:
                continue
            
            # Use CRUD function to get table data
            table_data = await get_table_data(db, str(org_id), req_item.table, req_item.ids)
            
            # Convert to dict format
            response_data[req_item.table] = [
                {column.name: getattr(row, column.name) for column in row.__table__.columns}
                for row in table_data
            ]
        
        return DataResponse(data=response_data)
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch sync data: {str(e)}")