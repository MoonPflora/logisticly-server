# routes/test_routes_api_key.py
from fastapi import APIRouter, Depends, HTTPException, status
from dependencies.security import get_current_user

router = APIRouter(prefix="/test", tags=["test"])

@router.get("/protected")
async def protected_route(current_user: dict = Depends(get_current_user)):
    """
    Example protected route.
    Only accessible with a valid JWT in the Authorization header.
    """
    if not current_user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    
    return {
        "message": "You have access!",
        "user": current_user
    }
