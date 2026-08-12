# routes/product_routes.py
import logging
from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException, Body, UploadFile, File, Query
from sqlalchemy.ext.asyncio import AsyncSession

from db import async_session
from db.product_crud import (
    create_product, get_product_by_id, update_product, delete_product,
    list_products_by_org, list_expired_products, list_out_of_stock_products,
    list_low_stock_products, list_near_expiry_products, search_products,
    update_product_stock, get_products_by_sku
)
from schemas import ProductResponse
from dependencies.security import get_current_user, org_permission_required, require_org_member

# ----------------------
# Router
# ----------------------
router = APIRouter(prefix="/orgs/{org_id}/products", tags=["products"])

# ----------------------
# Request Schemas
# ----------------------
class ProductCreateForm(BaseModel):
    name: str
    sku: Optional[str] = None
    description: Optional[str] = None
    quantity: int = 0
    stock: Optional[int] = None
    price: Optional[float] = None
    expiration_date: Optional[str] = None

class ProductUpdateForm(BaseModel):
    name: Optional[str] = None
    sku: Optional[str] = None
    description: Optional[str] = None
    quantity: Optional[int] = None
    stock: Optional[int] = None
    price: Optional[float] = None
    expiration_date: Optional[str] = None

class StockUpdateForm(BaseModel):
    stock: int

# ----------------------
# Response Schemas with Pagination
# ----------------------
class PaginatedResponse(BaseModel):
    items: List[ProductResponse]
    total: int
    page: int
    page_size: int
    total_pages: int

# ----------------------
# CREATE PRODUCT
# ----------------------
@router.post("/create", response_model=ProductResponse, status_code=201)
async def create_product_route(
    org_id: int,
    product_data: ProductCreateForm = Body(...),
    current_user: dict = Depends(org_permission_required("create_product")),
    db: AsyncSession = Depends(async_session)
):
    """Create a new product - Requires create_product permission"""
    try:
        exp_date = None
        if product_data.expiration_date:
            try:
                exp_date = datetime.fromisoformat(product_data.expiration_date.replace("Z", "+00:00"))
            except ValueError:
                raise HTTPException(status_code=400, detail="Invalid expiration_date format. Use ISO format.")

        product = await create_product(
            db=db,
            org_id=org_id,
            name=product_data.name,
            sku=product_data.sku,
            description=product_data.description,
            quantity=product_data.quantity,
            stock=product_data.stock,
            price=product_data.price,
            image_file=None,
            expiration_date=exp_date,
            created_by=current_user["user_id"]
        )

        return ProductResponse.from_orm(product)
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to create product: {str(e)}")

# ----------------------
# UPLOAD PRODUCT IMAGE
# ----------------------
@router.post("/{product_id}/image", response_model=ProductResponse)
async def upload_product_image(
    org_id: int,
    product_id: int,
    file: UploadFile = File(...),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Upload image for a product - Requires org membership"""
    try:
        product = await get_product_by_id(db, product_id)
        if not product or product.org_id != org_id:
            raise HTTPException(status_code=404, detail="Product not found")

        updated_product = await update_product(
            db=db,
            product_id=product_id,
            image_file=file,
            updated_by=current_user["user_id"]
        )

        return ProductResponse.from_orm(updated_product)
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to upload image: {str(e)}")

# ----------------------
# GET PRODUCT
# ----------------------
@router.get("/{product_id}", response_model=ProductResponse)
async def get_product_route(
    org_id: int,
    product_id: int,
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get a specific product - Requires org membership"""
    try:
        product = await get_product_by_id(db, product_id)
        if not product or product.org_id != org_id:
            raise HTTPException(status_code=404, detail="Product not found")

        return ProductResponse.from_orm(product)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch product: {str(e)}")

# ----------------------
# LIST PRODUCTS WITH PAGINATION
# ----------------------
@router.get("/", response_model=PaginatedResponse)
async def list_products_route(
    org_id: int,
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get paginated products for an organization - Requires org membership"""
    try:
        # Get all products
        all_products = await list_products_by_org(db, org_id)
        total = len(all_products)
        
        # Calculate pagination
        start_idx = (page - 1) * page_size
        end_idx = start_idx + page_size
        
        # Handle empty results or out-of-range pages
        if start_idx >= total:
            return PaginatedResponse(
                items=[],
                total=total,
                page=page,
                page_size=page_size,
                total_pages=max(1, (total + page_size - 1) // page_size)
            )
        
        # Slice the results
        paginated_products = all_products[start_idx:end_idx]
        
        return PaginatedResponse(
            items=[ProductResponse.from_orm(p) for p in paginated_products],
            total=total,
            page=page,
            page_size=page_size,
            total_pages=max(1, (total + page_size - 1) // page_size)
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch products: {str(e)}")

# ----------------------
# UPDATE PRODUCT
# ----------------------
@router.put("/{product_id}", response_model=ProductResponse)
async def update_product_route(
    org_id: int,
    product_id: int,
    product_data: ProductUpdateForm = Body(...),
    current_user: dict = Depends(org_permission_required("update_orders")),
    db: AsyncSession = Depends(async_session)
):
    """Update a product - Requires update_orders permission"""
    try:
        product = await get_product_by_id(db, product_id)
        if not product or product.org_id != org_id:
            raise HTTPException(status_code=404, detail="Product not found")

        exp_date = None
        if product_data.expiration_date:
            try:
                exp_date = datetime.fromisoformat(product_data.expiration_date.replace("Z", "+00:00"))
            except ValueError:
                raise HTTPException(status_code=400, detail="Invalid expiration_date format. Use ISO format.")

        update_fields = {}
        if product_data.name is not None: update_fields["name"] = product_data.name
        if product_data.sku is not None: update_fields["sku"] = product_data.sku
        if product_data.description is not None: update_fields["description"] = product_data.description
        if product_data.quantity is not None: update_fields["quantity"] = product_data.quantity
        if product_data.stock is not None: update_fields["stock"] = product_data.stock
        if product_data.price is not None: update_fields["price"] = product_data.price
        if exp_date is not None: update_fields["expiration_date"] = exp_date

        updated_product = await update_product(
            db=db, 
            product_id=product_id, 
            updated_by=current_user["user_id"],
            **update_fields
        )
        return ProductResponse.from_orm(updated_product)
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to update product: {str(e)}")

# ----------------------
# DELETE PRODUCT
# ----------------------
@router.delete("/{product_id}")
async def delete_product_route(
    org_id: int,
    product_id: int,
    current_user: dict = Depends(org_permission_required("update_orders")),
    db: AsyncSession = Depends(async_session)
):
    """Delete a product - Requires update_orders permission"""
    try:
        product = await get_product_by_id(db, product_id)
        if not product or product.org_id != org_id:
            raise HTTPException(status_code=404, detail="Product not found")

        success = await delete_product(db, product_id)
        if not success:
            raise HTTPException(status_code=500, detail="Failed to delete product")
        
        return {"message": "Product deleted successfully"}
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to delete product: {str(e)}")

# ----------------------
# UPDATE STOCK
# ----------------------
@router.patch("/{product_id}/stock")
async def update_stock_route(
    org_id: int,
    product_id: int,
    stock_data: StockUpdateForm = Body(...),
    current_user: dict = Depends(org_permission_required("update_orders")),
    db: AsyncSession = Depends(async_session)
):
    """Update product stock - Requires update_orders permission"""
    try:
        product = await get_product_by_id(db, product_id)
        if not product or product.org_id != org_id:
            raise HTTPException(status_code=404, detail="Product not found")

        updated_product = await update_product_stock(
            db=db, 
            product_id=product_id, 
            stock=stock_data.stock,
            updated_by=current_user["user_id"]
        )
        if not updated_product:
            raise HTTPException(status_code=500, detail="Failed to update stock")
        
        return ProductResponse.from_orm(updated_product)
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to update stock: {str(e)}")

# ----------------------
# SEARCH PRODUCTS WITH PAGINATION
# ----------------------
@router.get("/search/{search_term}", response_model=PaginatedResponse)
async def search_products_route(
    org_id: int,
    search_term: str,
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Search products by name or SKU with pagination - Requires org membership"""
    try:
        products = await search_products(db, org_id, search_term)
        total = len(products)
        
        # Calculate pagination
        start_idx = (page - 1) * page_size
        end_idx = start_idx + page_size
        
        if start_idx >= total:
            return PaginatedResponse(
                items=[],
                total=total,
                page=page,
                page_size=page_size,
                total_pages=max(1, (total + page_size - 1) // page_size)
            )
        
        paginated_products = products[start_idx:end_idx]
        
        return PaginatedResponse(
            items=[ProductResponse.from_orm(p) for p in paginated_products],
            total=total,
            page=page,
            page_size=page_size,
            total_pages=max(1, (total + page_size - 1) // page_size)
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to search products: {str(e)}")

# ----------------------
# REPORTS WITH PAGINATION
# ----------------------
@router.get("/reports/expired", response_model=PaginatedResponse)
async def get_expired_products(
    org_id: int,
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get expired products with pagination - Requires org membership"""
    try:
        products = await list_expired_products(db, org_id)
        total = len(products)
        
        start_idx = (page - 1) * page_size
        end_idx = start_idx + page_size
        
        if start_idx >= total:
            return PaginatedResponse(
                items=[],
                total=total,
                page=page,
                page_size=page_size,
                total_pages=max(1, (total + page_size - 1) // page_size)
            )
        
        paginated_products = products[start_idx:end_idx]
        
        return PaginatedResponse(
            items=[ProductResponse.from_orm(p) for p in paginated_products],
            total=total,
            page=page,
            page_size=page_size,
            total_pages=max(1, (total + page_size - 1) // page_size)
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch expired products: {str(e)}")

@router.get("/reports/out-of-stock", response_model=PaginatedResponse)
async def get_out_of_stock_products(
    org_id: int,
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get out-of-stock products with pagination - Requires org membership"""
    try:
        products = await list_out_of_stock_products(db, org_id)
        total = len(products)
        
        start_idx = (page - 1) * page_size
        end_idx = start_idx + page_size
        
        if start_idx >= total:
            return PaginatedResponse(
                items=[],
                total=total,
                page=page,
                page_size=page_size,
                total_pages=max(1, (total + page_size - 1) // page_size)
            )
        
        paginated_products = products[start_idx:end_idx]
        
        return PaginatedResponse(
            items=[ProductResponse.from_orm(p) for p in paginated_products],
            total=total,
            page=page,
            page_size=page_size,
            total_pages=max(1, (total + page_size - 1) // page_size)
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch out-of-stock products: {str(e)}")

@router.get("/reports/low-stock", response_model=PaginatedResponse)
async def get_low_stock_products(
    org_id: int,
    threshold: int = Query(5, ge=1, description="Low stock threshold"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get low stock products with pagination - Requires org membership"""
    try:
        products = await list_low_stock_products(db, org_id, threshold)
        total = len(products)
        
        start_idx = (page - 1) * page_size
        end_idx = start_idx + page_size
        
        if start_idx >= total:
            return PaginatedResponse(
                items=[],
                total=total,
                page=page,
                page_size=page_size,
                total_pages=max(1, (total + page_size - 1) // page_size)
            )
        
        paginated_products = products[start_idx:end_idx]
        
        return PaginatedResponse(
            items=[ProductResponse.from_orm(p) for p in paginated_products],
            total=total,
            page=page,
            page_size=page_size,
            total_pages=max(1, (total + page_size - 1) // page_size)
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch low stock products: {str(e)}")

@router.get("/reports/near-expiry", response_model=PaginatedResponse)
async def get_near_expiry_products(
    org_id: int,
    days: int = Query(7, ge=1, description="Days until expiry"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get products nearing expiry with pagination - Requires org membership"""
    try:
        products = await list_near_expiry_products(db, org_id, days)
        total = len(products)
        
        start_idx = (page - 1) * page_size
        end_idx = start_idx + page_size
        
        if start_idx >= total:
            return PaginatedResponse(
                items=[],
                total=total,
                page=page,
                page_size=page_size,
                total_pages=max(1, (total + page_size - 1) // page_size)
            )
        
        paginated_products = products[start_idx:end_idx]
        
        return PaginatedResponse(
            items=[ProductResponse.from_orm(p) for p in paginated_products],
            total=total,
            page=page,
            page_size=page_size,
            total_pages=max(1, (total + page_size - 1) // page_size)
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch near-expiry products: {str(e)}")

# ----------------------
# GET PRODUCT BY SKU
# ----------------------
@router.get("/sku/{sku}", response_model=ProductResponse)
async def get_product_by_sku_route(
    org_id: int,
    sku: str,
    current_user: dict = Depends(require_org_member),
    db: AsyncSession = Depends(async_session)
):
    """Get product by SKU - Requires org membership"""
    try:
        product = await get_products_by_sku(db, org_id, sku)
        if not product:
            raise HTTPException(status_code=404, detail="Product not found")

        return ProductResponse.from_orm(product)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch product: {str(e)}")