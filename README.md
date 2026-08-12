# Logisticly — Backend API

The backend powering **Logisticly**, a logistics & delivery management Android app. This FastAPI service provides organization management, order tracking, employee management, inventory, financial statistics, real-time presence/location via WebSockets, and offline sync support.

---

## Table of Contents

1. [Tech Stack](#-tech-stack)
2. [Architecture Overview](#-architecture-overview)
3. [Project Structure](#-project-structure)
4. [Getting Started](#-getting-started)
5. [Environment Variables](#-environment-variables)
6. [Authentication & Authorization](#-authentication--authorization)
7. [Role Permissions Matrix](#-role-permissions-matrix)
8. [API Reference](#-api-reference)
9. [WebSocket API](#-websocket-api)
10. [Database Schema](#-database-schema)
11. [Financial Calculations & Payroll](#-financial-calculations--payroll)
12. [Offline Sync](#-offline-sync)
13. [Error Handling](#-error-handling)
14. [Security Notes](#-security-notes)
15. [Development](#-development)
16. [Troubleshooting](#-troubleshooting)

---

## 🧰 Tech Stack

| Layer | Technology |
|-------|------------|
| **Language** | Python 3.10+ |
| **Framework** | FastAPI (ASGI) |
| **Server** | Uvicorn |
| **Database** | PostgreSQL (async) via SQLAlchemy 2.0 + asyncpg |
| **Authentication** | Firebase Authentication (ID token verification) + JWT (access & refresh tokens) |
| **Real-time** | WebSocket server (separate process, port 8001) |
| **Validation** | Pydantic v2 |
| **HTTP Client** | aiohttp (Firebase verification) |
| **Mobile SDK** | Firebase (Node.js package for mobile-side config) |

---

## 🏗 Architecture Overview

```
┌─────────────────────────────────────────────────────────────┐
│                     Android App                              │
│  ┌──────────────┐        ┌──────────────────────────────┐   │
│  │  REST calls  │        │  WebSocket connection        │   │
│  └──────┬───────┘        └──────┬───────────────────────┘   │
└─────────┼───────────────────────┼───────────────────────────┘
          │                       │
          ▼                       ▼
┌──────────────────┐   ┌──────────────────────────┐
│  FastAPI Server  │   │  WebSocket Server        │
│  (Port 8000)     │   │  (Port 8001)             │
│  main.py         │   │  websocket_server.py     │
│  ┌────────────┐  │   │  - Presence tracking     │
│  │ routes/    │  │   │  - Live locations        │
│  │ auth, org, │  │   │  - Order notifications   │
│  │ products,  │  │   └──────────┬───────────────┘
│  │ orders,    │  │              │
│  │ stats, ... │  │              │
│  └─────┬──────┘  │              │
└────────┼─────────┘              │
         │                        │
         ▼                        ▼
┌────────────────────────────────────────────┐
│           PostgreSQL Database             │
│  (asyncpg / SQLAlchemy async session)     │
└────────────────────────────────────────────┘
```

Key design principles:

- **Layered structure** — `routes/` (HTTP handlers) → `db/` (CRUD operations) → `models.py` (SQLAlchemy ORM).
- **100% async** — asyncpg, async SQLAlchemy sessions, async Firebase verification, async WebSocket handling.
- **Two servers** — The main FastAPI REST API (`main.py`) and a separate WebSocket server (`websocket_server.py`) for real-time features.
- **Role-based access control** — Centralized permission map in `dependencies/security.py`.
- **Archive fallback** — Statistics endpoints fall back to archived snapshots if live data is unavailable.
- **Financial engine** — Background recalculation of order financials, commissions, salaries, and payroll via `services/calc.py`.

---

## 📁 Project Structure

```
logisticly/
├── .env                        # Environment variables (see below)
├── main.py                     # FastAPI app entry point (REST API)
├── websocket_server.py         # WebSocket server (real-time engine)
├── models.py                   # SQLAlchemy ORM models & enums
├── init_db.py                  # Database table creation script
├── auth.py                     # JWT / Firebase auth helpers
├── package.json                # Node deps (Firebase SDK)
├── dataconnect/                # Firebase Data Connect config
│   ├── dataconnect.yaml
│   └── schema/
│
├── routes/                     # HTTP route handlers
│   ├── auth_routes.py          #   /api/v1/auth/* — Firebase login, refresh, logout
│   ├── user_routes.py          #   /api/v1/users/* — profile, password, orgs
│   ├── org_routes.py           #   /api/v1/orgs/* — organizations & members
│   ├── employee_routes.py      #   /api/v1/orgs/{org_id}/employees/*
│   ├── invitations_routes.py   #   /api/v1/invitations/*
│   ├── product_routes.py       #   /api/v1/orgs/{org_id}/products/*
│   ├── order_routes.py         #   /api/v1/orgs/{org_id}/orders/*
│   ├── statistics_routes.py    #   /api/v1/orgs/{org_id}/statistics/*
│   ├── expenses_routes.py      #   /api/v1/orgs/{org_id}/expenses/*
│   ├── sync_routes.py          #   /api/v1/sync/* — offline sync
│   ├── archive_routes.py       #   (empty stub — reserved)
│   ├── test_routes.py          #   Test endpoints
│   └── schemas.py              #   Shared Pydantic response schemas
│
├── db/                         # Database layer
│   ├── __init__.py             #   Engine/session factory re-exports
│   ├── db_config.py            #   Async engine & session setup
│   ├── user_crud.py            #   User CRUD
│   ├── org_crud.py             #   Organization CRUD
│   ├── order_crud.py           #   Order CRUD
│   ├── product_crud.py         #   Product CRUD
│   ├── employee_crud.py        #   Employee management
│   ├── audit_crud.py           #   Stats / commissions / salaries
│   ├── organization_statistics_crud.py  #   Expenses & financial summary
│   ├── sync_crud.py            #   Offline sync hashes/tokens
│   └── archive_crud.py         #   Archive snapshot fallback
│
├── dependencies/
│   └── security.py             # JWT decode, role-permission checking
│
├── services/
│   ├── calc.py                 # Financial engine (salaries, commissions, payroll)
│   └── user_service.py         # User business logic
│
├── functions/                  # Firebase Functions (optional)
│   ├── main.py                 #   Firebase signup/login/recovery endpoints
│   └── requirements.txt
│
├── products/                   # Product image storage
│   └── org_{org_id}/           #   Per-organization image folders
│
└── utils/
    └── crypto.py               # Crypto helpers
```

---

## 🚀 Getting Started

### Prerequisites

- **Python 3.10+**
- **PostgreSQL** (recommend 14+)
- A **Firebase project** with phone authentication enabled (for signup/login)
- `pip` and optionally `venv`

### 1. Clone & Install

```bash
git clone <your-repo-url>
cd logisticly
python -m venv .venv
.venv\Scripts\activate        # Windows
# or: source .venv/bin/activate   (macOS/Linux)

pip install fastapi uvicorn sqlalchemy[asyncio] asyncpg pyjwt aiohttp python-dotenv pydantic
```

> The project relies on these primary Python libraries:
> `fastapi`, `uvicorn`, `sqlalchemy`, `asyncpg`, `PyJWT`, `aiohttp`, `python-dotenv`, `pydantic`.

### 2. Configure Environment

Copy the variables below into your `.env` file (see [Environment Variables](#-environment-variables)).

### 3. Initialize the Database

```bash
python init_db.py
```

This runs `Base.metadata.create_all()` to create all tables from `models.py`. No seed data is inserted.

### 4. Start the REST API

```bash
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

Or run directly:

```bash
python main.py
```

### 5. Start the WebSocket Server

```bash
uvicorn websocket_server:app --host 0.0.0.0 --port 8001 --reload
```

Or run directly:

```bash
python websocket_server.py
```

### 6. Verify

- Interactive Swagger docs → **http://localhost:8000/docs**
- ReDoc → **http://localhost:8000/redoc**
- Health check → **http://localhost:8000/health**
- API status → **http://localhost:8000/api/v1/status**

---

## 🔐 Environment Variables

A `.env.example` file is included at the root of the repository. Copy this template to `.env` and fill in the values for your setup:

```bash
cp .env.example .env
```

| Variable | Description | Default / Example |
|----------|-------------|-------------------|
| `DATABASE_URL` | Optional PostgreSQL async connection override URL | `postgresql+asyncpg://user:pass@host:port/dbname` |
| `DB_USER` | Database user (used if `DATABASE_URL` is not provided) | `postgres` |
| `DB_PASSWORD` | Database password (used if `DATABASE_URL` is not provided) | — |
| `DB_HOST` | Database host (used if `DATABASE_URL` is not provided) | `localhost` |
| `DB_PORT` | Database port (used if `DATABASE_URL` is not provided) | `5432` |
| `DB_NAME` | Database name (used if `DATABASE_URL` is not provided) | `logisticly` |
| `FIREBASE_CREDENTIALS` | Path to the Firebase Service Account JSON file (critical for backend ops) | `firebase-service-account.json` |
| `FIREBASE_API_KEY` | Firebase Web API Key for email/password and lookup REST endpoints | — |
| `JWT_SECRET` | Secret used to sign/verify JWT tokens (Required, fails fast if missing) | — |
| `PORT` | Port for the main REST API | `8000` |
| `HOST` | Bind host for the REST API | `0.0.0.0` |

> ⚠️ **Configuration Note:** There are no hard-coded fallback credentials or secrets. The application will fail fast on startup if key environment variables like `JWT_SECRET` or `FIREBASE_CREDENTIALS` are not supplied.

---

## 🔑 Authentication & Authorization

### Flow

1. The Android app signs the user in via **Firebase Authentication** (phone-based) and obtains a Firebase **ID token**.
2. The app sends this ID token to `POST /api/v1/auth/firebase-login` along with the user's name.
3. The server verifies the token against Firebase's `identitytoolkit.googleapis.com/v1/accounts:lookup` endpoint.
4. If the user doesn't exist, a new `users` row is created (`is_new: true`).
5. The server returns a **JWT access token** (valid 60 minutes) and a **JWT refresh token** (valid 7 days, stored in DB).
6. All subsequent requests send `Authorization: Bearer <access_token>`.

### Token Details

| Token | Expiry | Stored in DB | Purpose |
|-------|--------|--------------|---------|
| Access token | 60 minutes | No | Sent in `Authorization: Bearer` header |
| Refresh token | 7 days | Yes (`refresh_tokens` table, `hashed`-style plain JWT) | `POST /api/v1/auth/refresh` to get a new access token |

### Endpoints

| Endpoint | Purpose |
|----------|---------|
| `POST /api/v1/auth/firebase-login` | Exchange Firebase ID token for JWT pair |
| `POST /api/v1/auth/refresh` | Get a new access token from refresh token |
| `POST /api/v1/auth/logout` | Revoke a refresh token |
| `GET /api/v1/auth/me` | Get current authenticated user info |
| `POST /api/v1/auth/password-reset/email` | Firebase email password reset |
| `POST /api/v1/auth/password-reset/phone` | Firebase phone password reset |
| `GET /api/v1/auth/health` | Auth service health |

> **Legacy Firebase endpoints** also exist under `functions/main.py` (mounted at `/api/v1`): `POST /signup`, `POST /login`, `POST /verify_token`, and `/recovery/*` routes.

### Authorization Model

- **`get_current_user`** (from `auth.py` or `dependencies/security.py`) — decodes the JWT and resolves the user.
- **`org_permission_required(permission)`** — validates that the caller is a member of `org_id` (path param) **and** that their role has the required permission.
- **`require_org_member`** — validates org membership only.
- **`permission_required(permission)`** — checks that any of the caller's org memberships grant the permission.
- **`ws_has_permission(roles, permission)`** — WebSocket-side permission check.

---

## 👥 Role Permissions Matrix

Defined in `dependencies/security.py` (`ROLE_PERMISSIONS`). Roles are stored per-user-per-org in `user_organizations.role`.

| Permission | owner | admin | dispatcher | operator | driver |
|------------|:-----:|:-----:|:----------:|:--------:|:------:|
| `read_all_users` | ✅ | ✅ | — | — | — |
| `read_team_users` | ✅ | ✅ | ✅ | — | — |
| `read_region_orders` | ✅ | ✅ | ✅ | ✅ | — |
| `update_orders` | ✅ | ✅ | ✅ | — | — |
| `read_orders` | ✅ | ✅ | ✅ | — | — |
| `invite_employee` | ✅ | ✅ | ✅ | — | — |
| `delete_employee` | ✅ | ✅ | — | — | — |
| `update_users` | ✅ | ✅ | — | — | — |
| `read_employee_updates` | ✅ | ✅ | ✅ | — | — |
| `change_user_role` | ✅ | — | — | — | — |
| `create_product` | ✅ | — | — | — | — |
| `update_location` | ✅ | ✅ | ✅ | ✅ | ✅ |
| `read_my_orders` | ✅ | ✅ | ✅ | ✅ | ✅ |

---

## 📡 API Reference

All routes are prefixed with **`/api/v1`** unless noted.

### System

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/` | — | Root welcome + version |
| GET | `/health` | — | Health check for load balancers |
| GET | `/api/v1/status` | — | API operational status |

### Authentication (`routes/auth_routes.py`)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/api/v1/auth/firebase-login` | Firebase ID token | Login/signup via Firebase |
| POST | `/api/v1/auth/refresh` | Refresh token in body | Issue new access token |
| POST | `/api/v1/auth/logout` | Bearer + refresh token | Revoke refresh token |
| GET | `/api/v1/auth/me` | Bearer | Current user info |
| POST | `/api/v1/auth/password-reset/email` | Body | Firebase email reset |
| POST | `/api/v1/auth/password-reset/phone` | Body | Firebase phone reset |
| GET | `/api/v1/auth/health` | — | Auth health |

### Users (`routes/user_routes.py`)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/api/v1/users/me` | Bearer | Get own profile |
| PUT | `/api/v1/users/update-name` | Bearer | Update display name |
| POST | `/api/v1/users/change-password` | Bearer | Change password |
| POST | `/api/v1/users/change-email` | Bearer | Change recovery email |
| POST | `/api/v1/users/change-phone` | Bearer | Change phone |
| POST | `/api/v1/users/logout` | Bearer | Logout (revokes tokens) |
| GET | `/api/v1/users/organizations` | Bearer | List user's orgs |
| GET | `/api/v1/users/{user_id}/profile` | Bearer | View another user's profile |

### Organizations (`routes/org_routes.py`)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/api/v1/orgs/create` | Bearer | Create organization |
| GET | `/api/v1/orgs/` | Bearer | List my organizations |
| GET | `/api/v1/orgs/{org_id}` | Bearer + member | Get org details |
| PUT | `/api/v1/orgs/{org_id}` | Bearer + permission | Update org |
| DELETE | `/api/v1/orgs/{org_id}` | Bearer + permission | Delete org |
| GET | `/api/v1/orgs/{org_id}/members` | Bearer + member | List members |
| PUT | `/api/v1/orgs/{org_id}/members/role` | Bearer + permission | Change member role |
| DELETE | `/api/v1/orgs/{org_id}/members/{user_id}` | Bearer + permission | Remove member |
| GET | `/api/v1/orgs/{org_id}/my-role` | Bearer + member | My role in org |
| GET | `/api/v1/orgs/{org_id}/permissions` | Bearer + member | My permissions in org |
| GET | `/api/v1/orgs/{org_id}/stats` | Bearer + member | Org statistics |
| GET | `/api/v1/orgs/{org_id}/members/{user_id}/role` | Bearer + member | Get member's role |

### Employees (`routes/employee_routes.py`)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/api/v1/orgs/{org_id}/employees/invitations` | `invite_employee` | Invite a user to org |
| POST | `/api/v1/orgs/{org_id}/employees/invitations/respond` | Bearer | Accept/decline invitation |
| GET | `/api/v1/orgs/{org_id}/employees/invitations/pending` | Bearer | Pending invitations for me |
| GET | `/api/v1/orgs/{org_id}/employees/invitations/{invitation_id}` | Bearer | Invitation details |
| DELETE | `/api/v1/orgs/{org_id}/employees/invitations/{invitation_id}` | Bearer | Cancel invitation |
| GET | `/api/v1/orgs/{org_id}/employees/invitations/org-pending` | Bearer | Pending invitations for org |
| GET | `/api/v1/orgs/{org_id}/employees/` | Bearer + member | List employees |
| PUT | `/api/v1/orgs/{org_id}/employees/role` | `change_user_role` / permission | Update employee role |
| DELETE | `/api/v1/orgs/{org_id}/employees/{user_id}` | `delete_employee` | Remove employee |
| GET | `/api/v1/orgs/{org_id}/employees/{user_id}/details` | Bearer | Employee details |

### Invitations (`routes/invitations_routes.py`)

Global invitation management (also exposed under org-scoped employee routes).

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/api/v1/invitations/my-pending` | Bearer | My pending invitations |
| POST | `/api/v1/invitations/accept` | Bearer | Accept invitation (body: `{ "invitation_id": int, "accept": true }`) |
| POST | `/api/v1/invitations/decline` | Bearer | Decline invitation (body: `{ "invitation_id": int, "accept": false }`) |
| GET | `/api/v1/invitations/{invitation_id}` | Bearer | Invitation details |

### Products (`routes/product_routes.py`)

All under `/api/v1/orgs/{org_id}/products`:

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/create` | `create_product` / org permission | Create product |
| POST | `/{product_id}/image` | Bearer + member | Upload product image |
| GET | `/{product_id}` | Bearer + member | Get product |
| GET | `/` | Bearer + member | List products (paginated) |
| PUT | `/{product_id}` | Org permission | Update product |
| DELETE | `/{product_id}` | Org permission | Delete product |
| PATCH | `/{product_id}/stock` | Org permission | Update stock quantity |
| GET | `/search/{search_term}` | Bearer + member | Search products |
| GET | `/reports/expired` | Bearer + member | Expired products |
| GET | `/reports/out-of-stock` | Bearer + member | Out-of-stock products |
| GET | `/reports/low-stock` | Bearer + member | Low-stock products |
| GET | `/reports/near-expiry` | Bearer + member | Near-expiry products |
| GET | `/sku/{sku}` | Bearer + member | Get product by SKU |

### Orders (`routes/order_routes.py`)

All under `/api/v1/orgs/{org_id}/orders`:

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/` | `update_orders` | Create order |
| PUT | `/{order_id}/status` | `update_orders` | Update status (triggers financials on `completed`) |
| PUT | `/{order_id}/assign-driver` | `update_orders` | Assign driver (pending → accepted) |
| PUT | `/{order_id}/unassign-driver` | `update_orders` | Unassign driver (accepted → pending) |
| DELETE | `/{order_id}` | `update_orders` | Delete order |
| POST | `/bulk/status` | `update_orders` | Bulk status update |
| GET | `/` | Bearer + member | List org orders |
| GET | `/my-orders` | Bearer + member | Orders placed by me |
| GET | `/driver-orders` | Bearer + member | Orders assigned to me as driver |
| GET | `/{order_id}` | Bearer + member | Get order |
| POST | `/search/{search_term}` | Bearer + member | Search orders |

### Statistics (`routes/statistics_routes.py`)

All under `/api/v1/orgs/{org_id}/statistics`:

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/employee` | Org permission | Create/update employee daily stats |
| GET | `/employee` | Org member | List employee statistics |
| GET | `/employees/{employee_id}/salary` | Org member | Get employee salary |
| POST | `/employees/{employee_id}/salary` | Org permission | Set employee salary |
| GET | `/employees/{employee_id}/statistics` | Org member | Employee statistics history |
| GET | `/employees/{employee_id}/commission` | Org member | Employee commissions |
| POST | `/employees/{employee_id}/payroll` | Org member | Calculate payroll for employee |
| POST | `/commission` | Org permission | Create/update commission |
| GET | `/commission` | Org member | List commissions |
| POST | `/organization` | Org permission | Update org stats |
| GET | `/organization` | Org member | List org statistics |
| POST | `/expenses` | Org permission | Create expense |
| GET | `/expenses` | Org member | List expenses |
| GET | `/expenses/summary` | Org member | Expense summary by category |
| GET | `/financial-summary` | Org member | Financial summary |
| GET | `/dashboard` | Org member | Dashboard aggregate stats |
| POST | `/refresh` | Org permission | Recalculate/refresh stats |
| GET | `/salaries` | Org member | List all salaries in org |
| GET | `/employees/{employee_id}/salary-history` | Org member | Salary change history |

### Expenses (`routes/expenses_routes.py`)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/api/v1/orgs/{org_id}/expenses/` | Org permission | Create expense |
| GET | `/api/v1/orgs/{org_id}/expenses/` | Org member | List expenses |

> Note: Expense endpoints are also mirrored in the statistics router (`/statistics/expenses`).

### Sync (`routes/sync_routes.py`)

All under `/api/v1/sync` — support offline-first sync by returning master hashes and per-table token strings:

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/{user_id}/{org_id}/product-images` | Member | Image sync hashes |
| POST | `/{user_id}/{org_id}/product-images/master-token` | Member | Image master tokens |
| POST | `/{user_id}/{org_id}/product-images/get-data` | Member | Image URLs for product IDs |
| GET | `/{user_id}/{org_id}/all-product-images` | Member | All image URLs |
| GET | `/{user_id}/home` | Member | Home-screen sync hashes |
| GET | `/{user_id}/settings` | Member | Settings sync hashes |
| GET | `/{user_id}/me` | Member | User profile sync hashes |
| POST | `/{user_id}/{org_id}/get-tables` | Member | Table-level sync hashes |
| GET | `/{user_id}/{org_id}/user` | Member | User-role sync data |
| GET | `/{user_id}/{org_id}/admin` | Admin | Admin sync data |
| GET | `/{user_id}/{org_id}/owner` | Owner | Owner sync data |
| GET | `/{user_id}/{org_id}/dispatcher` | Dispatcher | Dispatcher sync data |
| GET | `/{user_id}/{org_id}/driver` | Driver | Driver sync data |
| GET | `/{user_id}/{org_id}/operator` | Operator | Operator sync data |
| POST | `/{user_id}/{org_id}/master-token` | Member | Master token strings |
| POST | `/{user_id}/{org_id}/get-data` | Member | Sync data by table |

---

## 🔌 WebSocket API

Runs as an independent FastAPI app on **port 8001** (`WS_PORT`). It shares the same PostgreSQL database.

### Connect

```
ws://<host>:8001/ws?token=<JWT access token>
```

The server validates the JWT and on success:

1. Sends initial `org_presence` data for each org the user belongs to.
2. Registers the user in live presence tracking.
3. If another device is already connected for the same user, the **old session is closed with code `4001`** and the new session receives `session_warning`.

### Client → Server Messages

| `type` | Payload | Description |
|--------|---------|-------------|
| `heartbeat` | `{ "app_state": "active"\|"background", "lat": number?, "lng": number? }` | Keep-alive. Updates last-seen, app state, and broadcasts location if `lat`/`lng` provided. Sent every ~60s. |
| `location_update` | `{ "lat": number, "lng": number }` | Update live location; broadcast to org if the user has `update_location` permission. Movement threshold ~10m to reduce traffic. |
| `app_state` | `{ "state": "active"\|"background" }` | Update app foreground/background state (affects whether location broadcasts are delivered). |

### Server → Client Messages

Every message has the shape `{ "t": <type>, "d": <payload> }`.

| `t` | Payload | Description |
|-----|---------|-------------|
| `session_warning` | `{ "message" }` | Another device connected; this session will be closed. |
| `org_presence` | `{ "org_id", "presence": { user_id: { status, last_seen, is_driver, app_state, location } }, "timestamp" }` | Full presence snapshot for an org (sent on connect and every 35s heartbeat). |
| `loc` | `{ "user_id", "coords": [lat, lng], "ts" }` | Live location broadcast for a user. |
| `last_seen` | `{ "user_id", "last_seen", "status": "online"\|"offline" }` | User online/offline transitions. |
| `order_created` | Order object | New order created. |
| `order_updated` | Order object | Order status/fields updated. |
| `driver_assigned` | Order object | A driver was assigned to an order. |
| `order_assigned` | Order object | Sent directly to the assigned driver — “you have a new order”. |
| `order` | `{ "action", "data" }` | Generic order event. |
| `invite` | Invitation object | New invitation sent to a specific user. |
| `emp_update` | `{ "action", "user_id" }` | Employee role change / removal. |

### Presence Heartbeat Rules

- Presence cleanup runs every **35 seconds** per org.
- User is marked **offline** if no heartbeat for **70 seconds**.
- User is **removed** from presence if offline for **105 seconds**.
- Connection times out at **2 minutes** without any heartbeat → server closes with code `1001`.

### Internal REST Endpoints (on the WS server)

| Method | Path | Description |
|--------|------|-------------|
| POST | `/internal/invalidate-roles/{user_id}` | Invalidate cached roles for a user |
| GET | `/internal/org-presence/{org_id}` | Get org presence JSON |
| GET | `/internal/websocket-stats` | Connection/presence metrics |

> ⚠️ **Known issue:** The import `from dependencies.security import verify_websocket_token` in `websocket_server.py` references a function that is **not currently defined** in `dependencies/security.py`. This will raise an `ImportError` when a client tries to connect. To fix, implement `verify_websocket_token(token) -> dict` (returning at least `{"user_id": int}`) in `dependencies/security.py`, e.g. by decoding the JWT with `JWT_SECRET` and extracting the `sub` claim.

---

## 🗄 Database Schema

All tables are created via SQLAlchemy `Base.metadata.create_all()` in `init_db.py`.

### Enums

| Enum | Values | Used In |
|------|--------|---------|
| `OrgRole` | `admin`, `dispatcher`, `driver`, `operator`, `owner` | `user_organizations.role` |
| `OrderStatus` | `pending`, `accepted`, `in_progress`, `completed`, `cancelled` | `orders.status` |
| `InvitationStatus` | `pending`, `accepted`, `declined` | `invitations.status` |
| `CommissionStatus` | `pending`, `paid`, `cancelled` | `employee_commission.status` |
| `AuditAction` | `created`, `updated`, `deleted`, `archived` | Audit/statistics tables |

### Tables

| Table | Key Fields | Purpose |
|-------|-----------|---------|
| `users` | `id`, `firebase_uid`, `name`, `phone_number`, `email`, timestamps | App users |
| `organizations` | `id`, `name`, `description`, `owner_id`, `created_by`, timestamps | Organizations |
| `user_organizations` | `user_id`, `org_id`, `role` (OrgRole), `joined_at` | Membership & role join table |
| `products` | `id`, `org_id`, `name`, `sku`, `price`, `stock_quantity`, `expiry_date`, `image_url`, timestamps | Inventory items |
| `orders` | `id`, `org_id`, `user_id` (creator), `driver_id`, `product_details` (JSON), `total_price`, `default_location`, `customer_name`, `customer_phone`, `manual_location_text`, `manual_location_coord`, `status` (OrderStatus), timestamps | Delivery orders |
| `refresh_tokens` | `id`, `user_id`, `token`, `device_info`, `expires_at`, `revoked` | JWT refresh token store |
| `invitations` | `id`, `org_id`, `invitee_id`, `inviter_id`, `role`, `status` (InvitationStatus), timestamps | Org membership invitations |
| `employee_statistics` | `id`, `user_id`, `org_id`, `period_year`, `period_month`, `period_day`, `orders_placed`, `total_sales`, `deliveries_completed`, `orders_processed`, `commission_earned`, `updated_at` | Daily/periodic employee stats |
| `employee_commission` | `id`, `user_id`, `org_id`, `period_month`, `period_year`, `commission_total`, `orders_completed`, `deliveries_completed`, `status` (CommissionStatus) | Monthly commissions |
| `employee_salaries` | `id`, `user_id`, `org_id`, `base_salary`, `role`, `updated_by`, timestamps | Current salary per employee |
| `employee_salary_history` | `id`, `employee_id`/`user_id`, `org_id`, `previous_salary`, `new_salary`, `change_reason`, `changed_by`, timestamp | Salary change audit |
| `employee_salary_audit` | audit fields + `audit_action` (AuditAction) | Salary audit trail |
| `organization_statistics` | `id`, `org_id`, `period_month`, `period_year`, aggregated fields, `updated_by` | Per-period org aggregates |
| `organization_expenses` | `id`, `org_id`, `category`, `amount`, `period_month`, `period_year`, `description`, `created_by` | Expense records |
| `organization_expense_audit` | audit fields + `audit_action` | Expense audit trail |
| `org_sync_state` | `org_id`, `table_name`, `token_string`, `master_hash`, timestamps | Offline sync state per org per table |

---

## 💰 Financial Calculations & Payroll

The financial engine lives in `services/calc.py` and `db/audit_crud.py`.

- **Order financials** — When an order transitions to `completed`, `recalculate_order_financials(order_id)` runs in the background (see `routes/order_routes.py`), updating employee stats, commissions, and org aggregates.
- **Commissions** — Default commission rate is **10%** (`commission_rate = 0.1`) of the driver's delivery sales for the period.
- **Daily granularity** — Employee statistics are tracked with `period_day` in addition to month/year, enabling day-level reporting.
- **Payroll** — `POST /statistics/employees/{employee_id}/payroll` computes an employee's earnings for a period based on salary + commissions.
- **Salary history** — Every salary change creates a `employee_salary_history` row with reason and actor.
- **Financial summary** — `GET /statistics/financial-summary` aggregates revenue (from completed orders), expenses (from `organization_expenses`), and net profit.
- **Archive fallback** — If live statistics are absent, endpoints read from the archive tables (`db/archive_crud.py`) and return a `"source": "archive"` field instead of `"database"`.

---

## 🔄 Offline Sync

The sync system supports iOS/Android offline-first usage:

1. **Hashes** — `GET /sync/{user_id}/{org_id}/...` returns `{ "hashes": { table_or_key: hash } }` per role (`admin`, `owner`, `dispatcher`, `driver`, `operator`) or for home/settings/me.
2. **Master tokens** — `POST .../master-token` returns per-table token strings stored in `org_sync_state`.
3. **Data pull** — `POST .../get-data` receives `{ "table_names": [...] }` and returns the actual rows, so the client can diff against its local copy and pull only what changed.

This enables the app to work with a local database/cache and sync incrementally when back online.

---

## ⚠️ Error Handling

A global exception handler in `main.py` catches unhandled exceptions and returns:

```json
{
  "error": "Internal server error",
  "message": "An unexpected error occurred",
  "path": "/api/v1/..."
}
```

Common status codes used across the API:

| Code | Meaning |
|------|---------|
| `200` | OK |
| `201` | Created |
| `400` | Bad request / validation error |
| `401` | Missing/expired/invalid token |
| `403` | Not a member / insufficient role permission |
| `404` | Resource not found |
| `500` | Server error |

Standard error body from `HTTPException` includes a `detail` message, e.g. `"Forbidden: role 'operator' lacks 'update_orders' permission"`.

---

## 🛡 Security Notes

⚠️ **Important production considerations:**

1. **Environment Integrity** — All hard-coded fallback secrets and connection parameters have been fully scrubbed from the codebase. The app enforces a fail-fast startup behavior if required settings such as `JWT_SECRET` or `FIREBASE_CREDENTIALS` are absent from the environment.
2. **JWT Security** — Set a strong, randomly-generated secret for `JWT_SECRET` (e.g. `openssl rand -hex 32`) in production to prevent arbitrary token signing.
3. **Firebase Configuration** — Ensure `FIREBASE_CREDENTIALS` points to a securely permissions-restricted Firebase Service Account JSON, outside of any publicly committable directories. Keep `FIREBASE_API_KEY` restricted to authorized APIs in the Google Cloud Console.
4. **CORS** — The REST API restricts origins to development environments by default. Remember to extend the CORS middleware parameters in `main.py` before hosting in production.
5. **Database Authentication** — Keep database host and credential configurations private, supplying them strictly through environment variables.
6. **File uploads** — Product images are saved under `products/org_{org_id}/`. Implement request payload size limiting and MIME-type validation before exposing image upload routes to production.

---

## 🛠 Development

### Adding a New Endpoint

1. Create/modify a router in `routes/` (e.g. `routes/example_routes.py`).
2. Define an `APIRouter` with prefix + tags, e.g.:
   ```python
   router = APIRouter(prefix="/orgs/{org_id}/example", tags=["example"])
   ```
3. Add Pydantic request/response schemas (either inline or in `routes/schemas.py`).
4. Protect the endpoint with `Depends(get_current_user)` or `Depends(org_permission_required("some_permission"))`.
5. Register it in `main.py`:
   ```python
   app.include_router(example_router, prefix="/api/v1")
   ```
6. The new route appears automatically in `/docs`.

### Running with Hot Reload

```bash
uvicorn main:app --reload            # REST API on :8000
uvicorn websocket_server:app --reload --port 8001   # WS on :8001
```

### Testing

- Use **Swagger UI** at `/docs` for interactive endpoint testing.
- `routes/test_routes.py` contains additional test endpoints for development.

---

## 🔧 Troubleshooting

| Problem | Likely Cause / Fix |
|---------|-------------------|
| `Firebase API key not configured` | `FIREBASE_API_KEY` missing in `.env`. |
| Missing required env vars | Ensure `.env` is correctly populated with all variables specified in `.env.example`. |
| `sqlalchemy.exc.OperationalError` on startup | PostgreSQL not running, or `DATABASE_URL` / `DB_*` credentials incorrect. Verify host/port/name. |
| `505` stats look empty | Stats may be in the archive — check the `"source"` field in the response. |
| WebSocket closes with code `1008` | Invalid/expired token in `?token=` param. |
| WebSocket raises `ImportError: cannot import name 'verify_websocket_token'` | Known bug — `verify_websocket_token` must be implemented in `dependencies/security.py` (decode JWT and return `{"user_id": ...}`). |
| `POST /orders/` returns 403 | Your role lacks `update_orders` permission — check the [permissions matrix](#-role-permissions-matrix). |
| Product image 404 | The org's image folder under `products/org_{org_id}/` may be missing or the file was moved. |
| `init_db.py` fails with syntax error | The file's `async def init_db()` body may be misindented (known issue) — ensure lines inside the function are indented. |

---

## 📄 License

Proprietary — © Logisticly. All rights reserved.