# API Gateway Service

Centralized API gateway for routing, authentication, rate limiting, and request forwarding to downstream microservices.

## Purpose

The API Gateway serves as the single entry point for all client requests to the Clinical Context Intelligence Platform. It handles:
- **JWT Authentication** - Verify tokens on protected routes
- **Request Routing** - Forward requests to appropriate microservices
- **Rate Limiting** - Protect services from abuse (Redis-backed)
- **CORS Management** - Handle cross-origin requests
- **Request/Response Transformation** - Add correlation IDs, user context headers
- **Service Discovery** - Route mapping to downstream services

## Architecture

### Technology Stack
- **Framework:** FastAPI 0.104+
- **HTTP Client:** httpx (async)
- **Rate Limiting:** Redis with sliding window algorithm
- **Authentication:** JWT verification via ccip_shared
- **Middleware:** CORS, Correlation ID, Rate Limiting

### No Database
The gateway is **stateless** except for:
- **Redis** - Rate limiting counters
- **JWT Secret** - Shared with auth service for token verification

### Request Flow

```
1. Client Request
   ↓
2. CORS Middleware
   ↓
3. Correlation ID Middleware (adds X-Request-ID)
   ↓
4. Rate Limit Middleware (Redis check)
   ↓
5. Route Resolution (match URL to service)
   ↓
6. Auth Middleware (verify JWT if protected route)
   ↓
7. Proxy Request (forward to downstream service)
   ↓
8. Response (forward back to client)
```

## API Endpoints

The gateway **does not have its own endpoints**. It proxies all requests to downstream services.

### Route Mapping

| URL Prefix | Downstream Service | Auth Required |
|------------|-------------------|---------------|
| `/api/v1/auth` | Auth Service (8001) | No |
| `/api/v1/admin` | Auth Service (8001) | Yes |
| `/api/v1/patients` | Patient Service (8002) | Yes |
| `/api/v1/organizations` | Organization Service (8003) | Yes |
| `/api/v1/fhir` | FHIR Service (8004) | Yes |
| `/api/v1/clinical` | Clinical Service (8005) | Yes |
| `/api/v1/graph` | KG Service (8006) | Yes |
| `/api/v1/vector` | Vector Service (8007) | Yes |
| `/api/v1/graphrag` | GraphRAG Service (8008) | Yes |
| `/api/v1/abdm` | ABDM Service (8009) | Yes |
| `/api/v1/notifications` | Notification Service (8010) | Yes |
| `/api/v1/audit` | Audit Service (8011) | Yes |

### Gateway Root Endpoint

#### GET `/`
Gateway health and information.

**Response:**
```json
{
  "service": "CCIP API Gateway",
  "version": "0.1.0",
  "docs": "/docs"
}
```

---

#### GET `/health`
Health check endpoint.

**Response:**
```json
{
  "status": "healthy",
  "service": "gateway",
  "timestamp": "2026-11-01T10:00:00Z"
}
```

---

### Example: Proxied Request

**Client Request:**
```http
GET /api/v1/patients/profile HTTP/1.1
Host: gateway:8000
Authorization: Bearer eyJhbGciOiJIUzI1NiIs...
```

**Gateway Processing:**
1. Extracts JWT from Authorization header
2. Verifies JWT signature and expiration
3. Extracts user context (user_id, tenant_id, role)
4. Adds headers: X-User-Id, X-Tenant-Id, X-User-Role, X-Request-ID
5. Forwards to: `http://patient-service:8002/api/v1/patients/profile`

**Forwarded Request:**
```http
GET /api/v1/patients/profile HTTP/1.1
Host: patient-service:8002
Authorization: Bearer eyJhbGciOiJIUzI1NiIs...
X-User-Id: 550e8400-e29b-41d4-a716-446655440000
X-Tenant-Id: 660e8400-e29b-41d4-a716-446655440000
X-User-Role: patient
X-User-Email: user@example.com
X-Request-ID: req_abc123def456
```

**Service Response → Gateway → Client:**
```json
{
  "success": true,
  "data": {
    "id": "uuid",
    "first_name": "John",
    "last_name": "Doe"
  }
}
```

---

## Internal Architecture

### Directory Structure
```
services/gateway/
├── app/
│   ├── __init__.py
│   ├── config.py          # Environment configuration
│   ├── main.py            # FastAPI application
│   ├── proxy.py           # HTTP proxy logic
│   ├── routes.py          # Route mapping and handler
│   └── middleware/
│       ├── __init__.py
│       ├── auth.py        # JWT verification
│       └── rate_limit.py  # Redis rate limiting
├── Dockerfile
├── requirements.txt
└── README.md
```

### Core Modules

#### `config.py` - Configuration
```python
class GatewaySettings(BaseSettings):
    SERVICE_NAME: str = "gateway"
    SERVICE_PORT: int = 8000
    
    # JWT verification
    JWT_SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    
    # Redis for rate limiting
    REDIS_HOST: str = "redis"
    REDIS_PORT: int = 6379
    
    # Rate limiting
    RATE_LIMIT_PER_MINUTE: int = 60
    RATE_LIMIT_BURST: int = 10
    
    # Downstream service URLs
    AUTH_SERVICE_URL: str = "http://auth-service:8001"
    PATIENT_SERVICE_URL: str = "http://patient-service:8002"
    # ... all other services
```

---

#### `routes.py` - Route Resolution
Defines `ROUTE_MAP` dictionary:
```python
ROUTE_MAP = {
    "/api/v1/auth": ("http://auth-service:8001", False),  # No auth required
    "/api/v1/patients": ("http://patient-service:8002", True),  # Auth required
    # ...
}
```

Main handler:
```python
@router.api_route("/api/v1/{path:path}", methods=["GET", "POST", ...])
async def gateway_proxy(request: Request, path: str) -> Response:
    # 1. Resolve downstream service
    # 2. Verify JWT if auth required
    # 3. Proxy request
    # 4. Return response
```

---

#### `proxy.py` - HTTP Forwarding
```python
async def proxy_request(
    request: Request,
    target_url: str,
    extra_headers: dict[str, str] = {}
) -> Response:
    # Extract method, headers, body
    # Add correlation ID, user context headers
    # Forward to downstream service via httpx
    # Return response preserving status code and headers
```

Features:
- Preserves HTTP method (GET, POST, PUT, DELETE, etc.)
- Forwards query parameters
- Forwards request body
- Forwards most headers (except Host, Connection)
- Adds custom headers (X-Request-ID, X-User-*)
- Preserves response status code
- Forwards response headers
- Handles timeouts (30s default)

---

#### `middleware/auth.py` - JWT Verification

```python
async def get_verified_user_headers(request: Request) -> dict[str, str] | Response:
    # 1. Extract Authorization: Bearer {token}
    # 2. Decode and verify JWT
    # 3. Return user context headers or error response
    
    return {
        "X-User-Id": payload.sub,
        "X-Tenant-Id": payload.tenant_id,
        "X-User-Role": payload.role,
        "X-User-Email": payload.email
    }
```

**Error Responses:**
- `401 Unauthorized` - Missing/invalid token
- `401 Unauthorized` - Expired token
- `401 Unauthorized` - Invalid signature

---

#### `middleware/rate_limit.py` - Rate Limiting

**Algorithm:** Sliding window with Redis

```python
class RateLimitMiddleware:
    def __init__(self, redis_url: str, requests_per_minute: int, burst: int):
        # Redis client for counters
        # Sliding window configuration
    
    async def __call__(self, request: Request, call_next):
        # 1. Extract client IP or user ID
        # 2. Check Redis counter
        # 3. Allow or reject request
        # 4. Return 429 Too Many Requests if exceeded
```

**Default Limits:**
- **60 requests per minute** per IP/user
- **Burst allowance:** 10 extra requests
- **Window:** Sliding 60-second window

**Rate Limit Headers:**
```
X-RateLimit-Limit: 60
X-RateLimit-Remaining: 45
X-RateLimit-Reset: 1699000060
```

---

## Middleware Stack

**Execution Order (outermost to innermost):**

1. **CORS Middleware** (FastAPI built-in)
   - Allows origins: `http://localhost:3000`, `http://localhost:8000`
   - Allows credentials: cookies, auth headers
   - Allows methods: All
   - Allows headers: All

2. **Correlation ID Middleware** (ccip_shared)
   - Adds `X-Request-ID` header if not present
   - Generates UUID for tracing
   - Passed to downstream services

3. **Rate Limit Middleware** (custom)
   - Redis-backed sliding window
   - Per-IP or per-user limits
   - Returns 429 if exceeded

4. **Route Handler** (routes.py)
   - Resolves downstream service
   - Calls auth middleware if protected

5. **Auth Middleware** (middleware/auth.py)
   - Verifies JWT
   - Extracts user context
   - Adds user headers

6. **Proxy** (proxy.py)
   - Forwards request
   - Returns response

---

## Environment Variables

| Variable | Description | Default | Required |
|----------|-------------|---------|----------|
| `SERVICE_NAME` | Service identifier | `gateway` | No |
| `SERVICE_PORT` | Port to bind | `8000` | No |
| `ENVIRONMENT` | Environment | `development` | No |
| `DEBUG` | Debug mode | `True` | No |
| `LOG_LEVEL` | Logging level | `INFO` | No |
| `JWT_SECRET_KEY` | JWT signing secret | ⚠️ CHANGE ME | **Yes** |
| `JWT_ALGORITHM` | JWT algorithm | `HS256` | No |
| `REDIS_HOST` | Redis host | `redis` | **Yes** |
| `REDIS_PORT` | Redis port | `6379` | No |
| `REDIS_PASSWORD` | Redis password | (empty) | No |
| `REDIS_DB` | Redis database | `0` | No |
| `RATE_LIMIT_PER_MINUTE` | Rate limit | `60` | No |
| `RATE_LIMIT_BURST` | Burst allowance | `10` | No |
| `AUTH_SERVICE_URL` | Auth service URL | `http://auth-service:8001` | **Yes** |
| `PATIENT_SERVICE_URL` | Patient service URL | `http://patient-service:8002` | **Yes** |
| `ORG_SERVICE_URL` | Organization service URL | `http://org-service:8003` | **Yes** |
| (Other service URLs...) | | | **Yes** |

---

## Running Locally

### With Docker Compose

```bash
# Start services
docker compose -f infrastructure/docker/docker-compose.yml up -d redis gateway

# View logs
docker logs -f ccip-gateway

# Test health endpoint
curl http://localhost:8000/health
```

### Standalone (Development)

```bash
cd services/gateway

# Install dependencies
pip install -r requirements.txt
pip install ../../shared/

# Set environment variables
export JWT_SECRET_KEY=$(openssl rand -hex 32)
export REDIS_HOST=localhost
export AUTH_SERVICE_URL=http://localhost:8001
export PATIENT_SERVICE_URL=http://localhost:8002
export ORG_SERVICE_URL=http://localhost:8003

# Start gateway
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

---

## Testing

### Manual Testing

#### Test Unauthenticated Endpoint
```bash
# Register a new user (no auth required)
curl -X POST http://localhost:8000/api/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{
    "email": "test@example.com",
    "password": "SecurePass123!",
    "full_name": "Test User",
    "role": "patient"
  }'
```

#### Test Authenticated Endpoint
```bash
# 1. Login to get token
TOKEN=$(curl -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{
    "email": "test@example.com",
    "password": "SecurePass123!"
  }' | jq -r '.data.access_token')

# 2. Use token to access protected endpoint
curl http://localhost:8000/api/v1/patients/profile \
  -H "Authorization: Bearer $TOKEN"
```

#### Test Rate Limiting
```bash
# Send 70 requests in quick succession
for i in {1..70}; do
  curl http://localhost:8000/api/v1/auth/me \
    -H "Authorization: Bearer $TOKEN"
  echo "Request $i"
done

# Should see 429 Too Many Requests after 60 requests
```

---

### Unit Testing (Pending)

**Test Coverage:** 0% ❌

**Tests Needed:**
- Route resolution logic
- JWT verification with valid/invalid tokens
- Rate limiting logic
- Request forwarding
- Header transformation
- Error handling (downstream service unavailable)
- Timeout handling

**Estimated Effort:** 3-4 hours

---

## Integration with Services

### Auth Service
- **Route:** `/api/v1/auth/*`, `/api/v1/admin/*`
- **Auth Required:** No (public registration/login)
- **Role Required:** Admin endpoints require ADMIN role

### Patient Service
- **Route:** `/api/v1/patients/*`
- **Auth Required:** Yes
- **Role Required:** PATIENT (own data), PHYSICIAN (with consent)

### Organization Service
- **Route:** `/api/v1/organizations/*`
- **Auth Required:** Yes
- **Role Required:** HOSPITAL_ADMIN, ADMIN (write), Any (read)

### Future Services
Gateway is pre-configured for 8 additional services:
- FHIR, Clinical, KG, Vector, GraphRAG, ABDM, Notification, Audit

**Adding New Service:**
1. Add URL to `config.py` (e.g., `NEW_SERVICE_URL`)
2. Add route mapping to `routes.py` ROUTE_MAP
3. Restart gateway

---

## Security Considerations

### Implemented ✅
- ✅ JWT verification on protected routes
- ✅ Rate limiting per IP/user
- ✅ CORS configuration
- ✅ Correlation IDs for audit trail
- ✅ User context headers forwarded securely

### Pending ⚠️
- ⚠️ Request/response logging (no audit trail yet)
- ⚠️ Circuit breaker pattern (service failure handling)
- ⚠️ Timeout configuration (hardcoded 30s)
- ⚠️ Retry logic for transient failures
- ⚠️ TLS/HTTPS enforcement
- ⚠️ IP whitelist/blacklist
- ⚠️ DDoS protection
- ⚠️ Request size limits

---

## Performance Considerations

### Current Implementation
- **Async I/O:** All requests handled asynchronously (httpx)
- **No Caching:** Every request forwarded (stateless)
- **Redis Overhead:** Rate limiting adds ~2ms per request

### Potential Optimizations
- [ ] Response caching for read-heavy endpoints
- [ ] Connection pooling to downstream services
- [ ] Request batching for bulk operations
- [ ] Compression (gzip) for large responses
- [ ] Load balancing across service replicas

---

## Error Handling

### Gateway Errors

#### 404 Not Found
**Cause:** Route not mapped in ROUTE_MAP  
**Response:**
```json
{
  "success": false,
  "message": "Route not found"
}
```

---

#### 401 Unauthorized
**Cause:** Missing/invalid/expired JWT  
**Response:**
```json
{
  "success": false,
  "message": "Invalid or expired token",
  "errors": [
    {
      "code": "UNAUTHORIZED",
      "message": "Token verification failed"
    }
  ]
}
```

---

#### 429 Too Many Requests
**Cause:** Rate limit exceeded  
**Response:**
```json
{
  "success": false,
  "message": "Rate limit exceeded",
  "errors": [
    {
      "code": "RATE_LIMIT_EXCEEDED",
      "message": "Too many requests. Try again in 30 seconds."
    }
  ]
}
```

**Headers:**
```
X-RateLimit-Limit: 60
X-RateLimit-Remaining: 0
X-RateLimit-Reset: 1699000090
Retry-After: 30
```

---

#### 502 Bad Gateway
**Cause:** Downstream service unavailable  
**Response:**
```json
{
  "success": false,
  "message": "Service temporarily unavailable"
}
```

---

#### 504 Gateway Timeout
**Cause:** Downstream service timeout (>30s)  
**Response:**
```json
{
  "success": false,
  "message": "Request timeout"
}
```

---

## Monitoring & Observability

### Metrics (Pending)
- Request count per route
- Response time per service
- Error rate per service
- Rate limit hit rate
- Downstream service health

### Logging
- **Structured Logging:** JSON format via structlog
- **Log Level:** Configurable (INFO default)
- **Correlation IDs:** X-Request-ID in all logs

**Current Logging:**
- Request received (path, method)
- JWT verification failures
- Rate limit exceeded events
- Downstream service errors

**Pending:**
- Request/response bodies (optional, for debugging)
- Response time metrics
- User activity logs
- Audit trail integration

---

## Known Limitations

1. **No Circuit Breaker:** Service failures propagate to client
2. **No Retry Logic:** Transient errors not handled
3. **Hardcoded Timeout:** 30s for all requests
4. **No Caching:** All requests forwarded (no cache layer)
5. **No Load Balancing:** Single instance of each service
6. **No Health Checks:** Doesn't verify downstream service health
7. **No Request Aggregation:** Each client request = 1 downstream request

---

## Future Enhancements

- [ ] Circuit breaker pattern (resilience4j-like)
- [ ] Automatic retry with exponential backoff
- [ ] Response caching (Redis)
- [ ] Request/response transformation
- [ ] GraphQL gateway support
- [ ] WebSocket proxying
- [ ] gRPC support
- [ ] Service mesh integration (Istio/Linkerd)
- [ ] API versioning support (v1, v2)
- [ ] Request aggregation (BFF pattern)
- [ ] Distributed tracing (Jaeger integration)

---

## Troubleshooting

### Issue: "Route not found"
**Cause:** URL doesn't match any route in ROUTE_MAP  
**Fix:** Check URL pattern, ensure service is registered

### Issue: "Invalid or expired token"
**Cause:** JWT expired or wrong secret  
**Fix:** Login again or check JWT_SECRET_KEY matches auth service

### Issue: "Rate limit exceeded"
**Cause:** Too many requests from same IP/user  
**Fix:** Wait 60 seconds or increase RATE_LIMIT_PER_MINUTE

### Issue: "Service temporarily unavailable" (502)
**Cause:** Downstream service not running  
**Fix:** Start the downstream service

### Issue: Redis connection failed
**Cause:** Redis not running or wrong host  
**Fix:** Check REDIS_HOST and ensure Redis is running

---

**Service Version:** 0.1.0  
**Last Updated:** 2026-11-01  
**Maintainer:** CCIP Development Team
