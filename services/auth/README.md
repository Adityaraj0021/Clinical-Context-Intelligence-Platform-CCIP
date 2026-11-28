# Auth Service

User authentication, authorization, and tenant management microservice.

## Purpose

The Auth Service is the central authentication and authorization hub for the Clinical Context Intelligence Platform. It manages:
- User registration and login
- JWT token generation and refresh
- Multi-tenant organization management
- Role-based access control (RBAC)
- Session management

## Architecture

### Technology Stack
- **Framework:** FastAPI 0.104+
- **Database:** PostgreSQL with SQLAlchemy 2.0+ (async)
- **Authentication:** JWT (JSON Web Tokens) via python-jose
- **Password Hashing:** bcrypt via passlib
- **Caching:** Redis for session storage
- **Migrations:** Alembic

### Database Schema

**Schema:** `auth_schema`

**Tables:**

1. **tenants** - Multi-tenant organizations
   - `id` (UUID, PK)
   - `name`, `slug` (unique)
   - `settings` (JSONB)
   - `is_active`, timestamps

2. **users** - Platform users
   - `id` (UUID, PK)
   - `tenant_id` (FK → tenants.id)
   - `email`, `phone`, `password_hash`
   - `full_name`, `role`
   - `is_active`, `is_verified`
   - `mfa_enabled`, `mfa_secret`
   - `last_login_at`, timestamps
   - **Unique:** (tenant_id, email)

3. **sessions** - Active user sessions
   - `id` (UUID, PK)
   - `user_id` (FK → users.id)
   - `refresh_token_jti`, `access_token_jti`
   - `ip_address`, `user_agent`
   - `expires_at`, `revoked_at`, timestamps

### Roles

- **`patient`** - End users (patients)
- **`physician`** - Healthcare providers (doctors, nurses)
- **`hospital_admin`** - Hospital/clinic administrators
- **`admin`** - System administrators (super users)

## API Endpoints

### Authentication Endpoints

#### POST `/api/v1/auth/register`
Register a new user account.

**Request:**
```json
{
  "email": "user@example.com",
  "password": "SecurePass123!",
  "full_name": "John Doe",
  "role": "patient",
  "phone": "+91-9876543210"
}
```

**Response:**
```json
{
  "success": true,
  "message": "Registration successful",
  "data": {
    "user_id": "uuid",
    "email": "user@example.com",
    "role": "patient"
  }
}
```

---

#### POST `/api/v1/auth/login`
Authenticate and receive JWT tokens.

**Request:**
```json
{
  "email": "user@example.com",
  "password": "SecurePass123!"
}
```

**Response:**
```json
{
  "success": true,
  "message": "Login successful",
  "data": {
    "access_token": "eyJ...",
    "refresh_token": "eyJ...",
    "token_type": "Bearer",
    "expires_in": 900,
    "user": {
      "id": "uuid",
      "email": "user@example.com",
      "role": "patient",
      "full_name": "John Doe"
    }
  }
}
```

---

#### POST `/api/v1/auth/refresh`
Refresh an expired access token.

**Request:**
```json
{
  "refresh_token": "eyJ..."
}
```

**Response:**
```json
{
  "success": true,
  "message": "Token refreshed",
  "data": {
    "access_token": "eyJ...",
    "token_type": "Bearer",
    "expires_in": 900
  }
}
```

---

#### POST `/api/v1/auth/logout`
Invalidate all active sessions (requires authentication).

**Headers:**
```
Authorization: Bearer {access_token}
```

**Response:**
```json
{
  "success": true,
  "message": "Logged out successfully"
}
```

---

#### GET `/api/v1/auth/me`
Get current user profile (requires authentication).

**Headers:**
```
Authorization: Bearer {access_token}
```

**Response:**
```json
{
  "success": true,
  "data": {
    "id": "uuid",
    "tenant_id": "uuid",
    "email": "user@example.com",
    "full_name": "John Doe",
    "role": "patient",
    "is_active": true,
    "created_at": "2026-11-01T10:00:00Z"
  }
}
```

---

#### POST `/api/v1/auth/password/change`
Change current user's password (requires authentication).

**Headers:**
```
Authorization: Bearer {access_token}
```

**Request:**
```json
{
  "current_password": "OldPass123!",
  "new_password": "NewSecurePass456!"
}
```

**Response:**
```json
{
  "success": true,
  "message": "Password changed successfully"
}
```

---

### Admin Endpoints

#### GET `/api/v1/admin/users`
List users in the current tenant (admin/hospital_admin only).

**Query Parameters:**
- `page` (int, default: 1)
- `page_size` (int, default: 20)
- `role` (string, optional): Filter by role

**Headers:**
```
Authorization: Bearer {admin_access_token}
```

**Response:**
```json
{
  "success": true,
  "data": {
    "users": [
      {
        "id": "uuid",
        "email": "user@example.com",
        "full_name": "John Doe",
        "role": "patient",
        "is_active": true,
        "created_at": "2026-11-01T10:00:00Z"
      }
    ],
    "total": 100,
    "page": 1,
    "page_size": 20,
    "total_pages": 5
  }
}
```

---

#### PUT `/api/v1/admin/users/{user_id}`
Update a user's profile (admin only).

**Headers:**
```
Authorization: Bearer {admin_access_token}
```

**Request:**
```json
{
  "full_name": "John Updated Doe",
  "role": "physician",
  "is_active": true
}
```

**Response:**
```json
{
  "success": true,
  "message": "User updated",
  "data": {
    "id": "uuid",
    "email": "user@example.com",
    "full_name": "John Updated Doe",
    "role": "physician"
  }
}
```

---

#### POST `/api/v1/admin/tenants`
Create a new tenant (admin only).

**Headers:**
```
Authorization: Bearer {admin_access_token}
```

**Request:**
```json
{
  "name": "City General Hospital",
  "slug": "city-general",
  "settings": {}
}
```

**Response:**
```json
{
  "success": true,
  "message": "Tenant created",
  "data": {
    "id": "uuid",
    "name": "City General Hospital",
    "slug": "city-general",
    "is_active": true,
    "created_at": "2026-11-01T10:00:00Z"
  }
}
```

---

#### GET `/api/v1/admin/tenants`
List all tenants (admin only).

**Headers:**
```
Authorization: Bearer {admin_access_token}
```

**Response:**
```json
{
  "success": true,
  "data": [
    {
      "id": "uuid",
      "name": "City General Hospital",
      "slug": "city-general",
      "is_active": true,
      "created_at": "2026-11-01T10:00:00Z"
    }
  ]
}
```

---

## Internal Architecture

### Directory Structure
```
services/auth/
├── app/
│   ├── __init__.py
│   ├── config.py        # Environment configuration
│   ├── database.py      # SQLAlchemy async engine
│   ├── main.py          # FastAPI application
│   ├── models.py        # Tenant, User, Session models
│   ├── router.py        # API endpoints
│   ├── schemas.py       # Pydantic request/response models
│   └── service.py       # Business logic
├── alembic/
│   ├── env.py
│   └── versions/
│       └── 001_initial_auth_schema.py
├── tests/
│   ├── __init__.py
│   └── test_auth.py     # 13 unit tests
├── alembic.ini
├── Dockerfile
├── requirements.txt
└── README.md
```

### Service Layer (`service.py`)

**AuthService** class handles:
- User registration with password hashing
- Login with JWT token generation
- Token refresh logic
- Session management
- User CRUD operations
- Tenant management

**Key Methods:**
- `register()` - Create new user
- `login()` - Authenticate and create session
- `refresh_token()` - Generate new access token
- `logout()` - Revoke all user sessions
- `get_user_by_id()` - Fetch user details
- `change_password()` - Update user password
- `list_users()` - Paginated user list
- `update_user()` - Modify user data
- `create_tenant()` - Add new tenant
- `list_tenants()` - Fetch all tenants

### JWT Token Structure

**Access Token (15 min expiry):**
```json
{
  "sub": "user_id",
  "tenant_id": "tenant_id",
  "role": "patient",
  "email": "user@example.com",
  "iat": 1699000000,
  "exp": 1699000900,
  "jti": "unique_token_id"
}
```

**Refresh Token (7 days expiry):**
```json
{
  "sub": "user_id",
  "tenant_id": "tenant_id",
  "type": "refresh",
  "iat": 1699000000,
  "exp": 1699604800,
  "jti": "unique_token_id"
}
```

### Password Requirements

- Minimum 8 characters
- Hashed using bcrypt (12 rounds)
- No plaintext storage

### Session Management

- Sessions tracked in `sessions` table
- `refresh_token_jti` and `access_token_jti` stored
- Logout revokes all sessions by setting `revoked_at`
- IP address and user agent logged for audit

## Environment Variables

| Variable | Description | Default | Required |
|----------|-------------|---------|----------|
| `SERVICE_NAME` | Service identifier | `auth-service` | No |
| `SERVICE_PORT` | Port to bind | `8001` | No |
| `ENVIRONMENT` | Environment name | `development` | No |
| `DEBUG` | Debug mode | `True` | No |
| `LOG_LEVEL` | Logging level | `INFO` | No |
| `JWT_SECRET_KEY` | Secret for JWT signing | ⚠️ CHANGE ME | **Yes** |
| `JWT_ALGORITHM` | JWT algorithm | `HS256` | No |
| `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` | Access token TTL | `15` | No |
| `JWT_REFRESH_TOKEN_EXPIRE_DAYS` | Refresh token TTL | `7` | No |
| `POSTGRES_HOST` | PostgreSQL host | `postgres` | **Yes** |
| `POSTGRES_PORT` | PostgreSQL port | `5432` | No |
| `POSTGRES_USER` | Database user | `ccip_admin` | **Yes** |
| `POSTGRES_PASSWORD` | Database password | ⚠️ CHANGE ME | **Yes** |
| `POSTGRES_DB` | Database name | `ccip` | **Yes** |
| `REDIS_HOST` | Redis host | `redis` | **Yes** |
| `REDIS_PORT` | Redis port | `6379` | No |
| `REDIS_PASSWORD` | Redis password | (empty) | No |
| `REDIS_DB` | Redis database number | `0` | No |

## Running Locally

### With Docker Compose

```bash
# Start all services
docker compose -f infrastructure/docker/docker-compose.yml up -d postgres redis auth-service

# Run migrations
docker exec ccip-auth alembic upgrade head

# View logs
docker logs -f ccip-auth

# Run tests
docker exec ccip-auth pytest tests/ -v
```

### Standalone (Development)

```bash
cd services/auth

# Install dependencies
pip install -r requirements.txt
pip install ../../shared/

# Set environment variables
export POSTGRES_HOST=localhost
export POSTGRES_DB=ccip
export JWT_SECRET_KEY=$(openssl rand -hex 32)
export SERVICE_PORT=8001

# Run migrations
alembic upgrade head

# Start service
uvicorn app.main:app --host 0.0.0.0 --port 8001 --reload
```

## Testing

### Run Unit Tests
```bash
pytest tests/ -v
```

### Run with Coverage
```bash
pytest tests/ --cov=app --cov-report=html
```

### Test Summary
- **Total Tests:** 13
- **Coverage:** ~80%
- **Test Framework:** pytest with pytest-asyncio

### Test Cases
- User registration (success, duplicate email)
- Login (success, invalid credentials)
- Token refresh (success, invalid token)
- Logout
- Password change (success, wrong current password)
- Admin user list
- Admin user update
- Tenant creation
- Tenant listing

## Integration with Other Services

### API Gateway
- All endpoints routed via `/api/v1/auth/*`
- JWT verification handled by gateway
- User context headers forwarded

### Patient Service
- `user_id` from auth service links to patient profiles
- Patient registration creates user in auth service first

### Organization Service
- Staff members reference `user_id` from auth service
- Hospital admins managed here

### All Services
- Shared JWT secret for token verification
- User context extracted from request headers

## Security Considerations

### Implemented
- ✅ Password hashing with bcrypt
- ✅ JWT-based stateless authentication
- ✅ Role-based access control (RBAC)
- ✅ Session tracking and revocation
- ✅ Correlation IDs for audit trail

### Pending
- ⚠️ Email verification workflow
- ⚠️ Password reset via email
- ⚠️ Account lockout after failed login attempts
- ⚠️ MFA (2FA) implementation
- ⚠️ Rate limiting per user
- ⚠️ IP-based access controls

## Known Limitations

1. **No Email Verification:** Users are not verified by email after registration
2. **No Password Reset:** Password reset via email not implemented
3. **No MFA:** Multi-factor authentication configured but not enforced
4. **No Account Lockout:** No protection against brute-force attacks
5. **Single Tenant Per User:** Users cannot belong to multiple tenants

## Future Enhancements

- [ ] Email verification workflow
- [ ] Password reset via email/SMS
- [ ] Full MFA implementation (TOTP)
- [ ] OAuth2/OIDC integration
- [ ] Social login (Google, Microsoft)
- [ ] Passwordless authentication
- [ ] Account activity logs
- [ ] Advanced RBAC with permissions
- [ ] Multi-tenant user support

## Troubleshooting

### Issue: "Missing authentication headers"
**Cause:** Gateway not forwarding user context headers  
**Fix:** Ensure request has valid `Authorization: Bearer {token}` header

### Issue: "Invalid or expired token"
**Cause:** JWT expired or secret key mismatch  
**Fix:** Use `/auth/refresh` endpoint or login again

### Issue: "Duplicate email"
**Cause:** Email already registered in tenant  
**Fix:** Use unique email or login with existing account

### Issue: Database connection failed
**Cause:** PostgreSQL not running or wrong credentials  
**Fix:** Check `POSTGRES_*` environment variables and database status

---

**Service Version:** 0.1.0  
**Last Updated:** 2026-11-01  
**Maintainer:** CCIP Development Team
