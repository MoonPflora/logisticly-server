# file_cleanup.py
import os
import logging

# ---------------- LOGGING ----------------
LOG = logging.getLogger("file_cleanup")
LOG.setLevel(logging.INFO)
handler = logging.StreamHandler()
handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
LOG.addHandler(handler)

# ---------------- CONFIG ----------------
PRODUCT_IMAGE_ROOT = "products"  # Relative path to match your product_routes.py

def resolve_product_image_path(org_id: int, image_url: str) -> str:
    """
    Convert image_url (filename or relative path) to absolute path:
    products/org_<org_id>/images/<filename>
    
    Matches the structure used in product_routes.py:_save_upload_file()
    """
    if not image_url:
        return ""
    
    # Extract just the filename from the URL/path
    filename = os.path.basename(image_url)
    
    # Build the full path matching your product_routes.py structure
    return os.path.join(PRODUCT_IMAGE_ROOT, f"org_{org_id}", "images", filename)

def safe_delete(path: str) -> bool:
    """
    Delete a file if it exists. Return True if deleted, False otherwise.
    """
    if not path or not isinstance(path, str):
        LOG.debug("Invalid path provided for deletion: %s", path)
        return False

    try:
        if os.path.exists(path):
            os.remove(path)
            LOG.info("🗑️ Deleted file: %s", path)
            return True
        else:
            LOG.debug("File not found (skipped delete): %s", path)
            return False
    except PermissionError as e:
        LOG.error("❌ Permission denied deleting file %s: %s", path, e)
        return False
    except OSError as e:
        LOG.error("❌ OS error deleting file %s: %s", path, e)
        return False
    except Exception as e:
        LOG.error("❌ Unexpected error deleting file %s: %s", path, e)
        return False

def safe_delete_directory(dir_path: str) -> bool:
    """
    Safely delete a directory and all its contents.
    """
    if not dir_path or not isinstance(dir_path, str):
        return False

    try:
        if os.path.exists(dir_path) and os.path.isdir(dir_path):
            import shutil
            shutil.rmtree(dir_path)
            LOG.info("🗑️ Deleted directory: %s", dir_path)
            return True
        else:
            LOG.debug("Directory not found (skipped delete): %s", dir_path)
            return False
    except Exception as e:
        LOG.error("❌ Error deleting directory %s: %s", dir_path, e)
        return False

def cleanup_org_product_images(org_id: int) -> bool:
    """
    Clean up all product images for a specific organization.
    """
    org_images_dir = os.path.join(PRODUCT_IMAGE_ROOT, f"org_{org_id}", "images")
    
    if not os.path.exists(org_images_dir):
        LOG.debug("Organization images directory not found: %s", org_images_dir)
        return True  # Consider it cleaned up if it doesn't exist
    
    try:
        # Delete all files in the images directory
        deleted_count = 0
        for filename in os.listdir(org_images_dir):
            file_path = os.path.join(org_images_dir, filename)
            if os.path.isfile(file_path):
                if safe_delete(file_path):
                    deleted_count += 1
        
        # Try to remove the empty directories
        images_dir = os.path.join(PRODUCT_IMAGE_ROOT, f"org_{org_id}", "images")
        org_dir = os.path.join(PRODUCT_IMAGE_ROOT, f"org_{org_id}")
        
        if os.path.exists(images_dir) and not os.listdir(images_dir):
            os.rmdir(images_dir)
        
        if os.path.exists(org_dir) and not os.listdir(org_dir):
            os.rmdir(org_dir)
        
        LOG.info("🧹 Cleaned up %d product images for org %d", deleted_count, org_id)
        return True
        
    except Exception as e:
        LOG.error("❌ Error cleaning up product images for org %d: %s", org_id, e)
        return False

def get_file_size_mb(file_path: str) -> float:
    """
    Get file size in megabytes. Returns 0 if file doesn't exist.
    """
    try:
        if os.path.exists(file_path):
            return os.path.getsize(file_path) / (1024 * 1024)
    except Exception as e:
        LOG.debug("Could not get file size for %s: %s", file_path, e)
    return 0.0

def validate_image_file(file_path: str) -> bool:
    """
    Validate if a file is a valid image file that exists.
    """
    if not file_path or not os.path.exists(file_path):
        return False
    
    valid_extensions = {'.jpg', '.jpeg', '.png', '.webp', '.gif', '.bmp'}
    file_ext = os.path.splitext(file_path)[1].lower()
    
    return file_ext in valid_extensions