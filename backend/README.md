# BookWise Backend

FastAPI + SQLAlchemy 2 + PostgreSQL + Alembic backend for the BookWise
appointment-booking SaaS.

---

## Quick start

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate        # Windows
pip install -e ".[dev]"
cp .env.example .env          # fill in DB credentials
alembic upgrade head
uvicorn app.main:app --reload
```

Swagger UI: http://localhost:8000/docs

---

## Running the tests

```bash
# From backend/
pytest                        # all tests, quiet
pytest tests/test_businesses.py -v    # businesses only
pytest --cov=app --cov-report=term-missing   # with coverage
```

> **Requirement**: `TEST_DATABASE_URL` must point to a real PostgreSQL database.
> See `.env.example`.

---

## Linting

```bash
ruff check .
ruff format --check .
```

---

## API endpoints

All endpoints are under `/api/v1`.  Interactive docs at `/docs`.

### Auth (`/api/v1/auth`)

| Method | Path | Description |
|--------|------|-------------|
| POST | `/auth/register` | Register a new user account |
| POST | `/auth/login` | Log in; returns access + refresh tokens |
| POST | `/auth/refresh` | Exchange a refresh token for a new pair |
| POST | `/auth/logout` | Revoke the supplied refresh token |
| POST | `/auth/forgot-password` | Reset password by display-name verification |

### Users (`/api/v1/users`)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/users/me` | ✅ | Return the authenticated user's profile |

### Businesses (`/api/v1`)  ✨ new in this step

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/businesses` | ✅ | Create a business; caller becomes OWNER |
| PATCH | `/businesses/{business_id}` | ✅ OWNER | Partial update of business profile |
| GET | `/me/businesses` | ✅ | List businesses where caller has an ACTIVE membership |

> **Note – additions to the Phase 1 outline**:
> `POST /businesses` and `GET /me/businesses` are not in the original Phase 1
> API outline.  They are required to satisfy FR-BIZ-01 and to list a user's
> own businesses without a separate admin query.

---

## Error codes

| HTTP | Code | Meaning |
|------|------|---------|
| 401 | `not_authenticated` | No or missing Bearer token |
| 401 | `token_expired` | Access token expired |
| 401 | `invalid_token` | Malformed or revoked access token |
| 401 | `invalid_credentials` | Wrong email/password |
| 401 | `invalid_refresh_token` | Unknown or already-revoked refresh token |
| 401 | `refresh_token_reused` | Token reuse detected (family revoked) |
| 401 | `refresh_token_expired` | Refresh token past its TTL |
| 403 | `account_disabled` | User account is disabled |
| 403 | `forbidden` | Platform admin access required |
| 403 | `NOT_A_BUSINESS_MEMBER` | Caller has no ACTIVE membership in this business |
| 403 | `INSUFFICIENT_BUSINESS_ROLE` | Caller's role does not permit this action |
| 403 | `BUSINESS_SUSPENDED` | Business is suspended; writes are blocked |
| 404 | `not_found` | Generic HTTP 404 |
| 404 | `BUSINESS_NOT_FOUND` | No business with that UUID |
| 409 | `email_already_exists` | Registration email already in use |
| 422 | `validation_error` | Request body/parameter failed validation |
| 422 | `FIELD_IMMUTABLE` | Attempted to change an immutable field (`currency`) |
| 422 | `INVALID_STATUS_TRANSITION` | Status change not permitted (e.g. → SUSPENDED by non-admin) |

---

## Project structure

```
backend/
├── alembic/
│   └── versions/
│       ├── 20261122_0001_create_users.py
│       ├── 20261122_0002_create_refresh_tokens.py
│       └── 20261130_0003_create_businesses.py   ← new
├── app/
│   ├── api/v1/router.py
│   ├── core/
│   │   ├── config.py          ← added DEFAULT_CURRENCY
│   │   ├── deps.py            ← get_current_user (reused, not duplicated)
│   │   ├── error_handlers.py
│   │   ├── errors.py
│   │   └── security.py
│   ├── db/
│   │   ├── base.py
│   │   ├── models/
│   │   │   ├── business.py    ← new: Business, BusinessMember
│   │   │   ├── refresh_token.py
│   │   │   └── user.py
│   │   └── session.py
│   ├── modules/
│   │   ├── businesses/        ← new module
│   │   │   ├── dependencies.py   ← require_business_access()
│   │   │   ├── router.py
│   │   │   ├── schemas.py
│   │   │   └── service.py
│   │   └── users/
│   └── main.py
└── tests/
    ├── conftest.py
    ├── test_auth_*.py
    ├── test_businesses.py     ← new
    └── ...
```

---

## Reusable authorization dependency

```python
from app.modules.businesses.dependencies import require_business_access, BusinessContext
from app.db.models.business import MemberRole

# In any future router (services, staff, schedules, bookings):
@router.get("/businesses/{business_id}/services")
def list_services(
    ctx: Annotated[BusinessContext, Depends(
        require_business_access(roles=(MemberRole.OWNER, MemberRole.STAFF))
    )],
    db: DbSession,
) -> list[ServiceRead]:
    ...
```

Failure modes: `BUSINESS_NOT_FOUND` (404), `NOT_A_BUSINESS_MEMBER` (403),
`INSUFFICIENT_BUSINESS_ROLE` (403), `BUSINESS_SUSPENDED` (403).
