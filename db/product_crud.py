# db/product_crud.py - WITH IMAGE SYNC
from datetime import datetime, timedelta
from typing import List, Optional
from sqlalchemy import select, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError
from models import Product, OrgSyncState
from pathlib import Path
import logging
import hashlib

# ----------------------
# Config
# ----------------------
BASE_PRODUCT_DIR = Path("products")
IMAGES_SUBDIR = "images"
ALLOWED_MIME = {"image/jpeg", "image/png", "image/webp"}
MAX_IMAGE_SIZE = 6 * 1024 * 1024

LOG = logging.getLogger("product_crud")
LOG.setLevel(logging.Info)
handler = logging.StreamHandler()
handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
LOG.addHandler(handler)

# ----------------------
# Image Sync Helpers
# ----------------------
async def update_product_image_sync(
    db: AsyncSession,
    org_id: int,
    product_id: int,
    image_url: str,
    operation: str  # 'create', 'update', 'delete'
) -> None:
    """Atomic operation to update product_images sync state"""
    try:
        # Get or create sync state for product_images table
        sync_state = await db.execute(
            select(OrgSyncState).where(
                OrgSyncState.org_id == str(org_id),
                OrgSyncState.table_name == "product_images"
            )
        )
        sync_state = sync_state.scalar_one_or_none()
        
        if not sync_state:
            sync_state = OrgSyncState(
                org_id=str(org_id),
                table_name="product_images",
                token_string="",
                master_hash=""
            )
            db.add(sync_state)
        
        # Generate image hash from URL (8-character MD5)
        image_hash = hashlib.md5(image_url.encode()).hexdigest()[:8]
        token_entry = f"{product_id}:{image_hash};"
        
        current_tokens = sync_state.token_string
        
        if operation == 'create':
            # Append new token
            new_tokens = current_tokens + token_entry
            
        elif operation == 'update':
            # Find and replace existing token
            tokens_list = current_tokens.split(';')
            tokens_list = [token for token in tokens_list if token and not token.startswith(f"{product_id}:")]
            tokens_list.append(token_entry)
            new_tokens = ';'.join(tokens_list) + (';' if tokens_list else '')
            
        elif operation == 'delete':
            # Remove token for deleted product
            tokens_list = current_tokens.split(';')
            tokens_list = [token for token in tokens_list if token and not token.startswith(f"{product_id}:")]
            new_tokens = ';'.join(tokens_list) + (';' if tokens_list else '')
        
        # Update sync state
        sync_state.token_string = new_tokens
        sync_state.master_hash = hashlib.md5(new_tokens.encode()).hexdigest()[:12]
        sync_state.updated_at = datetime.utcnow()
        
        await db.commit()
        LOG.info("Updated product_images sync for org %s, product %s", org_id, product_id)
        
    except Exception as e:
        await db.rollback()
        LOG.error("Failed to update product_images sync: %s", e)
        raise

# ----------------------
# File helpers
# ----------------------
def resolve_product_image_path(org_id: int, image_name: str) -> Path:
    return BASE_PRODUCT_DIR / f"org_{org_id}" / IMAGES_SUBDIR / image_name

def safe_delete(path: Path):
    if path.exists():
        try:
            path.unlink()
            LOG.info("Deleted file: %s", path)
        except Exception as e:
            LOG.warning("Failed to delete file %s: %s", path, e)

def save_product_image(org_id: int, product_id: int, upload_file) -> str:
    if upload_file.content_type not in ALLOWED_MIME:
        raise ValueError("Invalid image type")
    contents = upload_file.file.read()
    if len(contents) > MAX_IMAGE_SIZE:
        raise ValueError("Image too large")
    ext = {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp"
    }.get(upload_file.content_type, ".jpg")
    folder = BASE_PRODUCT_DIR / f"org_{org_id}" / IMAGES_SUBDIR
    folder.mkdir(parents=True, exist_ok=True)
    filename = f"product_{product_id}{ext}"
    path = folder / filename
    with open(path, "wb") as f:
        f.write(contents)
    return f"/products/org_{org_id}/images/{filename}"

# ----------------------
# CRUD FUNCTIONS (WITH IMAGE SYNC)
# ----------------------
async def create_product(
    db: AsyncSession,
    org_id: int,
    name: str,
    created_by: int,
    sku: Optional[str] = None,
    description: Optional[str] = None,
    quantity: int = 0,
    stock: Optional[int] = None,
    price: Optional[float] = None,
    image_file=None,
    expiration_date: Optional[datetime] = None,
) -> Product:
    product = Product(
        org_id=org_id,
        name=name,
        sku=sku,
        description=description,
        quantity=quantity,
        stock=stock or quantity,
        price=price,
        expiration_date=expiration_date,
        created_by=created_by
    )
    db.add(product)
    try:
        await db.commit()
        await db.refresh(product)
    except IntegrityError:
        await db.rollback()
        raise ValueError("Failed to create product")

    if image_file:
        try:
            image_url = save_product_image(org_id, product.id, image_file)
            product.image_url = image_url
            await db.commit()
            await db.refresh(product)
            
            # ATOMIC SYNC: Update product_images sync state
            await update_product_image_sync(db, org_id, product.id, image_url, 'create')
            
        except Exception as e:
            await db.delete(product)
            await db.commit()
            raise e

    return product

async def get_product_by_id(db: AsyncSession, product_id: int) -> Optional[Product]:
    result = await db.execute(select(Product).where(Product.id == product_id))
    return result.scalar_one_or_none()

async def list_products_by_org(db: AsyncSession, org_id: int) -> List[Product]:
    result = await db.execute(
        select(Product)
        .where(Product.org_id == org_id)
        .order_by(Product.created_at.desc())
    )
    return result.scalars().all()

async def update_product(
    db: AsyncSession,
    product_id: int,
    updated_by: int,
    name: Optional[str] = None,
    sku: Optional[str] = None,
    description: Optional[str] = None,
    quantity: Optional[int] = None,
    stock: Optional[int] = None,
    price: Optional[float] = None,
    image_file=None,
    expiration_date: Optional[datetime] = None,
) -> Optional[Product]:
    product = await get_product_by_id(db, product_id)
    if not product:
        return None

    old_image = product.image_url
    image_updated = False

    if name is not None:
        product.name = name
    if sku is not None:
        product.sku = sku
    if description is not None:
        product.description = description
    if quantity is not None:
        product.quantity = quantity
    if stock is not None:
        product.stock = stock
    if price is not None:
        product.price = price
    if expiration_date is not None:
        product.expiration_date = expiration_date

    if image_file:
        try:
            image_url = save_product_image(product.org_id, product.id, image_file)
            product.image_url = image_url
            image_updated = True
            if old_image:
                safe_delete(resolve_product_image_path(product.org_id, old_image.split("/")[-1]))
        except Exception as e:
            raise e

    product.updated_at = datetime.utcnow()
    try:
        await db.commit()
        await db.refresh(product)
        
        # ATOMIC SYNC: Update product_images if image was added/changed
        if image_updated and product.image_url:
            await update_product_image_sync(db, product.org_id, product.id, product.image_url, 'update')
        # ATOMIC SYNC: Remove from sync if image was removed
        elif old_image and not product.image_url:
            await update_product_image_sync(db, product.org_id, product.id, "", 'delete')
            
        return product
    except IntegrityError:
        await db.rollback()
        return None

async def delete_product(db: AsyncSession, product_id: int) -> bool:
    product = await get_product_by_id(db, product_id)
    if not product:
        return False

    # ATOMIC SYNC: Remove from product_images sync if image exists
    if product.image_url:
        await update_product_image_sync(db, product.org_id, product.id, product.image_url, 'delete')
        safe_delete(resolve_product_image_path(product.org_id, product.image_url.split("/")[-1]))

    await db.delete(product)
    try:
        await db.commit()
        return True
    except IntegrityError:
        await db.rollback()
        return False

# ----------------------
# FILTERS & REPORTS (UNCHANGED)
# ----------------------
async def list_expired_products(db: AsyncSession, org_id: Optional[int] = None) -> List[Product]:
    now = datetime.utcnow()
    query = select(Product).where(Product.expiration_date.is_not(None), Product.expiration_date < now)
    if org_id is not None:
        query = query.where(Product.org_id == org_id)
    result = await db.execute(query.order_by(Product.expiration_date.asc()))
    return result.scalars().all()

async def list_out_of_stock_products(db: AsyncSession, org_id: Optional[int] = None) -> List[Product]:
    query = select(Product).where(or_(Product.stock <= 0, Product.stock.is_(None)))
    if org_id is not None:
        query = query.where(Product.org_id == org_id)
    result = await db.execute(query.order_by(Product.name))
    return result.scalars().all()

async def list_low_stock_products(db: AsyncSession, org_id: Optional[int], threshold: int = 5) -> List[Product]:
    query = select(Product).where(Product.stock <= threshold, Product.stock > 0)
    if org_id is not None:
        query = query.where(Product.org_id == org_id)
    result = await db.execute(query.order_by(Product.stock.asc()))
    return result.scalars().all()

async def list_near_expiry_products(db: AsyncSession, org_id: Optional[int], days: int = 7) -> List[Product]:
    now = datetime.utcnow()
    upcoming = now + timedelta(days=days)
    query = select(Product).where(Product.expiration_date.is_not(None), Product.expiration_date > now, Product.expiration_date <= upcoming)
    if org_id is not None:
        query = query.where(Product.org_id == org_id)
    result = await db.execute(query.order_by(Product.expiration_date.asc()))
    return result.scalars().all()

async def search_products(db: AsyncSession, org_id: int, search_term: str) -> List[Product]:
    result = await db.execute(
        select(Product)
        .where(Product.org_id == org_id, or_(Product.name.ilike(f"%{search_term}%"), Product.sku.ilike(f"%{search_term}%")))
        .order_by(Product.name)
    )
    return result.scalars().all()

async def update_product_stock(
    db: AsyncSession, 
    product_id: int, 
    stock: int,
    updated_by: int
) -> Optional[Product]:
    product = await get_product_by_id(db, product_id)
    if not product:
        return None
    product.stock = stock
    product.quantity = stock
    product.updated_at = datetime.utcnow()
    try:
        await db.commit()
        await db.refresh(product)
        return product
    except IntegrityError:
        await db.rollback()
        return None

async def get_products_by_sku(db: AsyncSession, org_id: int, sku: str) -> Optional[Product]:
    result = await db.execute(select(Product).where(Product.org_id == org_id, Product.sku == sku))
    return result.scalar_one_or_none()