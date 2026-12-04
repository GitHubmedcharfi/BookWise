"""Tests for the business & staff management APIs added for the barbershop MVP."""

import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models import (
    BusinessMember,
    BusinessStatus,
    MemberRole,
    MemberStatus,
    Service,
    ServiceStatus,
    StaffProfile,
    StaffStatus,
)


def _auth_headers(token_data: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": f"Bearer {token_data['access_token']}"}


def _make_authed_user(
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
    email: str,
    *,
    display_name: str = "Test User",
) -> tuple[Any, dict[str, str]]:
    user = make_user(email=email, display_name=display_name)
    return user, _auth_headers(login(email))


def _create_business(
    client: TestClient,
    headers: dict[str, str],
    name: str = "Barber Shop",
) -> dict[str, Any]:
    response = client.post(
        "/api/v1/businesses",
        json={"name": name, "timezone": "Africa/Tunis"},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _create_service(
    db: Session,
    business_id: str,
    name: str = "Haircut",
    *,
    status: str = ServiceStatus.ACTIVE.value,
) -> Service:
    service = Service(
        business_id=uuid.UUID(business_id),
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


def _add_staff(
    client: TestClient,
    headers: dict[str, str],
    business_id: str,
    email: str,
    **extra: Any,
) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/businesses/{business_id}/staff",
        json={"email": email, **extra},
        headers=headers,
    )
    assert response.status_code in (200, 201), response.text
    return response.json()


def test_create_business_registers_owner_and_detail_is_readable(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    owner, headers = _make_authed_user(make_user, login, "owner@example.com")
    business = _create_business(client, headers, "Fade Factory")

    assert business["my_role"] == MemberRole.OWNER.value
    assert business["membership_status"] == MemberStatus.ACTIVE.value

    biz_id = uuid.UUID(business["id"])
    member = db.query(BusinessMember).filter_by(business_id=biz_id).one()
    assert member.user_id == owner.id
    assert member.role == MemberRole.OWNER.value
    assert member.status == MemberStatus.ACTIVE.value

    detail = client.get(f"/api/v1/businesses/{biz_id}", headers=headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["name"] == "Fade Factory"
    assert detail.json()["my_role"] == "OWNER"
    assert detail.json()["membership_status"] == "ACTIVE"


def test_list_my_businesses_includes_role_and_status(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, headers = _make_authed_user(make_user, login, "owner@example.com")
    business = _create_business(client, headers)

    response = client.get("/api/v1/me/businesses", headers=headers)
    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    assert item["id"] == business["id"]
    assert item["my_role"] == "OWNER"
    assert item["membership_status"] == "ACTIVE"


def test_list_my_businesses_includes_inactive_membership(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _, staff_headers = _make_authed_user(make_user, login, "staff@example.com")
    business = _create_business(client, owner_headers)
    staff = _add_staff(client, owner_headers, business["id"], "staff@example.com")

    deactivated = client.patch(
        f"/api/v1/businesses/{business['id']}/staff/{staff['id']}/status",
        json={"status": "INACTIVE"},
        headers=owner_headers,
    )
    assert deactivated.status_code == 200, deactivated.text

    response = client.get("/api/v1/me/businesses", headers=staff_headers)
    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    assert item["id"] == business["id"]
    assert item["my_role"] == "STAFF"
    assert item["membership_status"] == "INACTIVE"

    public_detail = client.get(
        f"/api/v1/businesses/{business['id']}",
        headers=staff_headers,
    )
    assert public_detail.status_code == 200, public_detail.text
    assert public_detail.json()["name"] == business["name"]
    assert "status" not in public_detail.json()
    assert "my_role" not in public_detail.json()


def test_unrelated_user_gets_public_business_detail(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "ownera@example.com")
    _, outsider_headers = _make_authed_user(make_user, login, "ownerb@example.com")
    business = _create_business(client, owner_headers)

    response = client.get(
        f"/api/v1/businesses/{business['id']}",
        headers=outsider_headers,
    )
    assert response.status_code == 200, response.text
    assert set(response.json()) == {
        "id",
        "name",
        "description",
        "address",
        "phone",
        "timezone",
        "currency",
    }

    unauthenticated = client.get(f"/api/v1/businesses/{business['id']}")
    assert unauthenticated.status_code == 200, unauthenticated.text
    assert unauthenticated.json() == response.json()


def test_business_status_endpoint_owner_controls_lifecycle(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _, staff_headers = _make_authed_user(make_user, login, "staff@example.com")
    business = _create_business(client, owner_headers)
    _add_staff(client, owner_headers, business["id"], "staff@example.com")

    paused = client.patch(
        f"/api/v1/businesses/{business['id']}/status",
        json={"status": "PAUSED"},
        headers=owner_headers,
    )
    assert paused.status_code == 200, paused.text
    assert paused.json()["status"] == BusinessStatus.PAUSED.value

    resumed = client.patch(
        f"/api/v1/businesses/{business['id']}/status",
        json={"status": "ACTIVE"},
        headers=owner_headers,
    )
    assert resumed.status_code == 200
    assert resumed.json()["status"] == BusinessStatus.ACTIVE.value

    suspended = client.patch(
        f"/api/v1/businesses/{business['id']}/status",
        json={"status": "SUSPENDED"},
        headers=owner_headers,
    )
    assert suspended.status_code == 422
    assert suspended.json()["error"]["code"] == "INVALID_STATUS_TRANSITION"

    staff_attempt = client.patch(
        f"/api/v1/businesses/{business['id']}/status",
        json={"status": "PAUSED"},
        headers=staff_headers,
    )
    assert staff_attempt.status_code == 403
    assert staff_attempt.json()["error"]["code"] == "INSUFFICIENT_BUSINESS_ROLE"


def test_business_hours_replace_validate_and_read(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _, staff_headers = _make_authed_user(make_user, login, "staff@example.com")
    business = _create_business(client, owner_headers)
    _add_staff(client, owner_headers, business["id"], "staff@example.com")

    payload = {
        "hours": [
            {"weekday": 0, "opens_at": "09:00", "closes_at": "12:00"},
            {"weekday": 0, "opens_at": "13:00", "closes_at": "18:00"},
            {"weekday": 5, "opens_at": "10:00", "closes_at": "16:00"},
        ]
    }
    replaced = client.put(
        f"/api/v1/businesses/{business['id']}/hours",
        json=payload,
        headers=owner_headers,
    )
    assert replaced.status_code == 200, replaced.text
    assert len(replaced.json()["hours"]) == 3

    read = client.get(
        f"/api/v1/businesses/{business['id']}/hours",
        headers=staff_headers,
    )
    assert read.status_code == 200, read.text
    monday = [h for h in read.json()["hours"] if h["weekday"] == 0]
    assert len(monday) == 2

    overlap = client.put(
        f"/api/v1/businesses/{business['id']}/hours",
        json={
            "hours": [
                {"weekday": 1, "opens_at": "09:00", "closes_at": "12:00"},
                {"weekday": 1, "opens_at": "11:00", "closes_at": "13:00"},
            ]
        },
        headers=owner_headers,
    )
    assert overlap.status_code == 422
    assert overlap.json()["error"]["code"] == "validation_error"

    invalid_range = client.put(
        f"/api/v1/businesses/{business['id']}/hours",
        json={"hours": [{"weekday": 2, "opens_at": "17:00", "closes_at": "09:00"}]},
        headers=owner_headers,
    )
    assert invalid_range.status_code == 422

    assert client.get(f"/api/v1/businesses/{business['id']}/hours").status_code == 401

    staff_write = client.put(
        f"/api/v1/businesses/{business['id']}/hours",
        json={"hours": []},
        headers=staff_headers,
    )
    assert staff_write.status_code == 403
    assert staff_write.json()["error"]["code"] == "INSUFFICIENT_BUSINESS_ROLE"


def test_owner_adds_staff_and_reads_detail(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    staff_user, _ = _make_authed_user(
        make_user,
        login,
        "barber@example.com",
        display_name="Ali Barber",
    )
    business = _create_business(client, owner_headers)

    created = _add_staff(
        client,
        owner_headers,
        business["id"],
        "barber@example.com",
        phone="+216 55 000 000",
    )
    assert created["user_id"] == str(staff_user.id)
    assert created["role"] == MemberRole.STAFF.value
    assert created["phone"] == "+216 55 000 000"

    detail = client.get(
        f"/api/v1/businesses/{business['id']}/staff/{created['id']}",
        headers=owner_headers,
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["email"] == "barber@example.com"
    assert detail.json()["phone"] == "+216 55 000 000"
    assert detail.json()["status"] == StaffStatus.ACTIVE.value


def test_duplicate_staff_membership_is_rejected(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _make_authed_user(make_user, login, "barber@example.com")
    business = _create_business(client, owner_headers)

    _add_staff(client, owner_headers, business["id"], "barber@example.com")
    duplicate = client.post(
        f"/api/v1/businesses/{business['id']}/staff",
        json={"email": "barber@example.com"},
        headers=owner_headers,
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "STAFF_ALREADY_EXISTS"


def test_cross_business_staff_add_is_rejected(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_a_headers = _make_authed_user(make_user, login, "ownera@example.com")
    _, owner_b_headers = _make_authed_user(make_user, login, "ownerb@example.com")
    candidate, _ = _make_authed_user(make_user, login, "candidate@example.com")
    _create_business(client, owner_a_headers, "Shop A")
    business_b = _create_business(client, owner_b_headers, "Shop B")

    response = client.post(
        f"/api/v1/businesses/{business_b['id']}/staff",
        json={"email": "candidate@example.com"},
        headers=owner_a_headers,
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "NOT_A_BUSINESS_MEMBER"
    assert (
        db.query(StaffProfile)
        .filter_by(business_id=uuid.UUID(business_b["id"]), user_id=candidate.id)
        .count()
        == 0
    )


def test_cross_business_staff_detail_and_services_return_404(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_a_headers = _make_authed_user(make_user, login, "ownera@example.com")
    _, owner_b_headers = _make_authed_user(make_user, login, "ownerb@example.com")
    _make_authed_user(make_user, login, "barber@example.com")
    business_a = _create_business(client, owner_a_headers, "Shop A")
    business_b = _create_business(client, owner_b_headers, "Shop B")
    staff_b = _add_staff(
        client,
        owner_b_headers,
        business_b["id"],
        "barber@example.com",
    )

    detail = client.get(
        f"/api/v1/businesses/{business_a['id']}/staff/{staff_b['id']}",
        headers=owner_a_headers,
    )
    assert detail.status_code == 404
    assert detail.json()["error"]["code"] == "STAFF_NOT_FOUND"

    services = client.get(
        f"/api/v1/businesses/{business_a['id']}/staff/{staff_b['id']}/services",
        headers=owner_a_headers,
    )
    assert services.status_code == 404
    assert services.json()["error"]["code"] == "STAFF_NOT_FOUND"


def test_staff_member_view_hides_contact_pii(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _, staff_headers = _make_authed_user(make_user, login, "staff@example.com")
    _make_authed_user(make_user, login, "peer@example.com")
    business = _create_business(client, owner_headers)
    _add_staff(client, owner_headers, business["id"], "staff@example.com")
    peer = _add_staff(client, owner_headers, business["id"], "peer@example.com")

    detail = client.get(
        f"/api/v1/businesses/{business['id']}/staff/{peer['id']}",
        headers=staff_headers,
    )
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["display_name"] == "Test User"
    assert body["status"] == StaffStatus.ACTIVE.value
    assert "email" not in body
    assert "phone" not in body
    assert "user_id" not in body


def test_staff_services_get_and_replace(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _make_authed_user(make_user, login, "barber@example.com")
    business = _create_business(client, owner_headers)
    svc1 = _create_service(db, business["id"], "Cut")
    svc2 = _create_service(db, business["id"], "Beard")
    staff = _add_staff(client, owner_headers, business["id"], "barber@example.com")

    replaced = client.put(
        f"/api/v1/businesses/{business['id']}/staff/{staff['id']}/services",
        json={"service_ids": [str(svc1.id), str(svc2.id)]},
        headers=owner_headers,
    )
    assert replaced.status_code == 200, replaced.text

    read = client.get(
        f"/api/v1/businesses/{business['id']}/staff/{staff['id']}/services",
        headers=owner_headers,
    )
    assert read.status_code == 200
    assert set(read.json()["service_ids"]) == {str(svc1.id), str(svc2.id)}


def test_staff_cannot_receive_services_from_another_business(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_a_headers = _make_authed_user(make_user, login, "ownera@example.com")
    _, owner_b_headers = _make_authed_user(make_user, login, "ownerb@example.com")
    _make_authed_user(make_user, login, "barber@example.com")
    business_a = _create_business(client, owner_a_headers, "Shop A")
    business_b = _create_business(client, owner_b_headers, "Shop B")
    service_b = _create_service(db, business_b["id"], "Shop B Cut")
    staff = _add_staff(client, owner_a_headers, business_a["id"], "barber@example.com")

    response = client.put(
        f"/api/v1/businesses/{business_a['id']}/staff/{staff['id']}/services",
        json={"service_ids": [str(service_b.id)]},
        headers=owner_a_headers,
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "SERVICE_NOT_IN_BUSINESS"


def test_deactivated_staff_cannot_receive_new_assignments(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _make_authed_user(make_user, login, "barber@example.com")
    business = _create_business(client, owner_headers)
    service = _create_service(db, business["id"])
    staff = _add_staff(client, owner_headers, business["id"], "barber@example.com")

    deactivated = client.patch(
        f"/api/v1/businesses/{business['id']}/staff/{staff['id']}/status",
        json={"status": "INACTIVE"},
        headers=owner_headers,
    )
    assert deactivated.status_code == 200, deactivated.text
    assert deactivated.json()["status"] == StaffStatus.INACTIVE.value

    services = client.put(
        f"/api/v1/businesses/{business['id']}/staff/{staff['id']}/services",
        json={"service_ids": [str(service.id)]},
        headers=owner_headers,
    )
    assert services.status_code == 422
    assert services.json()["error"]["code"] == "STAFF_INACTIVE"

    working_hours = client.put(
        f"/api/v1/businesses/{business['id']}/staff/{staff['id']}/working-hours",
        json={"hours": [{"weekday": 0, "starts_at": "09:00", "ends_at": "17:00"}]},
        headers=owner_headers,
    )
    assert working_hours.status_code == 422
    assert working_hours.json()["error"]["code"] == "STAFF_INACTIVE"

    exception = client.post(
        f"/api/v1/businesses/{business['id']}/staff/{staff['id']}/schedule-exceptions",
        json={
            "starts_at": "2026-12-10T09:00:00Z",
            "ends_at": "2026-12-10T17:00:00Z",
        },
        headers=owner_headers,
    )
    assert exception.status_code == 422
    assert exception.json()["error"]["code"] == "STAFF_INACTIVE"

    reactivated = client.patch(
        f"/api/v1/businesses/{business['id']}/staff/{staff['id']}/status",
        json={"status": "ACTIVE"},
        headers=owner_headers,
    )
    assert reactivated.status_code == 200
    assert reactivated.json()["status"] == StaffStatus.ACTIVE.value


def test_staff_cannot_perform_owner_only_operations(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _, staff_headers = _make_authed_user(make_user, login, "staff@example.com")
    _make_authed_user(make_user, login, "peer@example.com")
    business = _create_business(client, owner_headers)
    service = _create_service(db, business["id"])
    staff = _add_staff(client, owner_headers, business["id"], "staff@example.com")
    peer = _add_staff(client, owner_headers, business["id"], "peer@example.com")

    attempts = [
        client.patch(
            f"/api/v1/businesses/{business['id']}",
            json={"name": "Hacked"},
            headers=staff_headers,
        ),
        client.patch(
            f"/api/v1/businesses/{business['id']}/status",
            json={"status": "PAUSED"},
            headers=staff_headers,
        ),
        client.patch(
            f"/api/v1/businesses/{business['id']}/staff/{peer['id']}",
            json={"display_name": "Hacked"},
            headers=staff_headers,
        ),
        client.patch(
            f"/api/v1/businesses/{business['id']}/staff/{staff['id']}/status",
            json={"status": "INACTIVE"},
            headers=staff_headers,
        ),
        client.put(
            f"/api/v1/businesses/{business['id']}/staff/{staff['id']}/services",
            json={"service_ids": [str(service.id)]},
            headers=staff_headers,
        ),
        client.put(
            f"/api/v1/businesses/{business['id']}/staff/{staff['id']}/working-hours",
            json={"hours": []},
            headers=staff_headers,
        ),
        client.post(
            f"/api/v1/businesses/{business['id']}/staff/{staff['id']}/schedule-exceptions",
            json={
                "starts_at": "2026-12-10T09:00:00Z",
                "ends_at": "2026-12-10T17:00:00Z",
            },
            headers=staff_headers,
        ),
    ]

    for response in attempts:
        assert response.status_code == 403, response.text
        assert response.json()["error"]["code"] == "INSUFFICIENT_BUSINESS_ROLE"


def test_staff_list_status_filter(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _make_authed_user(make_user, login, "active@example.com")
    _make_authed_user(make_user, login, "inactive@example.com")
    business = _create_business(client, owner_headers)
    _add_staff(client, owner_headers, business["id"], "active@example.com")
    inactive = _add_staff(client, owner_headers, business["id"], "inactive@example.com")
    client.patch(
        f"/api/v1/businesses/{business['id']}/staff/{inactive['id']}/status",
        json={"status": "INACTIVE"},
        headers=owner_headers,
    )

    inactive_list = client.get(
        f"/api/v1/businesses/{business['id']}/staff",
        params={"status": "INACTIVE"},
        headers=owner_headers,
    )
    assert inactive_list.status_code == 200, inactive_list.text
    assert inactive_list.json()["total"] == 1
    assert inactive_list.json()["items"][0]["id"] == inactive["id"]


def test_staff_working_hours_validation_and_read(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _, staff_headers = _make_authed_user(make_user, login, "staff@example.com")
    _make_authed_user(make_user, login, "peer@example.com")
    business = _create_business(client, owner_headers)
    _add_staff(client, owner_headers, business["id"], "staff@example.com")
    peer = _add_staff(client, owner_headers, business["id"], "peer@example.com")

    business_hours = client.put(
        f"/api/v1/businesses/{business['id']}/hours",
        json={
            "hours": [
                {"weekday": 0, "opens_at": "09:00", "closes_at": "18:00"},
                {"weekday": 1, "opens_at": "09:00", "closes_at": "18:00"},
                {"weekday": 2, "opens_at": "09:00", "closes_at": "18:00"},
            ]
        },
        headers=owner_headers,
    )
    assert business_hours.status_code == 200, business_hours.text

    payload = {
        "hours": [
            {"weekday": 0, "starts_at": "09:00", "ends_at": "13:00"},
            {"weekday": 0, "starts_at": "14:00", "ends_at": "18:00"},
            {"weekday": 1, "starts_at": "10:00", "ends_at": "16:00"},
        ]
    }
    replaced = client.put(
        f"/api/v1/businesses/{business['id']}/staff/{peer['id']}/working-hours",
        json=payload,
        headers=owner_headers,
    )
    assert replaced.status_code == 200, replaced.text
    assert len(replaced.json()["hours"]) == 3

    read = client.get(
        f"/api/v1/businesses/{business['id']}/staff/{peer['id']}/working-hours",
        headers=staff_headers,
    )
    assert read.status_code == 200
    assert read.json()["staff_id"] == peer["id"]

    overlap = client.put(
        f"/api/v1/businesses/{business['id']}/staff/{peer['id']}/working-hours",
        json={
            "hours": [
                {"weekday": 2, "starts_at": "09:00", "ends_at": "12:00"},
                {"weekday": 2, "starts_at": "11:30", "ends_at": "15:00"},
            ]
        },
        headers=owner_headers,
    )
    assert overlap.status_code == 422
    assert overlap.json()["error"]["code"] == "validation_error"

    invalid = client.put(
        f"/api/v1/businesses/{business['id']}/staff/{peer['id']}/working-hours",
        json={"hours": [{"weekday": 3, "starts_at": "18:00", "ends_at": "09:00"}]},
        headers=owner_headers,
    )
    assert invalid.status_code == 422

    wrong_staff = client.get(
        f"/api/v1/businesses/{business['id']}/staff/{uuid.uuid4()}/working-hours",
        headers=owner_headers,
    )
    assert wrong_staff.status_code == 404
    assert wrong_staff.json()["error"]["code"] == "STAFF_NOT_FOUND"


def test_schedule_exceptions_crud_and_validation(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _make_authed_user(make_user, login, "staff@example.com")
    business = _create_business(client, owner_headers)
    staff = _add_staff(client, owner_headers, business["id"], "staff@example.com")

    created = client.post(
        f"/api/v1/businesses/{business['id']}/staff/{staff['id']}/schedule-exceptions",
        json={
            "starts_at": "2026-12-20T00:00:00Z",
            "ends_at": "2026-12-27T00:00:00Z",
            "type": "LEAVE",
            "reason": "Annual leave",
        },
        headers=owner_headers,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["type"] == "LEAVE"
    assert body["reason"] == "Annual leave"
    exception_id = body["id"]

    listed = client.get(
        f"/api/v1/businesses/{business['id']}/staff/{staff['id']}/schedule-exceptions",
        headers=owner_headers,
    )
    assert listed.status_code == 200
    assert listed.json()["total"] == 1

    updated = client.patch(
        f"/api/v1/businesses/{business['id']}/staff/{staff['id']}"
        f"/schedule-exceptions/{exception_id}",
        json={"type": "BREAK", "reason": "Family matters"},
        headers=owner_headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["type"] == "BREAK"
    assert updated.json()["reason"] == "Family matters"

    invalid_patch = client.patch(
        f"/api/v1/businesses/{business['id']}/staff/{staff['id']}"
        f"/schedule-exceptions/{exception_id}",
        json={"ends_at": "2026-12-19T00:00:00Z"},
        headers=owner_headers,
    )
    assert invalid_patch.status_code == 422
    assert invalid_patch.json()["error"]["code"] == "INVALID_TIME_RANGE"

    invalid_create = client.post(
        f"/api/v1/businesses/{business['id']}/staff/{staff['id']}/schedule-exceptions",
        json={
            "starts_at": "2026-12-27T00:00:00Z",
            "ends_at": "2026-12-20T00:00:00Z",
        },
        headers=owner_headers,
    )
    assert invalid_create.status_code == 422
    assert invalid_create.json()["error"]["code"] == "validation_error"

    deleted = client.delete(
        f"/api/v1/businesses/{business['id']}/staff/{staff['id']}"
        f"/schedule-exceptions/{exception_id}",
        headers=owner_headers,
    )
    assert deleted.status_code == 204

    assert (
        client.get(
            f"/api/v1/businesses/{business['id']}/staff/{staff['id']}/schedule-exceptions",
            headers=owner_headers,
        ).json()["total"]
        == 0
    )

    missing = client.delete(
        f"/api/v1/businesses/{business['id']}/staff/{staff['id']}"
        f"/schedule-exceptions/{exception_id}",
        headers=owner_headers,
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "SCHEDULE_EXCEPTION_NOT_FOUND"
