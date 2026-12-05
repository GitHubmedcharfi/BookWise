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

### Businesses (`/api/v1`)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/businesses` | ✅ | Create a business; caller becomes OWNER |
| GET | `/businesses` | Public | Browse ACTIVE businesses (`q`, `limit`, `offset`) |
| GET | `/businesses/{business_id}` | Optional | Public profile; member view for owners/staff |
| PATCH | `/businesses/{business_id}` | ✅ OWNER | Partial update of business profile |
| PATCH | `/businesses/{business_id}/status` | ✅ OWNER | Activate or pause the business |
| GET | `/me/businesses` | ✅ | List associated businesses with role and membership status |

> **Public business notes**
> - Public results expose only `id`, `name`, `description`, `address`, `phone`,
>   `timezone`, and `currency`.
> - Search `q` matches name or address case-insensitively. Results are ordered
>   by name then id.
> - Paused and suspended businesses are hidden from the public list and return
>   the same `404 BUSINESS_NOT_FOUND` as a nonexistent id.
> - Active owners and staff still receive the richer member view, including
>   for paused or suspended businesses.

### Staff (`/api/v1`)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/businesses/{business_id}/staff` | ✅ OWNER | Add registered user as staff (201) or reactivate (200) |
| GET | `/businesses/{business_id}/staff` | Optional | List staff (public ACTIVE-only; members keep richer view) |
| GET | `/businesses/{business_id}/staff/{staff_id}` | ✅ MEMBER | Staff detail (contact fields are owner-only) |
| PATCH | `/businesses/{business_id}/staff/{staff_id}` | ✅ OWNER | Update display name, phone, or status |
| PATCH | `/businesses/{business_id}/staff/{staff_id}/status` | ✅ OWNER | Activate or deactivate the staff profile |

> **Public barber notes**
> - Anonymous callers and non-members see only ACTIVE staff of an ACTIVE
>   business, exposing only `id` and `display_name`.
> - `service_id` filters to active staff assigned to an ACTIVE service of the
>   same business. Inactive or cross-business service ids return an empty list.
> - Active owners and staff retain the richer member view.

### Services (`/api/v1`)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/businesses/{business_id}/services` | ✅ OWNER | Create a service in the catalogue |
| GET | `/businesses/{business_id}/services` | Optional | List services (public ACTIVE-only; `q`, `limit`, `offset`) |
| GET | `/businesses/{business_id}/services/{service_id}` | Optional | Read one service with public/member visibility rules |
| PATCH | `/businesses/{business_id}/services/{service_id}` | ✅ OWNER | Partially update a service or change status |
| GET | `/businesses/{business_id}/staff/{staff_id}/services` | ✅ MEMBER | List assigned services with current status |
| PUT | `/businesses/{business_id}/staff/{staff_id}/services` | ✅ OWNER | Atomically replace assigned services |

> **Public catalogue notes**
> - Public reads expose only ACTIVE services of an ACTIVE business, with
>   `id`, `name`, `description`, `duration_minutes`, `buffer_minutes`,
>   `price_amount`, and `currency`.
> - Owners keep the full service view, including all statuses while the
>   business is paused or suspended.
> - Public lists default to 20 items (max 100) and support case-insensitive
>   `q` search on service names.

> **Service notes**
> - Services are never hard-deleted; deactivate with `status=inactive` to
>   preserve historical bookings and staff assignments.
> - Active service names are unique per business, case-insensitively.
> - `price_amount` is stored as exact `NUMERIC(10,2)` and serialized as a
>   decimal string in JSON.
> - Staff assignment rejects missing, cross-business, and inactive services;
>   failed replacements change nothing.

### Schedules (`/api/v1`)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/businesses/{business_id}/hours` | ✅ MEMBER | Weekly business opening hours |
| PUT | `/businesses/{business_id}/hours` | ✅ OWNER | Replace weekly opening hours |
| GET | `/businesses/{business_id}/schedule-exceptions` | ✅ MEMBER | List business-wide closures |
| POST | `/businesses/{business_id}/schedule-exceptions` | ✅ OWNER | Create a business-wide closure |
| PATCH | `/businesses/{business_id}/schedule-exceptions/{exception_id}` | ✅ OWNER | Update a business-wide closure |
| DELETE | `/businesses/{business_id}/schedule-exceptions/{exception_id}` | ✅ OWNER | Delete a business-wide closure |
| GET | `/businesses/{business_id}/staff/{staff_id}/working-hours` | ✅ MEMBER | Staff weekly working hours |
| PUT | `/businesses/{business_id}/staff/{staff_id}/working-hours` | ✅ OWNER | Replace staff weekly working hours |
| GET | `/businesses/{business_id}/staff/{staff_id}/schedule-exceptions` | ✅ MEMBER | List staff exceptions |
| POST | `/businesses/{business_id}/staff/{staff_id}/schedule-exceptions` | ✅ OWNER | Create a staff exception (BREAK, LEAVE, UNAVAILABLE) |
| PATCH | `/businesses/{business_id}/staff/{staff_id}/schedule-exceptions/{exception_id}` | ✅ OWNER | Update a staff exception |
| DELETE | `/businesses/{business_id}/staff/{staff_id}/schedule-exceptions/{exception_id}` | ✅ OWNER | Delete a staff exception |

> **Notes**
> - Weekdays use ISO numbering (`0` = Monday … `6` = Sunday).
> - Multiple intervals per weekday model split shifts; gaps model breaks.
>   A day without intervals is closed; `is_closed=true` marks it explicitly.
> - Business-wide closures use `type=CLOSURE` and `staff_id=null`. Staff
>   exceptions use `BREAK`, `LEAVE`, or `UNAVAILABLE`; `CLOSURE` is rejected.
> - Date-only values are interpreted at local midnight in the business
>   timezone and stored as UTC instants. Datetimes must include an offset.
> - Staff working hours must fit inside the business opening hours for that
>   weekday; closed days and outside-hours intervals are rejected.
> - Exact duplicate exceptions return `409 SCHEDULE_EXCEPTION_EXISTS`;
>   overlapping non-identical exceptions remain allowed.
> - Business closure reads accept optional inclusive `from`/`to` local dates
>   (max 366 days) plus `limit`/`offset` pagination.
> - Staff invitations are not implemented: staff must already have an account.
> - `PATCH /staff/{staff_id}` and `PUT /staff/{staff_id}/services` remain as
>   hidden legacy aliases and are not part of the documented API.

### Availability (`/api/v1`)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/businesses/{business_id}/availability` | Public | Search advisory slots for a service |

**Query parameters:**
- `service_id` (required): UUID of an ACTIVE service belonging to the business
- `date_from` (required): First local date, `YYYY-MM-DD`
- `date_to` (optional): Last local date, `YYYY-MM-DD` (defaults to `date_from`; max 14-day range)
- `staff_id` (optional): UUID of an ACTIVE, service-qualified staff member

**Example (no auth required):**
```bash
curl "https://api.bookwise.example/api/v1/businesses/6f1c2d3e-4b5a-4c7d-8e9f-0a1b2c3d4e5f/availability?service_id=7c9e6679-7425-40de-944b-e07fc1f90ae7&date_from=2026-12-07&date_to=2026-12-08"
```

**Response (200):**
```json
{
  "timezone": "Africa/Tunis",
  "service": {
    "id": "7c9e6679-7425-40de-944b-e07fc1f90ae7",
    "name": "Signature Haircut",
    "duration_minutes": 30,
    "buffer_minutes": 10
  },
  "slots": [
    {
      "starts_at": "2026-12-07T09:00:00Z",
      "ends_at": "2026-12-07T09:40:00Z",
      "staff_id": "d290f1ee-6c54-4b01-90e6-d701748f0851",
      "staff_display_name": "Ali Barber"
    }
  ],
  "slots_are_advisory": true,
  "notice": "Slots are advisory and are not held or reserved."
}
```

> **Public availability notes**
> - The endpoint is fully public: no authentication required. Invalid or expired
>   Bearer tokens are ignored (treated as anonymous) and do **not** return 401.
> - Only ACTIVE businesses and ACTIVE services are visible; paused/suspended
>   businesses and inactive services return the same `404 BUSINESS_NOT_FOUND` /
>   `SERVICE_NOT_FOUND` as a nonexistent id.
> - Only ACTIVE staff assigned to the service are considered. If `staff_id` is
>   provided but the staff member is not qualified, inactive, or belongs to
>   another business, the response is `404 STAFF_NOT_FOUND`.
> - Occupied length = `duration_minutes + buffer_minutes` (BR-004). Candidate
>   starts are aligned to the clock grid in the business timezone at the
>   configured granularity (default 15 minutes).
> - Slots are clipped to the intersection of business hours and staff working
>   hours, and exclude business-wide closures, staff exceptions (BREAK/LEAVE/
>   UNAVAILABLE), and active bookings (via `BusyIntervalProvider`).
> - Past slots (relative to `now` in UTC) and dates beyond the booking horizon
>   (default 60 days) are excluded. Range over 14 days or past the horizon
>   returns `422 validation_error`.
> - **Slots are advisory and not reserved** (BR-009). The response includes
>   `slots_are_advisory: true` and a human-readable notice. No booking IDs,
>   customer data, or reasons for unavailability are exposed.
> - Responses include `Cache-Control: no-store` to prevent caching of advisory
>   slot data.
> - Timezone handling uses IANA zoneinfo; DST transitions are handled safely
>   (nonexistent local times are skipped).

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
| 404 | `BUSINESS_NOT_FOUND` | No business with that UUID (or suspended for non-members) |
| 404 | `USER_NOT_FOUND` | No registered user with that email |
| 404 | `STAFF_NOT_FOUND` | Staff profile absent or belongs to another business |
| 404 | `SCHEDULE_EXCEPTION_NOT_FOUND` | Exception absent or belongs to another staff profile |
| 404 | `SERVICE_NOT_FOUND` | Service absent, belongs to another business, or is not publicly visible |
| 409 | `email_already_exists` | Registration email already in use |
| 409 | `STAFF_ALREADY_EXISTS` | User is already an ACTIVE staff member of this business |
| 409 | `STAFF_HAS_UPCOMING_BOOKINGS` | Cannot deactivate staff with future CONFIRMED bookings |
| 409 | `SERVICE_NAME_EXISTS` | An ACTIVE service with the same name already exists in this business |
| 409 | `SCHEDULE_EXCEPTION_EXISTS` | An identical schedule exception already exists |
| 409 | `BOOKING_CONFLICTS` | The schedule exception conflicts with existing bookings |
| 422 | `validation_error` | Validation failed (including overlapping/invalid intervals) |
| 422 | `FIELD_IMMUTABLE` | Attempted to change an immutable field (`currency`) |
| 422 | `INVALID_STATUS_TRANSITION` | Status change not permitted (e.g. → SUSPENDED by non-admin) |
| 422 | `INVALID_TIME_RANGE` | Updated schedule exception ends before it starts |
| 422 | `USER_DISABLED` | Target user account is disabled |
| 422 | `SERVICE_NOT_IN_BUSINESS` | One or more services do not exist in this business |
| 422 | `SERVICE_INACTIVE` | One or more services in the assignment body are INACTIVE |
| 422 | `STAFF_INACTIVE` | Cannot assign services/work to an INACTIVE staff profile |

---

## Project structure

```
backend/
├── alembic/
│   └── versions/
│       ├── 20261122_0001_create_users.py
│       ├── 20261122_0002_create_refresh_tokens.py
│       ├── 20261130_0003_create_businesses.py
│       ├── 20261201_0004_create_services_staff_bookings.py
│       ├── 20261203_0005_create_schedules.py
│       ├── 20261203_0006_service_catalogue.py
│       ├── 20261204_0007_schedule_exception_constraints.py
│       └── 20261204_0008_public_business_listing.py
├── app/
│   ├── api/v1/router.py
│   ├── core/
│   │   ├── config.py
│   │   ├── deps.py            ← get_current_user (reused, not duplicated)
│   │   ├── error_handlers.py
│   │   ├── errors.py
│   │   └── security.py
│   ├── db/
│   │   ├── base.py
│   │   ├── models/
│   │   │   ├── booking.py
│   │   │   ├── business.py    ← Business, BusinessMember
│   │   │   ├── refresh_token.py
│   │   │   ├── schedule.py    ← BusinessHours, WorkingHours, ScheduleException
│   │   │   ├── service.py
│   │   │   ├── staff.py       ← StaffProfile, StaffService
│   │   │   └── user.py
│   │   └── session.py
│   ├── modules/
│   │   ├── businesses/
│   │   │   ├── dependencies.py   ← require_business_access()
│   │   │   ├── repository.py
│   │   │   ├── router.py
│   │   │   ├── schemas.py
│   │   │   └── service.py
│   │   ├── services/
│   │   │   ├── repository.py
│   │   │   ├── router.py
│   │   │   ├── schemas.py
│   │   │   └── service.py
│   │   ├── schedules/
│   │   │   ├── conflicts.py       ← booking conflict hook
│   │   │   └── timestamps.py      ← timezone/date parsing
│   │   ├── staff/
│   │   │   ├── repository.py
│   │   │   ├── router.py
│   │   │   ├── schemas.py
│   │   │   └── service.py
│   │   └── users/
│   └── main.py
└── tests/
    ├── conftest.py
    ├── test_auth_*.py
    ├── test_businesses.py
    ├── test_business_staff_management.py
    ├── test_public_businesses.py
    ├── test_public_catalogue.py
    ├── test_schedules.py
    ├── test_services.py
    └── test_staff.py
```

---

## Reusable authorization dependency

```python
from app.modules.businesses.dependencies import require_business_access, BusinessContext
from app.db.models.business import MemberRole


# In any future router (services, staff, schedules, bookings):
@router.get("/businesses/{business_id}/services")
def list_services(
    ctx: Annotated[
        BusinessContext,
        Depends(require_business_access(roles=(MemberRole.OWNER, MemberRole.STAFF))),
    ],
    db: DbSession,
) -> list[ServiceRead]: ...
```

Failure modes: `BUSINESS_NOT_FOUND` (404), `NOT_A_BUSINESS_MEMBER` (403),
`INSUFFICIENT_BUSINESS_ROLE` (403), `BUSINESS_SUSPENDED` (403).
