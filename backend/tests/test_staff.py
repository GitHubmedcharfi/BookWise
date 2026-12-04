"""Tests for the staff module (FR-STF-01, FR-STF-02, FR-SVC-05, BR-003, BR-011).

Covers all 20 scenarios in the task spec against PostgreSQL via conftest.py.
"""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models import (
    Booking,
    BookingStatus,
    Business,
    BusinessMember,
    BusinessStatus,
    MemberRole,
    MemberStatus,
    Service,
    ServiceStatus,
    StaffProfile,
    StaffService,
    StaffStatus,
    UserStatus,
)

# ---------------------------------------------------------------------------
# Local helpers
# ---------------------------------------------------------------------------


def _auth_headers(token_data: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": f"Bearer {token_data['access_token']}"}


def _create_user_with_token(
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
    email: str,
    *,
    display_name: str = "Test User",
    status: str = UserStatus.ACTIVE.value,
    is_platform_admin: bool = False,
) -> tuple[Any, dict[str, str]]:
    user = make_user(
        email=email,
        display_name=display_name,
        status=status,
        is_platform_admin=is_platform_admin,
    )
    if status != UserStatus.ACTIVE.value:
        return user, {}
    token = login(email)
    return user, _auth_headers(token)


def _create_business(
    client: TestClient,
    headers: dict[str, str],
    name: str = "Salon One",
) -> str:
    resp = client.post(
        "/api/v1/businesses",
        json={"name": name, "timezone": "Africa/Tunis"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _create_service(
    db: Session,
    business_id: uuid.UUID,
    name: str = "Haircut",
    *,
    status: str = ServiceStatus.ACTIVE.value,
) -> Service:
    service = Service(
        business_id=business_id,
        name=name,
        duration_minutes=30,
        buffer_minutes=0,
        price_amount=Decimal("25.00"),
        currency="TND",
        status=status,
    )
    db.add(service)
    db.commit()
    db.refresh(service)
    return service


# ---------------------------------------------------------------------------
# 1. Owner adds a registered user as staff
# ---------------------------------------------------------------------------


def test_owner_adds_registered_user_as_staff(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _create_user_with_token(
        make_user, login, "owner@example.com", display_name="Owner Name"
    )
    staff_user, _ = _create_user_with_token(
        make_user, login, "Barber@Example.com", display_name="Ali Barber"
    )
    biz_id = _create_business(client, owner_headers)

    resp = client.post(
        f"/api/v1/businesses/{biz_id}/staff",
        json={"email": "BARBER@example.com"},
        headers=owner_headers,
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["email"] == "barber@example.com"
    assert data["user_id"] == str(staff_user.id)
    assert data["business_id"] == biz_id
    assert data["display_name"] == "Ali Barber"
    assert data["role"] == MemberRole.STAFF.value
    assert data["status"] == StaffStatus.ACTIVE.value
    assert data["service_ids"] == []

    profile = db.get(StaffProfile, uuid.UUID(data["id"]))
    assert profile is not None
    assert profile.status == StaffStatus.ACTIVE.value

    membership = (
        db.query(BusinessMember)
        .filter_by(business_id=uuid.UUID(biz_id), user_id=staff_user.id)
        .one()
    )
    assert membership.role == MemberRole.STAFF.value
    assert membership.status == MemberStatus.ACTIVE.value


# ---------------------------------------------------------------------------
# 2. Add with service_ids (success + atomic rollback on invalid service_id)
# ---------------------------------------------------------------------------


def test_add_staff_with_service_ids_and_atomic_failure(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _create_user_with_token(make_user, login, "owner@example.com")
    staff_user, _ = _create_user_with_token(make_user, login, "staff@example.com")
    other_user, _ = _create_user_with_token(make_user, login, "other@example.com")
    biz_id = _create_business(client, owner_headers)

    svc1 = _create_service(db, uuid.UUID(biz_id), "Cut")
    svc2 = _create_service(db, uuid.UUID(biz_id), "Beard")
    bad_svc_id = uuid.uuid4()

    # Invalid service_id fails the whole transaction; nothing is persisted
    fail_resp = client.post(
        f"/api/v1/businesses/{biz_id}/staff",
        json={
            "email": "staff@example.com",
            "display_name": "Custom Name",
            "service_ids": [str(svc1.id), str(bad_svc_id)],
        },
        headers=owner_headers,
    )
    assert fail_resp.status_code == 422, fail_resp.text
    assert fail_resp.json()["error"]["code"] == "SERVICE_NOT_IN_BUSINESS"

    assert (
        db.query(StaffProfile)
        .filter_by(business_id=uuid.UUID(biz_id), user_id=staff_user.id)
        .count()
        == 0
    )
    assert (
        db.query(BusinessMember)
        .filter_by(business_id=uuid.UUID(biz_id), user_id=staff_user.id)
        .count()
        == 0
    )
    assert db.query(StaffService).count() == 0

    # Valid service_ids succeed together
    ok_resp = client.post(
        f"/api/v1/businesses/{biz_id}/staff",
        json={
            "email": "other@example.com",
            "display_name": "Pro Stylist",
            "service_ids": [str(svc2.id), str(svc1.id), str(svc2.id)],
        },
        headers=owner_headers,
    )
    assert ok_resp.status_code == 201, ok_resp.text
    data = ok_resp.json()
    assert data["display_name"] == "Pro Stylist"
    assert set(data["service_ids"]) == {str(svc1.id), str(svc2.id)}
    assert len(data["service_ids"]) == 2
    assert db.query(StaffService).filter_by(staff_id=uuid.UUID(data["id"])).count() == 2
    assert other_user.id == uuid.UUID(data["user_id"])


# ---------------------------------------------------------------------------
# 3. Unknown email -> 404 USER_NOT_FOUND; disabled user -> 422 USER_DISABLED
# ---------------------------------------------------------------------------


def test_add_staff_unknown_or_disabled_user(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _create_user_with_token(make_user, login, "owner@example.com")
    _create_user_with_token(
        make_user,
        login,
        "disabled@example.com",
        status=UserStatus.DISABLED.value,
    )
    biz_id = _create_business(client, owner_headers)

    not_found = client.post(
        f"/api/v1/businesses/{biz_id}/staff",
        json={"email": "nobody@example.com"},
        headers=owner_headers,
    )
    assert not_found.status_code == 404, not_found.text
    assert not_found.json()["error"]["code"] == "USER_NOT_FOUND"

    disabled = client.post(
        f"/api/v1/businesses/{biz_id}/staff",
        json={"email": "disabled@example.com"},
        headers=owner_headers,
    )
    assert disabled.status_code == 422, disabled.text
    assert disabled.json()["error"]["code"] == "USER_DISABLED"


# ---------------------------------------------------------------------------
# 4. Adding the same active staff member twice -> 409 STAFF_ALREADY_EXISTS
# ---------------------------------------------------------------------------


def test_add_active_staff_twice_returns_409(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _create_user_with_token(make_user, login, "owner@example.com")
    _create_user_with_token(make_user, login, "staff@example.com")
    biz_id = _create_business(client, owner_headers)

    first = client.post(
        f"/api/v1/businesses/{biz_id}/staff",
        json={"email": "staff@example.com"},
        headers=owner_headers,
    )
    assert first.status_code == 201

    second = client.post(
        f"/api/v1/businesses/{biz_id}/staff",
        json={"email": "staff@example.com"},
        headers=owner_headers,
    )
    assert second.status_code == 409, second.text
    assert second.json()["error"]["code"] == "STAFF_ALREADY_EXISTS"


# ---------------------------------------------------------------------------
# 5. Owner adds themselves as staff
# ---------------------------------------------------------------------------


def test_owner_adds_self_as_staff(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    owner, owner_headers = _create_user_with_token(
        make_user, login, "owner@example.com", display_name="Owner Stylist"
    )
    biz_id = _create_business(client, owner_headers)

    resp = client.post(
        f"/api/v1/businesses/{biz_id}/staff",
        json={"email": "owner@example.com"},
        headers=owner_headers,
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["role"] == MemberRole.OWNER.value
    assert data["user_id"] == str(owner.id)

    memberships = (
        db.query(BusinessMember).filter_by(business_id=uuid.UUID(biz_id), user_id=owner.id).all()
    )
    assert len(memberships) == 1
    assert memberships[0].role == MemberRole.OWNER.value
    assert memberships[0].status == MemberStatus.ACTIVE.value


# ---------------------------------------------------------------------------
# 6. Re-adding a deactivated staff member reactivates the same profile
# ---------------------------------------------------------------------------


def test_readd_deactivated_staff_reactivates_profile(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _create_user_with_token(make_user, login, "owner@example.com")
    staff_user, _ = _create_user_with_token(make_user, login, "staff@example.com")
    biz_id = _create_business(client, owner_headers)

    created = client.post(
        f"/api/v1/businesses/{biz_id}/staff",
        json={"email": "staff@example.com", "display_name": "Old Name"},
        headers=owner_headers,
    ).json()
    staff_id = created["id"]

    deact = client.patch(
        f"/api/v1/staff/{staff_id}",
        json={"status": "INACTIVE"},
        headers=owner_headers,
    )
    assert deact.status_code == 200
    assert deact.json()["status"] == "INACTIVE"

    readd = client.post(
        f"/api/v1/businesses/{biz_id}/staff",
        json={"email": "staff@example.com", "display_name": "Reactivated Name"},
        headers=owner_headers,
    )
    assert readd.status_code == 200, readd.text
    data = readd.json()
    assert data["id"] == staff_id
    assert data["status"] == "ACTIVE"
    assert data["display_name"] == "Reactivated Name"

    assert (
        db.query(StaffProfile)
        .filter_by(business_id=uuid.UUID(biz_id), user_id=staff_user.id)
        .count()
        == 1
    )
    membership = (
        db.query(BusinessMember)
        .filter_by(business_id=uuid.UUID(biz_id), user_id=staff_user.id)
        .one()
    )
    assert membership.status == MemberStatus.ACTIVE.value


# ---------------------------------------------------------------------------
# 7. Auth & authorization checks on POST /businesses/{business_id}/staff
# ---------------------------------------------------------------------------


def test_add_staff_authorization(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_a_headers = _create_user_with_token(make_user, login, "ownera@example.com")
    _, owner_b_headers = _create_user_with_token(make_user, login, "ownerb@example.com")
    _, staff_headers = _create_user_with_token(make_user, login, "staffb@example.com")
    candidate, _ = _create_user_with_token(make_user, login, "candidate@example.com")

    biz_a = _create_business(client, owner_a_headers, "Business A")
    biz_b = _create_business(client, owner_b_headers, "Business B")

    # Add staffb to biz_b
    add_staffb = client.post(
        f"/api/v1/businesses/{biz_b}/staff",
        json={"email": "staffb@example.com"},
        headers=owner_b_headers,
    )
    assert add_staffb.status_code == 201

    # Unauthenticated -> 401
    unauth = client.post(
        f"/api/v1/businesses/{biz_b}/staff",
        json={"email": "candidate@example.com"},
    )
    assert unauth.status_code == 401

    # STAFF member tries to add staff -> 403 INSUFFICIENT_BUSINESS_ROLE
    as_staff = client.post(
        f"/api/v1/businesses/{biz_b}/staff",
        json={"email": "candidate@example.com"},
        headers=staff_headers,
    )
    assert as_staff.status_code == 403, as_staff.text
    assert as_staff.json()["error"]["code"] == "INSUFFICIENT_BUSINESS_ROLE"

    # Owner A tries to add staff to Business B -> 403 NOT_A_BUSINESS_MEMBER
    cross_tenant = client.post(
        f"/api/v1/businesses/{biz_b}/staff",
        json={"email": "candidate@example.com"},
        headers=owner_a_headers,
    )
    assert cross_tenant.status_code == 403, cross_tenant.text
    assert cross_tenant.json()["error"]["code"] == "NOT_A_BUSINESS_MEMBER"

    assert biz_a != biz_b
    assert (
        db.query(StaffProfile).filter_by(business_id=uuid.UUID(biz_b), user_id=candidate.id).count()
        == 0
    )


# ---------------------------------------------------------------------------
# 8. Suspended business rejects add / patch / assign -> 403 BUSINESS_SUSPENDED
# ---------------------------------------------------------------------------


def test_suspended_business_rejects_staff_writes(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _create_user_with_token(make_user, login, "owner@example.com")
    _create_user_with_token(make_user, login, "staff@example.com")
    _create_user_with_token(make_user, login, "other@example.com")
    biz_id = _create_business(client, owner_headers)
    svc = _create_service(db, uuid.UUID(biz_id))

    staff_id = client.post(
        f"/api/v1/businesses/{biz_id}/staff",
        json={"email": "staff@example.com"},
        headers=owner_headers,
    ).json()["id"]

    biz = db.get(Business, uuid.UUID(biz_id))
    assert biz is not None
    biz.status = BusinessStatus.SUSPENDED.value
    db.commit()

    add_resp = client.post(
        f"/api/v1/businesses/{biz_id}/staff",
        json={"email": "other@example.com"},
        headers=owner_headers,
    )
    assert add_resp.status_code == 403
    assert add_resp.json()["error"]["code"] == "BUSINESS_SUSPENDED"

    patch_resp = client.patch(
        f"/api/v1/staff/{staff_id}",
        json={"display_name": "New Name"},
        headers=owner_headers,
    )
    assert patch_resp.status_code == 403
    assert patch_resp.json()["error"]["code"] == "BUSINESS_SUSPENDED"

    put_resp = client.put(
        f"/api/v1/staff/{staff_id}/services",
        json={"service_ids": [str(svc.id)]},
        headers=owner_headers,
    )
    assert put_resp.status_code == 403
    assert put_resp.json()["error"]["code"] == "BUSINESS_SUSPENDED"


# ---------------------------------------------------------------------------
# 9. PATCH: display_name, deactivate/reactivate, empty body -> 422
# ---------------------------------------------------------------------------


def test_patch_staff_profile(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    owner, owner_headers = _create_user_with_token(make_user, login, "owner@example.com")
    staff_user, _ = _create_user_with_token(make_user, login, "staff@example.com")
    biz_id = _create_business(client, owner_headers)

    staff_id = client.post(
        f"/api/v1/businesses/{biz_id}/staff",
        json={"email": "staff@example.com"},
        headers=owner_headers,
    ).json()["id"]

    # Empty body -> 422
    empty_resp = client.patch(f"/api/v1/staff/{staff_id}", json={}, headers=owner_headers)
    assert empty_resp.status_code == 422

    # Update display_name
    rename_resp = client.patch(
        f"/api/v1/staff/{staff_id}",
        json={"display_name": "  Renamed Barber  "},
        headers=owner_headers,
    )
    assert rename_resp.status_code == 200, rename_resp.text
    assert rename_resp.json()["display_name"] == "Renamed Barber"

    # Deactivate -> both profile and STAFF membership become INACTIVE
    deact_resp = client.patch(
        f"/api/v1/staff/{staff_id}",
        json={"status": "INACTIVE"},
        headers=owner_headers,
    )
    assert deact_resp.status_code == 200
    assert deact_resp.json()["status"] == "INACTIVE"
    membership = (
        db.query(BusinessMember)
        .filter_by(business_id=uuid.UUID(biz_id), user_id=staff_user.id)
        .one()
    )
    assert membership.status == MemberStatus.INACTIVE.value

    # Reactivate -> both profile and STAFF membership become ACTIVE
    react_resp = client.patch(
        f"/api/v1/staff/{staff_id}",
        json={"status": "ACTIVE"},
        headers=owner_headers,
    )
    assert react_resp.status_code == 200
    assert react_resp.json()["status"] == "ACTIVE"
    db.refresh(membership)
    assert membership.status == MemberStatus.ACTIVE.value

    # Deactivating an owner's staff profile never touches their OWNER membership
    owner_staff_id = client.post(
        f"/api/v1/businesses/{biz_id}/staff",
        json={"email": "owner@example.com"},
        headers=owner_headers,
    ).json()["id"]
    deact_owner_staff = client.patch(
        f"/api/v1/staff/{owner_staff_id}",
        json={"status": "INACTIVE"},
        headers=owner_headers,
    )
    assert deact_owner_staff.status_code == 200
    owner_membership = (
        db.query(BusinessMember).filter_by(business_id=uuid.UUID(biz_id), user_id=owner.id).one()
    )
    assert owner_membership.role == MemberRole.OWNER.value
    assert owner_membership.status == MemberStatus.ACTIVE.value


# ---------------------------------------------------------------------------
# 10. Deactivation blocked by future CONFIRMED booking, allowed for past/cancelled
# ---------------------------------------------------------------------------


def test_deactivate_staff_checks_upcoming_confirmed_bookings(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _create_user_with_token(make_user, login, "owner@example.com")
    _create_user_with_token(make_user, login, "staff@example.com")
    customer, _ = _create_user_with_token(make_user, login, "customer@example.com")
    biz_id = _create_business(client, owner_headers)
    svc = _create_service(db, uuid.UUID(biz_id))

    staff_id = client.post(
        f"/api/v1/businesses/{biz_id}/staff",
        json={"email": "staff@example.com"},
        headers=owner_headers,
    ).json()["id"]

    now = datetime.now(UTC)

    # Past CONFIRMED + future CANCELLED bookings should NOT block deactivation
    db.add_all(
        [
            Booking(
                business_id=uuid.UUID(biz_id),
                customer_id=customer.id,
                staff_id=uuid.UUID(staff_id),
                service_id=svc.id,
                starts_at=now - timedelta(days=2),
                ends_at=now - timedelta(days=2) + timedelta(minutes=30),
                status=BookingStatus.CONFIRMED.value,
            ),
            Booking(
                business_id=uuid.UUID(biz_id),
                customer_id=customer.id,
                staff_id=uuid.UUID(staff_id),
                service_id=svc.id,
                starts_at=now + timedelta(days=3),
                ends_at=now + timedelta(days=3, minutes=30),
                status=BookingStatus.CANCELLED.value,
            ),
        ]
    )
    db.commit()

    allowed = client.patch(
        f"/api/v1/staff/{staff_id}",
        json={"status": "INACTIVE"},
        headers=owner_headers,
    )
    assert allowed.status_code == 200, allowed.text

    # Reactivate, then insert a future CONFIRMED booking -> 409
    client.patch(
        f"/api/v1/staff/{staff_id}",
        json={"status": "ACTIVE"},
        headers=owner_headers,
    )
    db.add(
        Booking(
            business_id=uuid.UUID(biz_id),
            customer_id=customer.id,
            staff_id=uuid.UUID(staff_id),
            service_id=svc.id,
            starts_at=now + timedelta(days=1),
            ends_at=now + timedelta(days=1, minutes=30),
            status=BookingStatus.CONFIRMED.value,
        )
    )
    db.commit()

    blocked = client.patch(
        f"/api/v1/staff/{staff_id}",
        json={"status": "INACTIVE"},
        headers=owner_headers,
    )
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["error"]["code"] == "STAFF_HAS_UPCOMING_BOOKINGS"


# ---------------------------------------------------------------------------
# 11. TENANT ISOLATION on PATCH /staff/{id} and PUT /staff/{id}/services -> 404
# ---------------------------------------------------------------------------


def test_cross_tenant_staff_patch_and_services_return_404(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_a_headers = _create_user_with_token(make_user, login, "ownera@example.com")
    _, owner_b_headers = _create_user_with_token(make_user, login, "ownerb@example.com")
    _create_user_with_token(make_user, login, "staffb@example.com")

    _create_business(client, owner_a_headers, "Business A")
    biz_b = _create_business(client, owner_b_headers, "Business B")
    svc_b = _create_service(db, uuid.UUID(biz_b), "Service B")

    staff_b = client.post(
        f"/api/v1/businesses/{biz_b}/staff",
        json={"email": "staffb@example.com", "display_name": "Original B"},
        headers=owner_b_headers,
    ).json()
    staff_b_id = staff_b["id"]

    # Owner A tries to PATCH B's staff -> 404 STAFF_NOT_FOUND
    patch_cross = client.patch(
        f"/api/v1/staff/{staff_b_id}",
        json={"display_name": "Hacked"},
        headers=owner_a_headers,
    )
    assert patch_cross.status_code == 404, patch_cross.text
    assert patch_cross.json()["error"]["code"] == "STAFF_NOT_FOUND"

    # Owner A tries to PUT services on B's staff -> 404 STAFF_NOT_FOUND
    put_cross = client.put(
        f"/api/v1/staff/{staff_b_id}/services",
        json={"service_ids": [str(svc_b.id)]},
        headers=owner_a_headers,
    )
    assert put_cross.status_code == 404, put_cross.text
    assert put_cross.json()["error"]["code"] == "STAFF_NOT_FOUND"

    # Verify B's staff unchanged
    profile = db.get(StaffProfile, uuid.UUID(staff_b_id))
    assert profile is not None
    assert profile.display_name == "Original B"
    assert db.query(StaffService).filter_by(staff_id=uuid.UUID(staff_b_id)).count() == 0

    # Unknown staff_id -> 404 STAFF_NOT_FOUND
    unknown = client.patch(
        f"/api/v1/staff/{uuid.uuid4()}",
        json={"display_name": "Ghost"},
        headers=owner_a_headers,
    )
    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "STAFF_NOT_FOUND"


# ---------------------------------------------------------------------------
# 12. PUT /staff/{id}/services replaces set, dedupes, atomic on failure
# ---------------------------------------------------------------------------


def test_put_staff_services_replaces_and_is_atomic(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _create_user_with_token(make_user, login, "owner@example.com")
    _create_user_with_token(make_user, login, "staff@example.com")
    biz_id = _create_business(client, owner_headers)
    svc1 = _create_service(db, uuid.UUID(biz_id), "Cut")
    svc2 = _create_service(db, uuid.UUID(biz_id), "Shave")
    svc3 = _create_service(db, uuid.UUID(biz_id), "Color")

    staff_id = client.post(
        f"/api/v1/businesses/{biz_id}/staff",
        json={"email": "staff@example.com", "service_ids": [str(svc1.id)]},
        headers=owner_headers,
    ).json()["id"]

    # Replace {svc1} with {svc2, svc3} (with duplicates ignored)
    replace_resp = client.put(
        f"/api/v1/staff/{staff_id}/services",
        json={"service_ids": [str(svc2.id), str(svc3.id), str(svc2.id)]},
        headers=owner_headers,
    )
    assert replace_resp.status_code == 200, replace_resp.text
    assert replace_resp.json()["staff_id"] == staff_id
    assert replace_resp.json()["service_ids"] == [str(svc2.id), str(svc3.id)]

    # Atomic failure leaves {svc2, svc3} intact
    bad_resp = client.put(
        f"/api/v1/staff/{staff_id}/services",
        json={"service_ids": [str(svc1.id), str(uuid.uuid4())]},
        headers=owner_headers,
    )
    assert bad_resp.status_code == 422
    assert bad_resp.json()["error"]["code"] == "SERVICE_NOT_IN_BUSINESS"

    current_ids = {
        row.service_id
        for row in db.query(StaffService).filter_by(staff_id=uuid.UUID(staff_id)).all()
    }
    assert current_ids == {svc2.id, svc3.id}

    # Empty list clears all assignments
    clear_resp = client.put(
        f"/api/v1/staff/{staff_id}/services",
        json={"service_ids": []},
        headers=owner_headers,
    )
    assert clear_resp.status_code == 200
    assert clear_resp.json()["service_ids"] == []
    assert db.query(StaffService).filter_by(staff_id=uuid.UUID(staff_id)).count() == 0


# ---------------------------------------------------------------------------
# 13. Assignment rules: other business, inactive service, inactive staff, keep old inactive
# ---------------------------------------------------------------------------


def test_service_assignment_rules(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_a_headers = _create_user_with_token(make_user, login, "ownera@example.com")
    _, owner_b_headers = _create_user_with_token(make_user, login, "ownerb@example.com")
    _create_user_with_token(make_user, login, "staff@example.com")

    biz_a = _create_business(client, owner_a_headers, "Biz A")
    biz_b = _create_business(client, owner_b_headers, "Biz B")

    svc_a_active = _create_service(db, uuid.UUID(biz_a), "Active A")
    svc_a_inactive = _create_service(
        db, uuid.UUID(biz_a), "Inactive A", status=ServiceStatus.INACTIVE.value
    )
    svc_b = _create_service(db, uuid.UUID(biz_b), "Service B")

    staff_id = client.post(
        f"/api/v1/businesses/{biz_a}/staff",
        json={"email": "staff@example.com", "service_ids": [str(svc_a_active.id)]},
        headers=owner_a_headers,
    ).json()["id"]

    # Service from another business -> 422 SERVICE_NOT_IN_BUSINESS
    other_biz_resp = client.put(
        f"/api/v1/staff/{staff_id}/services",
        json={"service_ids": [str(svc_b.id)]},
        headers=owner_a_headers,
    )
    assert other_biz_resp.status_code == 422
    assert other_biz_resp.json()["error"]["code"] == "SERVICE_NOT_IN_BUSINESS"

    # Newly assigning INACTIVE service -> 422 SERVICE_INACTIVE
    inactive_svc_resp = client.put(
        f"/api/v1/staff/{staff_id}/services",
        json={"service_ids": [str(svc_a_inactive.id)]},
        headers=owner_a_headers,
    )
    assert inactive_svc_resp.status_code == 422
    assert inactive_svc_resp.json()["error"]["code"] == "SERVICE_INACTIVE"

    # A previously assigned service that became INACTIVE is rejected on PUT
    svc_a_active_obj = db.get(Service, svc_a_active.id)
    assert svc_a_active_obj is not None
    svc_a_active_obj.status = ServiceStatus.INACTIVE.value
    db.commit()

    svc_a_new = _create_service(db, uuid.UUID(biz_a), "New Active A")
    keep_old_resp = client.put(
        f"/api/v1/staff/{staff_id}/services",
        json={"service_ids": [str(svc_a_active.id), str(svc_a_new.id)]},
        headers=owner_a_headers,
    )
    assert keep_old_resp.status_code == 422
    assert keep_old_resp.json()["error"]["code"] == "SERVICE_INACTIVE"
    assigned_ids = {
        row.service_id
        for row in db.query(StaffService).filter_by(staff_id=uuid.UUID(staff_id)).all()
    }
    assert assigned_ids == {svc_a_active.id}

    # Deactivated staff -> 422 STAFF_INACTIVE
    client.patch(
        f"/api/v1/staff/{staff_id}",
        json={"status": "INACTIVE"},
        headers=owner_a_headers,
    )
    inactive_staff_resp = client.put(
        f"/api/v1/staff/{staff_id}/services",
        json={"service_ids": [str(svc_a_new.id)]},
        headers=owner_a_headers,
    )
    assert inactive_staff_resp.status_code == 422
    assert inactive_staff_resp.json()["error"]["code"] == "STAFF_INACTIVE"


# ---------------------------------------------------------------------------
# 14. Public list (no token): ACTIVE only, no PII, ACTIVE services only
# ---------------------------------------------------------------------------


def test_public_list_hides_pii_and_inactive_records(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _create_user_with_token(make_user, login, "owner@example.com")
    _create_user_with_token(make_user, login, "active_staff@example.com")
    _create_user_with_token(make_user, login, "inactive_staff@example.com")
    biz_id = _create_business(client, owner_headers)

    svc_active = _create_service(db, uuid.UUID(biz_id), "Active Cut")
    svc_will_deactivate = _create_service(db, uuid.UUID(biz_id), "Soon Inactive")

    active_staff_resp = client.post(
        f"/api/v1/businesses/{biz_id}/staff",
        json={
            "email": "active_staff@example.com",
            "display_name": "Alice",
            "service_ids": [str(svc_active.id), str(svc_will_deactivate.id)],
        },
        headers=owner_headers,
    )
    assert active_staff_resp.status_code == 201

    inactive_staff_id = client.post(
        f"/api/v1/businesses/{biz_id}/staff",
        json={"email": "inactive_staff@example.com", "display_name": "Bob"},
        headers=owner_headers,
    ).json()["id"]
    client.patch(
        f"/api/v1/staff/{inactive_staff_id}",
        json={"status": "INACTIVE"},
        headers=owner_headers,
    )

    svc_obj = db.get(Service, svc_will_deactivate.id)
    assert svc_obj is not None
    svc_obj.status = ServiceStatus.INACTIVE.value
    db.commit()

    resp = client.get(f"/api/v1/businesses/{biz_id}/staff")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 1
    assert len(body["items"]) == 1

    item = body["items"][0]
    assert set(item) == {"id", "display_name"}
    assert item["display_name"] == "Alice"
    assert "service_ids" not in item
    assert "email" not in item
    assert "user_id" not in item
    assert "status" not in item
    assert "role" not in item
    assert "active_staff@example.com" not in resp.text


# ---------------------------------------------------------------------------
# 15. Filter service_id + pagination + limit > 100 -> 422
# ---------------------------------------------------------------------------


def test_list_staff_filter_and_pagination(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _create_user_with_token(make_user, login, "owner@example.com")
    _create_user_with_token(make_user, login, "s1@example.com")
    _create_user_with_token(make_user, login, "s2@example.com")
    _create_user_with_token(make_user, login, "s3@example.com")
    biz_id = _create_business(client, owner_headers)

    svc1 = _create_service(db, uuid.UUID(biz_id), "Service 1")
    svc2 = _create_service(db, uuid.UUID(biz_id), "Service 2")

    client.post(
        f"/api/v1/businesses/{biz_id}/staff",
        json={"email": "s1@example.com", "display_name": "Charlie", "service_ids": [str(svc1.id)]},
        headers=owner_headers,
    )
    client.post(
        f"/api/v1/businesses/{biz_id}/staff",
        json={"email": "s2@example.com", "display_name": "Alice", "service_ids": [str(svc1.id)]},
        headers=owner_headers,
    )
    client.post(
        f"/api/v1/businesses/{biz_id}/staff",
        json={"email": "s3@example.com", "display_name": "Bob", "service_ids": [str(svc2.id)]},
        headers=owner_headers,
    )

    # Filter by service_id=svc1 (ordered by display_name: Alice, Charlie)
    filtered = client.get(
        f"/api/v1/businesses/{biz_id}/staff",
        params={"service_id": str(svc1.id)},
    )
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 2
    assert [i["display_name"] for i in filtered.json()["items"]] == ["Alice", "Charlie"]

    # Pagination: limit=2, offset=1 -> [Bob, Charlie] out of 3
    page = client.get(
        f"/api/v1/businesses/{biz_id}/staff",
        params={"limit": 2, "offset": 1},
    )
    assert page.status_code == 200
    assert page.json()["total"] == 3
    assert page.json()["limit"] == 2
    assert page.json()["offset"] == 1
    assert [i["display_name"] for i in page.json()["items"]] == ["Bob", "Charlie"]

    # limit > 100 -> 422
    too_big = client.get(
        f"/api/v1/businesses/{biz_id}/staff",
        params={"limit": 101},
    )
    assert too_big.status_code == 422


# ---------------------------------------------------------------------------
# 16. include_inactive: honoured for members, ignored for anonymous/outsiders
# ---------------------------------------------------------------------------


def test_list_staff_include_inactive_visibility(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _create_user_with_token(make_user, login, "owner@example.com")
    _, staff_headers = _create_user_with_token(make_user, login, "active@example.com")
    _, outsider_headers = _create_user_with_token(make_user, login, "outsider@example.com")
    _create_user_with_token(make_user, login, "inactive@example.com")

    biz_id = _create_business(client, owner_headers)
    _create_business(client, outsider_headers, "Outsider Business")

    client.post(
        f"/api/v1/businesses/{biz_id}/staff",
        json={"email": "active@example.com", "display_name": "Active Staff"},
        headers=owner_headers,
    )
    inact_id = client.post(
        f"/api/v1/businesses/{biz_id}/staff",
        json={"email": "inactive@example.com", "display_name": "Inactive Staff"},
        headers=owner_headers,
    ).json()["id"]
    client.patch(
        f"/api/v1/staff/{inact_id}",
        json={"status": "INACTIVE"},
        headers=owner_headers,
    )

    # Owner sees both when include_inactive=true
    owner_resp = client.get(
        f"/api/v1/businesses/{biz_id}/staff",
        params={"include_inactive": True},
        headers=owner_headers,
    )
    assert owner_resp.status_code == 200
    assert owner_resp.json()["total"] == 2

    # Active STAFF member of this business also sees both when include_inactive=true
    staff_resp = client.get(
        f"/api/v1/businesses/{biz_id}/staff",
        params={"include_inactive": True},
        headers=staff_headers,
    )
    assert staff_resp.status_code == 200
    assert staff_resp.json()["total"] == 2

    # Anonymous caller -> include_inactive ignored (only 1 active)
    anon_resp = client.get(
        f"/api/v1/businesses/{biz_id}/staff",
        params={"include_inactive": True},
    )
    assert anon_resp.status_code == 200
    assert anon_resp.json()["total"] == 1

    # Member of another business -> include_inactive ignored (only 1 active)
    outsider_resp = client.get(
        f"/api/v1/businesses/{biz_id}/staff",
        params={"include_inactive": True},
        headers=outsider_headers,
    )
    assert outsider_resp.status_code == 200
    assert outsider_resp.json()["total"] == 1


# ---------------------------------------------------------------------------
# 17. Owner sees email/user_id/role; staff member and outsider do not
# ---------------------------------------------------------------------------


def test_list_staff_field_visibility_by_role(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _create_user_with_token(make_user, login, "owner@example.com")
    staff_user, staff_headers = _create_user_with_token(make_user, login, "staff@example.com")
    _, outsider_headers = _create_user_with_token(make_user, login, "outsider@example.com")
    biz_id = _create_business(client, owner_headers)

    client.post(
        f"/api/v1/businesses/{biz_id}/staff",
        json={"email": "staff@example.com"},
        headers=owner_headers,
    )

    owner_item = client.get(f"/api/v1/businesses/{biz_id}/staff", headers=owner_headers).json()[
        "items"
    ][0]
    assert owner_item["email"] == "staff@example.com"
    assert owner_item["user_id"] == str(staff_user.id)
    assert owner_item["role"] == "STAFF"
    assert owner_item["status"] == "ACTIVE"

    staff_item = client.get(f"/api/v1/businesses/{biz_id}/staff", headers=staff_headers).json()[
        "items"
    ][0]
    assert staff_item["status"] == "ACTIVE"
    assert "email" not in staff_item
    assert "user_id" not in staff_item
    assert "role" not in staff_item

    outsider_item = client.get(
        f"/api/v1/businesses/{biz_id}/staff", headers=outsider_headers
    ).json()["items"][0]
    assert "email" not in outsider_item
    assert "user_id" not in outsider_item
    assert "role" not in outsider_item
    assert "status" not in outsider_item


# ---------------------------------------------------------------------------
# 18. PAUSED/SUSPENDED -> 404 anonymous/non-members; members retain access
# ---------------------------------------------------------------------------


def test_list_staff_business_status_visibility(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _create_user_with_token(make_user, login, "owner@example.com")
    _, staff_headers = _create_user_with_token(make_user, login, "staff@example.com")
    _, outsider_headers = _create_user_with_token(make_user, login, "outsider@example.com")
    biz_id = _create_business(client, owner_headers)

    client.post(
        f"/api/v1/businesses/{biz_id}/staff",
        json={"email": "staff@example.com"},
        headers=owner_headers,
    )

    # PAUSED business is hidden from public/non-members; members retain access.
    pause_resp = client.patch(
        f"/api/v1/businesses/{biz_id}",
        json={"status": "PAUSED"},
        headers=owner_headers,
    )
    assert pause_resp.status_code == 200

    paused_anon = client.get(f"/api/v1/businesses/{biz_id}/staff")
    assert paused_anon.status_code == 404
    assert paused_anon.json()["error"]["code"] == "BUSINESS_NOT_FOUND"

    paused_outsider = client.get(
        f"/api/v1/businesses/{biz_id}/staff",
        headers=outsider_headers,
    )
    assert paused_outsider.status_code == 404
    assert paused_outsider.json()["error"]["code"] == "BUSINESS_NOT_FOUND"

    assert (
        client.get(f"/api/v1/businesses/{biz_id}/staff", headers=owner_headers).status_code == 200
    )
    assert (
        client.get(f"/api/v1/businesses/{biz_id}/staff", headers=staff_headers).status_code == 200
    )

    # SUSPENDED business: 404 for anonymous and non-members, 200 for its members
    biz = db.get(Business, uuid.UUID(biz_id))
    assert biz is not None
    biz.status = BusinessStatus.SUSPENDED.value
    db.commit()

    anon = client.get(f"/api/v1/businesses/{biz_id}/staff")
    assert anon.status_code == 404
    assert anon.json()["error"]["code"] == "BUSINESS_NOT_FOUND"

    outsider = client.get(f"/api/v1/businesses/{biz_id}/staff", headers=outsider_headers)
    assert outsider.status_code == 404
    assert outsider.json()["error"]["code"] == "BUSINESS_NOT_FOUND"

    assert (
        client.get(f"/api/v1/businesses/{biz_id}/staff", headers=owner_headers).status_code == 200
    )
    assert (
        client.get(f"/api/v1/businesses/{biz_id}/staff", headers=staff_headers).status_code == 200
    )

    # Unknown business -> 404
    assert client.get(f"/api/v1/businesses/{uuid.uuid4()}/staff").status_code == 404


# ---------------------------------------------------------------------------
# 19. One user can be staff in two businesses with independent profiles
# ---------------------------------------------------------------------------


def test_user_can_be_staff_in_two_businesses(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_a_headers = _create_user_with_token(make_user, login, "ownera@example.com")
    _, owner_b_headers = _create_user_with_token(make_user, login, "ownerb@example.com")
    _create_user_with_token(make_user, login, "shared@example.com")

    biz_a = _create_business(client, owner_a_headers, "Biz A")
    biz_b = _create_business(client, owner_b_headers, "Biz B")

    p_a = client.post(
        f"/api/v1/businesses/{biz_a}/staff",
        json={"email": "shared@example.com", "display_name": "Name in A"},
        headers=owner_a_headers,
    )
    p_b = client.post(
        f"/api/v1/businesses/{biz_b}/staff",
        json={"email": "shared@example.com", "display_name": "Name in B"},
        headers=owner_b_headers,
    )
    assert p_a.status_code == 201
    assert p_b.status_code == 201
    assert p_a.json()["id"] != p_b.json()["id"]

    # Deactivating in A leaves B active
    client.patch(
        f"/api/v1/staff/{p_a.json()['id']}",
        json={"status": "INACTIVE"},
        headers=owner_a_headers,
    )
    list_b = client.get(f"/api/v1/businesses/{biz_b}/staff").json()
    assert list_b["total"] == 1
    assert list_b["items"][0]["display_name"] == "Name in B"


# ---------------------------------------------------------------------------
# 20. STAFF member in business A cannot manage staff in business A
# ---------------------------------------------------------------------------


def test_staff_cannot_manage_staff_in_own_business(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _create_user_with_token(make_user, login, "owner@example.com")
    _, staff_headers = _create_user_with_token(make_user, login, "staff@example.com")
    _create_user_with_token(make_user, login, "peer@example.com")
    biz_id = _create_business(client, owner_headers)
    svc = _create_service(db, uuid.UUID(biz_id))

    staff_id = client.post(
        f"/api/v1/businesses/{biz_id}/staff",
        json={"email": "staff@example.com"},
        headers=owner_headers,
    ).json()["id"]

    patch_resp = client.patch(
        f"/api/v1/staff/{staff_id}",
        json={"display_name": "Self Promote"},
        headers=staff_headers,
    )
    assert patch_resp.status_code == 403
    assert patch_resp.json()["error"]["code"] == "INSUFFICIENT_BUSINESS_ROLE"

    put_resp = client.put(
        f"/api/v1/staff/{staff_id}/services",
        json={"service_ids": [str(svc.id)]},
        headers=staff_headers,
    )
    assert put_resp.status_code == 403
    assert put_resp.json()["error"]["code"] == "INSUFFICIENT_BUSINESS_ROLE"
