"""Tests for the businesses module (FR-BIZ-01..05, FR-AUTH-05/06).

Covers all 18 scenarios in the task spec.  Uses a real PostgreSQL database
via the shared fixtures in conftest.py.
"""

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models.business import (
    Business,
    BusinessMember,
    BusinessStatus,
    MemberRole,
    MemberStatus,
)

# ---------------------------------------------------------------------------
# Helpers / shared fixtures
# ---------------------------------------------------------------------------


def _register_and_login(
    client: TestClient,
    email: str,
    password: str = "Password123",
    display_name: str = "Test User",
) -> dict[str, Any]:
    """Register a new user and return the token payload."""
    client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "display_name": display_name},
    )
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _auth_headers(token_data: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": f"Bearer {token_data['access_token']}"}


@pytest.fixture()
def user_a(client: TestClient) -> dict[str, Any]:
    return _register_and_login(client, "owner_a@example.com")


@pytest.fixture()
def user_b(client: TestClient) -> dict[str, Any]:
    return _register_and_login(client, "owner_b@example.com")


@pytest.fixture()
def admin_user(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., Any],
) -> dict[str, Any]:
    """An authenticated platform administrator."""
    make_user(email="admin@example.com", is_platform_admin=True)
    return login("admin@example.com")


def _create_business(
    client: TestClient,
    headers: dict[str, str],
    name: str = "My Salon",
    timezone: str = "Africa/Tunis",
    **kwargs: Any,
) -> Any:
    payload = {"name": name, "timezone": timezone, **kwargs}
    return client.post("/api/v1/businesses", json=payload, headers=headers)


# ---------------------------------------------------------------------------
# 1. Authenticated user creates a business
# ---------------------------------------------------------------------------


def test_create_business_success(client: TestClient, db: Session, user_a: dict[str, Any]) -> None:
    headers = _auth_headers(user_a)
    resp = _create_business(client, headers, name="Salon Alpha", timezone="Africa/Tunis")

    assert resp.status_code == 201, resp.text
    data = resp.json()

    assert data["name"] == "Salon Alpha"
    assert data["timezone"] == "Africa/Tunis"
    assert data["currency"] == "TND"          # default currency
    assert data["status"] == "ACTIVE"
    assert data["my_role"] == "OWNER"
    assert "password_hash" not in str(data)

    # Verify membership in DB
    biz_id = uuid.UUID(data["id"])
    biz = db.get(Business, biz_id)
    assert biz is not None
    assert biz.status == BusinessStatus.ACTIVE.value

    member = db.query(BusinessMember).filter_by(business_id=biz_id).first()
    assert member is not None
    assert member.role == MemberRole.OWNER.value
    assert member.status == MemberStatus.ACTIVE.value


# ---------------------------------------------------------------------------
# 2. Create without authentication → 401
# ---------------------------------------------------------------------------


def test_create_business_unauthenticated(client: TestClient) -> None:
    resp = _create_business(client, {}, name="No Auth")
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# 3. Validation failures → 422 VALIDATION_ERROR
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "", "timezone": "Africa/Tunis"},                     # empty name
        {"name": "   ", "timezone": "Africa/Tunis"},                  # blank name
        {"name": "X" * 161, "timezone": "Africa/Tunis"},             # name too long
        {"name": "Good Name", "timezone": "Not/A/Timezone"},          # invalid TZ
        {"name": "Good Name", "timezone": "Africa/Tunis", "currency": "US"},   # 2-letter currency
        {"name": "Good Name", "timezone": "Africa/Tunis", "currency": "1234"}, # 4-letter currency
        {"name": "Good Name", "timezone": "Africa/Tunis", "currency": "12$"},  # non-alpha
    ],
)
def test_create_business_validation_failures(
    client: TestClient,
    user_a: dict[str, Any],
    payload: dict[str, Any],
) -> None:
    resp = client.post("/api/v1/businesses", json=payload, headers=_auth_headers(user_a))
    assert resp.status_code == 422, resp.text
    body = resp.json()
    assert body["error"]["code"] == "validation_error"


# ---------------------------------------------------------------------------
# 4. Business creation is atomic
# ---------------------------------------------------------------------------


def test_create_business_atomic(
    client: TestClient,
    db: Session,
    user_a: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If creating the membership fails, no business row must remain."""
    from sqlalchemy.exc import OperationalError

    from app.modules.businesses import service as biz_service

    def _bomb_create(
        self: biz_service.BusinessService,
        payload: Any,
        owner: Any,
    ) -> Any:
        # Insert the business and flush so it gets an id …
        biz = Business(
            name=payload.name,
            description=payload.description,
            address=payload.address,
            phone=payload.phone,
            timezone=payload.timezone,
            currency=(payload.currency or "TND").upper(),
            status=BusinessStatus.ACTIVE.value,
        )
        self.db.add(biz)
        self.db.flush()
        # … then simulate a failure before the membership is added.
        raise OperationalError("simulated membership failure", {}, Exception())

    monkeypatch.setattr(biz_service.BusinessService, "create", _bomb_create)

    resp = _create_business(client, _auth_headers(user_a), name="Atomic Fail")
    # Service raises; the transaction must have been rolled back.
    assert resp.status_code == 500

    # Verify no business row survived.
    db.rollback()
    count = db.query(Business).filter_by(name="Atomic Fail").count()
    assert count == 0


# ---------------------------------------------------------------------------
# 5. Owner updates name/description/address/phone/timezone
# ---------------------------------------------------------------------------


def test_owner_updates_fields(client: TestClient, user_a: dict[str, Any]) -> None:
    headers = _auth_headers(user_a)
    create_resp = _create_business(client, headers, name="Update Me")
    biz_id = create_resp.json()["id"]

    resp = client.patch(
        f"/api/v1/businesses/{biz_id}",
        json={
            "name": "Updated Name",
            "description": "Great salon",
            "address": "123 Main St",
            "phone": "+216 71 000 000",
            "timezone": "Europe/Paris",
        },
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["name"] == "Updated Name"
    assert data["description"] == "Great salon"
    assert data["address"] == "123 Main St"
    assert data["phone"] == "+216 71 000 000"
    assert data["timezone"] == "Europe/Paris"
    assert data["my_role"] == "OWNER"


# ---------------------------------------------------------------------------
# 6. Partial update: only given fields change; empty body → 422; null name → 422
# ---------------------------------------------------------------------------


def test_partial_update_only_changes_given_fields(
    client: TestClient,
    user_a: dict[str, Any],
) -> None:
    headers = _auth_headers(user_a)
    create_resp = _create_business(
        client, headers, name="Partial", description="Old desc", timezone="Africa/Tunis"
    )
    biz_id = create_resp.json()["id"]

    resp = client.patch(
        f"/api/v1/businesses/{biz_id}",
        json={"description": "New desc"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["name"] == "Partial"       # unchanged
    assert data["description"] == "New desc"


def test_empty_body_returns_422(client: TestClient, user_a: dict[str, Any]) -> None:
    headers = _auth_headers(user_a)
    create_resp = _create_business(client, headers, name="EmptyTest")
    biz_id = create_resp.json()["id"]

    resp = client.patch(f"/api/v1/businesses/{biz_id}", json={}, headers=headers)
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "validation_error"


def test_null_name_returns_422(client: TestClient, user_a: dict[str, Any]) -> None:
    headers = _auth_headers(user_a)
    create_resp = _create_business(client, headers, name="NullTest")
    biz_id = create_resp.json()["id"]

    resp = client.patch(
        f"/api/v1/businesses/{biz_id}", json={"name": None}, headers=headers
    )
    assert resp.status_code == 422, resp.text


# ---------------------------------------------------------------------------
# 7. Owner pauses then resumes the business
# ---------------------------------------------------------------------------


def test_pause_and_resume_business(client: TestClient, user_a: dict[str, Any]) -> None:
    headers = _auth_headers(user_a)
    create_resp = _create_business(client, headers, name="Pausable")
    biz_id = create_resp.json()["id"]

    pause_resp = client.patch(
        f"/api/v1/businesses/{biz_id}", json={"status": "PAUSED"}, headers=headers
    )
    assert pause_resp.status_code == 200
    assert pause_resp.json()["status"] == "PAUSED"

    resume_resp = client.patch(
        f"/api/v1/businesses/{biz_id}", json={"status": "ACTIVE"}, headers=headers
    )
    assert resume_resp.status_code == 200
    assert resume_resp.json()["status"] == "ACTIVE"


# ---------------------------------------------------------------------------
# 8. Setting status SUSPENDED → 422 INVALID_STATUS_TRANSITION
# ---------------------------------------------------------------------------


def test_set_status_suspended_returns_422(client: TestClient, user_a: dict[str, Any]) -> None:
    headers = _auth_headers(user_a)
    create_resp = _create_business(client, headers, name="Suspend Attempt")
    biz_id = create_resp.json()["id"]

    resp = client.patch(
        f"/api/v1/businesses/{biz_id}", json={"status": "SUSPENDED"}, headers=headers
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "INVALID_STATUS_TRANSITION"


# ---------------------------------------------------------------------------
# 9. Changing currency → 422 FIELD_IMMUTABLE
# ---------------------------------------------------------------------------


def test_change_currency_returns_422(client: TestClient, user_a: dict[str, Any]) -> None:
    headers = _auth_headers(user_a)
    create_resp = _create_business(client, headers, name="Currency Test")
    biz_id = create_resp.json()["id"]

    resp = client.patch(
        f"/api/v1/businesses/{biz_id}", json={"currency": "EUR"}, headers=headers
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "FIELD_IMMUTABLE"


# ---------------------------------------------------------------------------
# 10. TENANT ISOLATION: owner A cannot touch owner B's business
# ---------------------------------------------------------------------------


def test_tenant_isolation(
    client: TestClient,
    user_a: dict[str, Any],
    user_b: dict[str, Any],
    db: Session,
) -> None:
    headers_a = _auth_headers(user_a)
    headers_b = _auth_headers(user_b)

    biz_a = _create_business(client, headers_a, name="A's Business").json()["id"]
    biz_b = _create_business(client, headers_b, name="B's Business").json()["id"]

    # A tries to patch B's business
    resp = client.patch(
        f"/api/v1/businesses/{biz_b}", json={"name": "Hacked"}, headers=headers_a
    )
    assert resp.status_code == 403, resp.text
    assert resp.json()["error"]["code"] == "NOT_A_BUSINESS_MEMBER"

    # Verify B's data unchanged
    biz = db.get(Business, uuid.UUID(biz_b))
    assert biz is not None
    assert biz.name == "B's Business"

    # Reverse: B tries to patch A's business
    resp2 = client.patch(
        f"/api/v1/businesses/{biz_a}", json={"name": "Also Hacked"}, headers=headers_b
    )
    assert resp2.status_code == 403
    assert resp2.json()["error"]["code"] == "NOT_A_BUSINESS_MEMBER"

    biz_a_obj = db.get(Business, uuid.UUID(biz_a))
    assert biz_a_obj is not None
    assert biz_a_obj.name == "A's Business"


# ---------------------------------------------------------------------------
# 11. STAFF member cannot PATCH the business
# ---------------------------------------------------------------------------


def test_staff_cannot_patch(
    client: TestClient,
    db: Session,
    user_a: dict[str, Any],
    user_b: dict[str, Any],
) -> None:
    headers_a = _auth_headers(user_a)
    biz_id_str = _create_business(client, headers_a, name="Staff Test").json()["id"]
    biz_id = uuid.UUID(biz_id_str)

    # Directly insert a STAFF membership for user_b (simulates staff invitation accepted)
    # We need user_b's DB id; register them first (already done via fixture).
    from app.db.models import User as UserModel

    user_b_obj = db.query(UserModel).filter_by(email="owner_b@example.com").first()
    assert user_b_obj is not None

    staff_member = BusinessMember(
        business_id=biz_id,
        user_id=user_b_obj.id,
        role=MemberRole.STAFF.value,
        status=MemberStatus.ACTIVE.value,
    )
    db.add(staff_member)
    db.commit()

    headers_b = _auth_headers(user_b)
    resp = client.patch(
        f"/api/v1/businesses/{biz_id_str}", json={"name": "Staff Attempt"}, headers=headers_b
    )
    assert resp.status_code == 403, resp.text
    assert resp.json()["error"]["code"] == "INSUFFICIENT_BUSINESS_ROLE"


# ---------------------------------------------------------------------------
# 12. INACTIVE membership → 403 NOT_A_BUSINESS_MEMBER
# ---------------------------------------------------------------------------


def test_inactive_membership_rejected(
    client: TestClient,
    db: Session,
    user_a: dict[str, Any],
    user_b: dict[str, Any],
) -> None:
    headers_a = _auth_headers(user_a)
    biz_id_str = _create_business(client, headers_a, name="Inactive Test").json()["id"]
    biz_id = uuid.UUID(biz_id_str)

    from app.db.models import User as UserModel

    user_b_obj = db.query(UserModel).filter_by(email="owner_b@example.com").first()
    assert user_b_obj is not None

    # Give user_b an INACTIVE owner membership
    inactive_member = BusinessMember(
        business_id=biz_id,
        user_id=user_b_obj.id,
        role=MemberRole.OWNER.value,
        status=MemberStatus.INACTIVE.value,
    )
    db.add(inactive_member)
    db.commit()

    headers_b = _auth_headers(user_b)
    resp = client.patch(
        f"/api/v1/businesses/{biz_id_str}", json={"name": "Inactive Attempt"}, headers=headers_b
    )
    assert resp.status_code == 403, resp.text
    assert resp.json()["error"]["code"] == "NOT_A_BUSINESS_MEMBER"


# ---------------------------------------------------------------------------
# 13. Platform administrator cannot PATCH a business
# ---------------------------------------------------------------------------


def test_platform_admin_cannot_patch(
    client: TestClient,
    admin_user: dict[str, Any],
    user_a: dict[str, Any],
) -> None:
    headers_a = _auth_headers(user_a)
    biz_id = _create_business(client, headers_a, name="Admin Test").json()["id"]

    admin_headers = _auth_headers(admin_user)
    resp = client.patch(
        f"/api/v1/businesses/{biz_id}", json={"name": "Admin Hack"}, headers=admin_headers
    )
    assert resp.status_code == 403, resp.text
    # Admin has no membership → NOT_A_BUSINESS_MEMBER
    assert resp.json()["error"]["code"] == "NOT_A_BUSINESS_MEMBER"


# ---------------------------------------------------------------------------
# 14. PATCH nonexistent business → 404 BUSINESS_NOT_FOUND
# ---------------------------------------------------------------------------


def test_patch_nonexistent_business(client: TestClient, user_a: dict[str, Any]) -> None:
    fake_id = uuid.uuid4()
    resp = client.patch(
        f"/api/v1/businesses/{fake_id}",
        json={"name": "Ghost"},
        headers=_auth_headers(user_a),
    )
    assert resp.status_code == 404, resp.text
    assert resp.json()["error"]["code"] == "BUSINESS_NOT_FOUND"


# ---------------------------------------------------------------------------
# 15. SUSPENDED business rejects writes → 403 BUSINESS_SUSPENDED
# ---------------------------------------------------------------------------


def test_suspended_business_rejects_writes(
    client: TestClient,
    db: Session,
    user_a: dict[str, Any],
) -> None:
    headers = _auth_headers(user_a)
    biz_id_str = _create_business(client, headers, name="Suspend Me").json()["id"]
    biz_id = uuid.UUID(biz_id_str)

    # Directly set status to SUSPENDED (platform admin action, done in DB)
    biz = db.get(Business, biz_id)
    assert biz is not None
    biz.status = BusinessStatus.SUSPENDED.value
    db.commit()

    resp = client.patch(
        f"/api/v1/businesses/{biz_id_str}", json={"name": "Still trying"}, headers=headers
    )
    assert resp.status_code == 403, resp.text
    assert resp.json()["error"]["code"] == "BUSINESS_SUSPENDED"


# ---------------------------------------------------------------------------
# 16. GET /me/businesses returns only the caller's active memberships
# ---------------------------------------------------------------------------


def test_list_my_businesses(
    client: TestClient,
    db: Session,
    user_a: dict[str, Any],
    user_b: dict[str, Any],
) -> None:
    headers_a = _auth_headers(user_a)
    headers_b = _auth_headers(user_b)

    # user_a creates one business (becomes OWNER)
    biz_a_id = _create_business(client, headers_a, name="A Business").json()["id"]

    # Give user_a a STAFF membership in a business created by user_b
    biz_b_id = _create_business(client, headers_b, name="B Business").json()["id"]

    from app.db.models import User as UserModel

    user_a_obj = db.query(UserModel).filter_by(email="owner_a@example.com").first()
    assert user_a_obj is not None
    db.add(
        BusinessMember(
            business_id=uuid.UUID(biz_b_id),
            user_id=user_a_obj.id,
            role=MemberRole.STAFF.value,
            status=MemberStatus.ACTIVE.value,
        )
    )
    db.commit()

    resp = client.get("/api/v1/me/businesses", headers=headers_a)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    ids_to_role = {item["id"]: item["my_role"] for item in data["items"]}

    assert biz_a_id in ids_to_role
    assert ids_to_role[biz_a_id] == "OWNER"
    assert biz_b_id in ids_to_role
    assert ids_to_role[biz_b_id] == "STAFF"

    # user_b's list should NOT contain user_a's businesses
    resp_b = client.get("/api/v1/me/businesses", headers=headers_b)
    b_ids = {item["id"] for item in resp_b.json()["items"]}
    assert biz_a_id not in b_ids
    assert biz_b_id in b_ids


# ---------------------------------------------------------------------------
# 17. Same user can be OWNER in one business and STAFF in another
# ---------------------------------------------------------------------------


def test_user_can_have_different_roles(
    client: TestClient,
    db: Session,
    user_a: dict[str, Any],
    user_b: dict[str, Any],
) -> None:
    headers_a = _auth_headers(user_a)
    headers_b = _auth_headers(user_b)

    biz_a_id = _create_business(client, headers_a, name="Role Test Owner").json()["id"]
    biz_b_id = _create_business(client, headers_b, name="Role Test Staff").json()["id"]

    from app.db.models import User as UserModel

    user_a_obj = db.query(UserModel).filter_by(email="owner_a@example.com").first()
    assert user_a_obj is not None
    db.add(
        BusinessMember(
            business_id=uuid.UUID(biz_b_id),
            user_id=user_a_obj.id,
            role=MemberRole.STAFF.value,
            status=MemberStatus.ACTIVE.value,
        )
    )
    db.commit()

    resp = client.get("/api/v1/me/businesses", headers=headers_a)
    items = resp.json()["items"]
    roles = {item["id"]: item["my_role"] for item in items}

    assert roles.get(biz_a_id) == "OWNER"
    assert roles.get(biz_b_id) == "STAFF"


# ---------------------------------------------------------------------------
# 18. Responses never contain password_hash or other users' emails
# ---------------------------------------------------------------------------


def test_response_does_not_leak_sensitive_data(
    client: TestClient,
    user_a: dict[str, Any],
) -> None:
    headers = _auth_headers(user_a)
    create_resp = _create_business(client, headers, name="Privacy Test")
    assert create_resp.status_code == 201
    raw = create_resp.text

    assert "password_hash" not in raw
    # email of other users should not appear; owner's own email also not in business body
    # (business schema has no email field)
    assert "@" not in raw or "example.com" not in raw

    list_resp = client.get("/api/v1/me/businesses", headers=headers)
    assert list_resp.status_code == 200
    list_raw = list_resp.text
    assert "password_hash" not in list_raw
