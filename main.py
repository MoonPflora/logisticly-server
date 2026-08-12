# main.py
from dotenv import load_dotenv
load_dotenv()  # must come BEFORE any imports that use env vars

import os
import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import uvicorn

# ---------------------------
# Import Routers DIRECTLY (FIXED)
# ---------------------------
from functions.main import router as firebase_router  # Firebase signup/login

# Import routers directly from each route file
from routes.auth_routes import router as auth_router
from routes.user_routes import router as user_router

# FIXED: Import employee routes and NEW separate invitation routes
try:
    from routes.employee_routes import router as employee_router
    employee_routes_available = True
except ImportError:
    print("⚠️  Employee routes not available - using fallback")
    employee_routes_available = False
    # Create empty router as fallback
    from fastapi import APIRouter
    employee_router = APIRouter()

# NEW: Import separate invitation routes
try:
    from routes.invitations_routes import router as invitation_router
    invitation_routes_available = True
except ImportError:
    print("⚠️  Invitation routes not available - using fallback")
    invitation_routes_available = False
    # Create empty router as fallback
    from fastapi import APIRouter
    invitation_router = APIRouter()

from routes.product_routes import router as product_router
from routes.order_routes import router as order_router
from routes.statistics_routes import router as statistics_router
from routes.org_routes import router as org_router

# ---------------------------
# Background tasks holder
# ---------------------------
background_tasks = set()

# ---------------------------
# FastAPI Lifespan
# ---------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    print("🚀 Starting Logisticly API Server...")
    
    # Start background tasks
    # Note: Add any background tasks from your routes here
    # Example: task = asyncio.create_task(some_background_function())
    # background_tasks.add(task)
    # task.add_done_callback(background_tasks.discard)

    yield  # app startup complete

    # Shutdown: cancel all background tasks safely
    print("🛑 Shutting down Logisticly API Server...")
    for task in background_tasks:
        task.cancel()
    
    # Wait for all tasks to complete cancellation
    if background_tasks:
        await asyncio.gather(*background_tasks, return_exceptions=True)
    
    print("✅ Shutdown complete")

# ---------------------------
# Create FastAPI app
# ---------------------------
app = FastAPI(
    title="Logisticly API",
    description="Backend for Logisticly mobile & desktop app",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan
)

# ---------------------------
# CORS Middleware
# ---------------------------
origins = [
    "http://localhost",
    "http://localhost:3000",
    "http://127.0.0.1",
    "http://127.0.0.1:3000",
    "https://your-production-domain.com",  # Add your production domain
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"],
    allow_headers=["*"],
)

# ---------------------------
# Include Routers (ORGANIZED by functionality) - FIXED
# ---------------------------

# Authentication & User Management
app.include_router(auth_router, prefix="/api/v1")        # /api/v1/auth/...
app.include_router(user_router, prefix="/api/v1")        # /api/v1/users/...

# Firebase Auth (Legacy - consider merging with auth_routes)
app.include_router(firebase_router, prefix="/api/v1")    # /api/v1/signup, /api/v1/login

# Business Logic
app.include_router(org_router, prefix="/api/v1")         # /api/v1/orgs/...

# Employee Management (Org-specific)
if employee_routes_available:
    app.include_router(employee_router, prefix="/api/v1")    # /api/v1/orgs/{org_id}/employees/...
else:
    print("⚠️  Employee routes not included - check employee_routes.py")

# NEW: Invitation Management (Global - separate from employees)
if invitation_routes_available:
    app.include_router(invitation_router, prefix="/api/v1")  # /api/v1/invitations/...
else:
    print("⚠️  Invitation routes not included - check invitation_routes.py")

app.include_router(product_router, prefix="/api/v1")     # /api/v1/orgs/{org_id}/products/...
app.include_router(order_router, prefix="/api/v1")       # /api/v1/orgs/{org_id}/orders/...
app.include_router(statistics_router, prefix="/api/v1")  # /api/v1/statistics/...

# ---------------------------
# Health Check & Root Endpoints
# ---------------------------
@app.get("/")
async def root():
    return {
        "message": "Logisticly API server is running",
        "version": "1.0.0",
        "docs": "/docs",
        "status": "healthy"
    }

@app.get("/health")
async def health_check():
    """Health check endpoint for load balancers and monitoring"""
    return {
        "status": "healthy",
        "timestamp": asyncio.get_event_loop().time(),
        "service": "logisticly-api"
    }

@app.get("/api/v1/status")
async def api_status():
    """API status endpoint"""
    return {
        "api": "Logisticly API",
        "version": "1.0.0",
        "status": "operational",
        "timestamp": asyncio.get_event_loop().time()
    }

# ---------------------------
# Global Exception Handler (Optional)
# ---------------------------
from fastapi import Request
from fastapi.responses import JSONResponse

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Global exception handler for unhandled errors"""
    return JSONResponse(
        status_code=500,
        content={
            "error": "Internal server error",
            "message": "An unexpected error occurred",
            "path": request.url.path
        }
    )

# ---------------------------
# Uvicorn entrypoint
# ---------------------------
if __name__ == "__main__":
    port = int(os.getenv("PORT", 8000))
    host = os.getenv("HOST", "0.0.0.0")
    
    print(f"📍 Starting server on {host}:{port}")
    print(f"📚 API Documentation: http://{host}:{port}/docs")
    
    uvicorn.run(
        "main:app",
        host=host,
        port=port,
        reload=True,  # Disable in production
        log_level="info"
    )