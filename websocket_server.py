# websocket_server.py
import os
import asyncio
import time
import json
from typing import Dict, Set, List, Optional
from contextlib import asynccontextmanager
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import sessionmaker
from fastapi.middleware.cors import CORSMiddleware

from dotenv import load_dotenv
load_dotenv()

from db import async_engine
from models import User
from dependencies.security import get_user_roles, ws_has_permission

# -----------------------------
# Database & Manager Setup
# -----------------------------
async_session = sessionmaker(async_engine, expire_on_commit=False, class_=AsyncSession)

class ConnectionManager:
    def __init__(self):
        self.active_connections: Dict[int, WebSocket] = {}
        self.org_connections: Dict[int, Set[int]] = {}
        self.user_data: Dict[int, dict] = {}
        self.live_locations: Dict[int, tuple] = {}
        self.offline_notified: Set[int] = set()  # Track users we've notified as offline
        
        # Org Presence Tracking System
        self.org_presence: Dict[int, Dict[int, dict]] = {}  # org_id -> {user_id: user_data}
        self.org_heartbeat_tasks: Dict[int, asyncio.Task] = {}  # org_id -> heartbeat_task
        self.org_presence_cleanup_interval = 35  # seconds
    
    async def connect(self, websocket: WebSocket, user_id: int):
        if user_id in self.active_connections:
            try:
                # Send warning to new session first
                await websocket.send_json({
                    "t": "session_warning", 
                    "d": {"message": "Another device is already connected"}
                })
                # Close old session
                await self.active_connections[user_id].close(code=4001)
            except:
                pass
            finally:
                await self._cleanup_user(user_id, send_last_seen=True)
        
        # Remove from offline tracking when reconnecting
        self.offline_notified.discard(user_id)
        
        self.active_connections[user_id] = websocket
        self.user_data[user_id] = {
            "last_seen": time.time(),
            "roles": {},
            "roles_fetched_at": 0,
            "is_driver": False,
            "app_state": "active",
            "db_connection": None  # Reuse DB connection
        }
    
    async def disconnect(self, user_id: int):
        await self._cleanup_user(user_id, send_last_seen=True)
    
    async def _cleanup_user(self, user_id: int, send_last_seen: bool = False):
        if send_last_seen and user_id not in self.offline_notified:
            await self.broadcast_user_last_seen(user_id, is_offline=True)
            self.offline_notified.add(user_id)  # Mark as notified
        
        # Close DB connection if exists
        user_info = self.user_data.get(user_id, {})
        if user_info.get("db_connection"):
            await user_info["db_connection"].close()
        
        if user_id in self.active_connections:
            del self.active_connections[user_id]
        
        # Remove user from org presence tracking
        user_roles = user_info.get("roles", {})
        for org_id in user_roles.keys():
            if org_id in self.org_presence:
                if user_id in self.org_presence[org_id]:
                    del self.org_presence[org_id][user_id]
            
            if org_id in self.org_connections:
                self.org_connections[org_id].discard(user_id)
                if not self.org_connections[org_id]:
                    del self.org_connections[org_id]
        
        if user_id in self.user_data:
            del self.user_data[user_id]
        if user_id in self.live_locations:
            del self.live_locations[user_id]
    
    async def broadcast_user_last_seen(self, user_id: int, is_offline: bool = False):
        user_info = self.user_data.get(user_id)
        if not user_info:
            return
        
        current_time = time.time()
        roles = user_info.get("roles", {})
        
        for org_id in roles.keys():
            await self._safe_broadcast(
                org_id,
                "last_seen",
                {
                    "user_id": user_id,
                    "last_seen": current_time,
                    "status": "offline" if is_offline else "online"
                }
            )
    
    async def get_fresh_roles(self, user_id: int, db: AsyncSession = None) -> Dict[int, str]:
        user_info = self.user_data.get(user_id)
        if not user_info:
            return {}
        
        # Use cached roles if recent
        if time.time() - user_info.get("roles_fetched_at", 0) < 300:
            return user_info["roles"]
        
        # Get fresh roles (optimized query in security module)
        fresh_roles = await get_user_roles(user_id, db)
        user_info["roles"] = fresh_roles
        user_info["roles_fetched_at"] = time.time()
        user_info["is_driver"] = any(role == "driver" for role in fresh_roles.values())
        
        # Update org connections and presence
        for org_id in fresh_roles.keys():
            if org_id not in self.org_connections:
                self.org_connections[org_id] = set()
            self.org_connections[org_id].add(user_id)
            
            # Initialize org presence tracking if needed
            await self._init_org_presence_tracking(org_id)
            
            # Add user to org presence
            await self._update_user_org_presence(user_id, org_id, is_online=True)
        
        return fresh_roles
    
    def invalidate_roles(self, user_id: int):
        if user_id in self.user_data:
            self.user_data[user_id]["roles_fetched_at"] = 0
    
    def update_heartbeat(self, user_id: int):
        if user_id in self.user_data:
            self.user_data[user_id]["last_seen"] = time.time()
    
    def update_app_state(self, user_id: int, state: str):
        if user_id in self.user_data:
            self.user_data[user_id]["app_state"] = state
    
    def update_location(self, user_id: int, lat: float, lng: float):
        # Only update if significant movement (reduces broadcasts)
        last_location = self.live_locations.get(user_id)
        if last_location:
            last_lat, last_lng, last_ts = last_location
            # Simple distance check - skip if < 10 meters
            if abs(lat - last_lat) + abs(lng - last_lng) < 0.0001:  # ~10 meters
                return
        
        self.live_locations[user_id] = (lat, lng, time.time())
    
    def should_disconnect(self, user_id: int) -> bool:
        user_info = self.user_data.get(user_id)
        if not user_info:
            return True
        return (time.time() - user_info["last_seen"]) > 120  # 2 minutes
    
    async def _safe_broadcast(self, org_id: int, message_type: str, payload: dict):
        if org_id not in self.org_connections:
            return
        
        serialized_msg = json.dumps({"t": message_type, "d": payload})
        user_ids = self.org_connections[org_id].copy()
        
        tasks = []
        for user_id in user_ids:
            if user_id in self.active_connections:
                user_info = self.user_data.get(user_id, {})
                app_state = user_info.get("app_state", "active")
                
                # Skip location updates for background apps
                if app_state == "background" and message_type in ["loc", "batch_locations"]:
                    continue
                    
                ws = self.active_connections[user_id]
                tasks.append(ws.send_text(serialized_msg))
        
        if tasks:
            semaphore = asyncio.Semaphore(50)
            
            async def send_with_limit(task):
                async with semaphore:
                    return await task
            
            limited_tasks = [send_with_limit(task) for task in tasks]
            asyncio.create_task(self._send_all_concurrently(limited_tasks))
    
    async def _send_all_concurrently(self, tasks):
        try:
            await asyncio.gather(*tasks, return_exceptions=True)
        except:
            pass
    
    # =============================
    # ORG PRESENCE TRACKING SYSTEM
    # =============================
    
    async def _init_org_presence_tracking(self, org_id: int):
        """Initialize presence tracking for an organization"""
        if org_id not in self.org_presence:
            self.org_presence[org_id] = {}
            
            # Start heartbeat task for this org
            if org_id not in self.org_heartbeat_tasks:
                self.org_heartbeat_tasks[org_id] = asyncio.create_task(
                    self._org_presence_heartbeat(org_id)
                )
    
    async def _update_user_org_presence(self, user_id: int, org_id: int, is_online: bool = True):
        """Update user's presence in a specific organization"""
        if org_id not in self.org_presence:
            await self._init_org_presence_tracking(org_id)
        
        user_info = self.user_data.get(user_id, {})
        current_time = time.time()
        
        if is_online:
            self.org_presence[org_id][user_id] = {
                "user_id": user_id,
                "last_seen": current_time,
                "status": "online",
                "is_driver": user_info.get("is_driver", False),
                "app_state": user_info.get("app_state", "active"),
                "roles": user_info.get("roles", {}).get(org_id, ""),
                "location": self.live_locations.get(user_id)
            }
        else:
            # Mark as offline but keep in presence for one cycle
            if user_id in self.org_presence[org_id]:
                self.org_presence[org_id][user_id]["status"] = "offline"
                self.org_presence[org_id][user_id]["last_seen"] = current_time
    
    async def _org_presence_heartbeat(self, org_id: int):
        """Separate heartbeat per org - runs every 35 seconds"""
        try:
            while org_id in self.org_presence:
                await asyncio.sleep(self.org_presence_cleanup_interval)
                
                if org_id not in self.org_presence:
                    break
                
                current_time = time.time()
                users_to_remove = []
                
                # Check each user in this org's presence
                for user_id, user_data in self.org_presence[org_id].items():
                    time_since_seen = current_time - user_data["last_seen"]
                    
                    if user_data["status"] == "online":
                        # If online user hasn't been seen in 70 seconds, mark as offline
                        if time_since_seen > 70:
                            self.org_presence[org_id][user_id]["status"] = "offline"
                    else:
                        # If offline user hasn't been seen in 105 seconds, remove them
                        if time_since_seen > 105:
                            users_to_remove.append(user_id)
                
                # Remove users who have been offline for too long
                for user_id in users_to_remove:
                    if user_id in self.org_presence[org_id]:
                        del self.org_presence[org_id][user_id]
                
                # Broadcast updated presence for this org only
                await self._broadcast_org_presence(org_id)
                
        except asyncio.CancelledError:
            pass
        except Exception as e:
            print(f"Org {org_id} presence heartbeat error: {e}")
    
    async def _broadcast_org_presence(self, org_id: int):
        """Broadcast presence data for a specific organization only"""
        if org_id not in self.org_presence:
            return
        
        presence_data = {
            user_id: {
                "status": data["status"],
                "last_seen": data["last_seen"],
                "is_driver": data["is_driver"],
                "app_state": data.get("app_state", "active"),
                "location": data.get("location")
            }
            for user_id, data in self.org_presence[org_id].items()
        }
        
        await self._safe_broadcast(
            org_id,
            "org_presence",
            {
                "org_id": org_id,
                "presence": presence_data,
                "timestamp": time.time()
            }
        )
    
    def get_org_presence_json(self, org_id: int) -> Optional[dict]:
        """Get organization-specific presence JSON"""
        if org_id not in self.org_presence:
            return None
        
        return {
            "org_id": org_id,
            "presence": self.org_presence[org_id],
            "timestamp": time.time()
        }
    
    async def background_cleanup(self):
        """Cleanup orphaned data from abnormal disconnects"""
        while True:
            await asyncio.sleep(300)  # Every 5 minutes
            
            current_time = time.time()
            users_to_cleanup = []
            
            # Find users who disappeared without proper disconnect
            for user_id, user_info in self.user_data.items():
                if (current_time - user_info["last_seen"] > 3600 and  # 1 hour inactive
                    user_id not in self.active_connections):          # Not connected
                    users_to_cleanup.append(user_id)
            
            # Clean them up
            for user_id in users_to_cleanup:
                await self._cleanup_user(user_id, send_last_seen=True)
            
            # Clean empty orgs
            orgs_to_cleanup = [org_id for org_id, users in self.org_connections.items() 
                              if not users]
            for org_id in orgs_to_cleanup:
                if org_id in self.org_connections:
                    del self.org_connections[org_id]
                if org_id in self.org_presence:
                    del self.org_presence[org_id]
                if org_id in self.org_heartbeat_tasks:
                    self.org_heartbeat_tasks[org_id].cancel()
                    del self.org_heartbeat_tasks[org_id]
            
            # Clean old offline notifications (users who haven't been online in 24h)
            old_offline = {uid for uid in self.offline_notified 
                          if current_time - (self.user_data.get(uid, {}).get("last_seen", 0)) > 86400}
            self.offline_notified -= old_offline

# -----------------------------
# FastAPI App
# -----------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Start background cleanup task
    cleanup_task = asyncio.create_task(manager.background_cleanup())
    yield
    # Shutdown
    cleanup_task.cancel()
    try:
        await cleanup_task
    except asyncio.CancelledError:
        pass

app = FastAPI(lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

manager = ConnectionManager()

# -----------------------------
# Core Functions
# -----------------------------
async def broadcast_to_user(user_id: int, message_type: str, payload: dict):
    if user_id not in manager.active_connections:
        return
    try:
        await manager.active_connections[user_id].send_json({
            "t": message_type,
            "d": payload
        })
    except:
        pass

async def handle_heartbeat(user_id: int, data: dict, db: AsyncSession):
    manager.update_heartbeat(user_id)
    
    # Broadcast status if user was potentially offline
    user_info = manager.user_data.get(user_id, {})
    if time.time() - user_info.get("last_seen", 0) > 60:
        await manager.broadcast_user_last_seen(user_id)
    
    # Update app state if provided
    app_state = data.get("app_state")
    if app_state:
        manager.update_app_state(user_id, app_state)
    
    roles = await manager.get_fresh_roles(user_id, db)
    
    # Update org presence for all organizations user belongs to
    for org_id in roles.keys():
        await manager._update_user_org_presence(user_id, org_id, is_online=True)
    
    lat = data.get("lat")
    lng = data.get("lng")
    if lat is not None and lng is not None:
        manager.update_location(user_id, lat, lng)
        for org_id, role in roles.items():
            if ws_has_permission({org_id: role}, "update_location"):
                await manager._safe_broadcast(
                    org_id,
                    "loc",
                    {"user_id": user_id, "coords": [lat, lng], "ts": time.time()}
                )

# -----------------------------
# WebSocket Endpoint
# -----------------------------
@app.websocket("/ws")
async def websocket_endpoint(
    websocket: WebSocket, 
    token: str = Query(...)
):
    await websocket.accept()
    
    try:
        # Use your existing security verification
        from dependencies.security import verify_websocket_token
        current_user = await verify_websocket_token(token)
    except ValueError as e:
        await websocket.close(code=1008, reason=str(e))
        return

    user_id = current_user["user_id"]
    await manager.connect(websocket, user_id)
    
    try:
        # Single DB connection per WebSocket session
        async with async_session() as db:
            # Store DB connection for reuse
            manager.user_data[user_id]["db_connection"] = db
            
            roles = await manager.get_fresh_roles(user_id, db)
            await manager.broadcast_user_last_seen(user_id)
            
            # Send initial org presence data for each org
            for org_id in roles.keys():
                org_presence = manager.get_org_presence_json(org_id)
                if org_presence:
                    await websocket.send_json({
                        "t": "org_presence",
                        "d": org_presence
                    })
        
            while True:
                try:
                    data = await asyncio.wait_for(websocket.receive_json(), timeout=60)
                    
                    # Basic message validation
                    if not isinstance(data, dict) or not data.get("type"):
                        continue
                    
                    message_type = data.get("type")
                    
                    if message_type == "heartbeat":
                        await handle_heartbeat(user_id, data, db)
                    
                    elif message_type == "location_update":
                        lat = data.get("lat")
                        lng = data.get("lng")
                        if lat is not None and lng is not None:
                            roles = await manager.get_fresh_roles(user_id, db)
                            manager.update_location(user_id, lat, lng)
                            for org_id, role in roles.items():
                                if ws_has_permission({org_id: role}, "update_location"):
                                    await manager._safe_broadcast(
                                        org_id,
                                        "loc",
                                        {"user_id": user_id, "coords": [lat, lng], "ts": time.time()}
                                    )
                    
                    elif message_type == "app_state":
                        app_state = data.get("state", "active")
                        manager.update_app_state(user_id, app_state)
                        await manager.broadcast_user_last_seen(user_id)
                        
                        # Update org presence with new app state
                        roles = manager.user_data[user_id].get("roles", {})
                        for org_id in roles.keys():
                            await manager._update_user_org_presence(user_id, org_id, is_online=True)
                    
                except asyncio.TimeoutError:
                    if manager.should_disconnect(user_id):
                        await websocket.close(code=1001, reason="No heartbeat for 2 minutes")
                        break
                
    except WebSocketDisconnect:
        print(f"User {user_id} disconnected gracefully")
    except Exception as e:
        print(f"WebSocket error for user {user_id}: {e}")
    finally:
        await manager.disconnect(user_id)

# -----------------------------
# REST Integration Endpoints
# -----------------------------
@app.post("/internal/invalidate-roles/{user_id}")
async def invalidate_user_roles(user_id: int):
    manager.invalidate_roles(user_id)
    return {"status": "success", "message": "Role cache invalidated"}

@app.get("/internal/org-presence/{org_id}")
async def get_org_presence(org_id: int):
    """Get organization-specific presence data"""
    presence_data = manager.get_org_presence_json(org_id)
    if presence_data:
        return presence_data
    else:
        return {"org_id": org_id, "presence": {}, "timestamp": time.time()}

@app.get("/internal/websocket-stats")
async def websocket_stats():
    org_presence_stats = {
        org_id: len(users) 
        for org_id, users in manager.org_presence.items()
    }
    
    return {
        "active_connections": len(manager.active_connections),
        "total_users_tracked": len(manager.user_data),
        "organizations_tracked": len(manager.org_connections),
        "offline_notifications_sent": len(manager.offline_notified),
        "org_presence_tracking": org_presence_stats,
        "active_org_heartbeats": len(manager.org_heartbeat_tasks)
    }

async def send_invitation_notification(user_id: int, invitation_data: dict):
    await broadcast_to_user(user_id, "invite", invitation_data)

async def send_order_notification(org_id: int, action: str, order_data: dict):
    await manager._safe_broadcast(org_id, "order", {"action": action, "data": order_data})

async def send_employee_update(org_id: int, action: str, user_id: int):
    await manager._safe_broadcast(org_id, "emp_update", {"action": action, "user_id": user_id})

async def broadcast_order_created(order_data: dict):
    await manager._safe_broadcast(order_data["org_id"], "order_created", order_data)

async def broadcast_order_updated(order_data: dict):
    await manager._safe_broadcast(order_data["org_id"], "order_updated", order_data)

async def broadcast_driver_assigned(order_data: dict):
    org_id = order_data["org_id"]
    driver_id = order_data.get("driver_id")
    await manager._safe_broadcast(org_id, "driver_assigned", order_data)
    if driver_id:
        await broadcast_to_user(driver_id, "order_assigned", order_data)

def get_websocket_manager():
    return manager

# -----------------------------
# Run Server
# -----------------------------
if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("WS_PORT", 8001))
    uvicorn.run("websocket_server:app", host="0.0.0.0", port=port, reload=True)