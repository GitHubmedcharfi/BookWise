"""Tests for the service catalogue and hardened staff-service assignments."""

import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models import Business, BusinessStatus, Service, ServiceStatus, StaffService


def _auth_headers(token_data: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": f"Bearer {token_data['access_token']}"}


def _make_authed_user(
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
    email: str,
) -> tuple[Any, dict[str, str]]:
    user = make_user(email=email)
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
    client: TestClient,
    headers: dict[str, str],
    business_id: str,
    name: str = "Signature Cut",
    **overrides: Any,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": name,
        "duration_minutes": 30,
        "buffer_minutes": 0,
        "price_amount": "19.99",
    }
    payload.update(overrides)
    response = client.post(
        f"/api/v1/businesses/{business_id}/services",
        json=payload,
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _add_staff(
    client: TestClient,
    headers: dict[str, str],
    business_id: str,
    email: str,
) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/businesses/{business_id}/staff",
        json={"email": email},
        headers=headers,
    )
    assert response.status_code in (200, 201), response.text
    return response.json()


def test_owner_service_lifecycle_and_decimal_round_trip(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, headers = _make_authed_user(make_user, login, "owner@example.com")
    business = _create_business(client, headers)

    created = client.post(
        f"/api/v1/businesses/{business['id']}/services",
        json={
            "name": "  Signature Cut  ",
            "description": "Consultation and finish.",
            "duration_minutes": 45,
            "buffer_minutes": 10,
            "price_amount": "19.99",
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["name"] == "Signature Cut"
    assert body["description"] == "Consultation and finish."
    assert body["duration_minutes"] == 45
    assert body["buffer_minutes"] == 10
    assert Decimal(body["price_amount"]) == Decimal("19.99")
    assert body["currency"] == "TND"
    assert body["status"] == ServiceStatus.ACTIVE.value

    stored = db.get(Service, uuid.UUID(body["id"]))
    assert stored is not None
    assert stored.price_amount == Decimal("19.99")

    updated = client.patch(
        f"/api/v1/businesses/{business['id']}/services/{body['id']}",
        json={"price_amount": "25.50", "duration_minutes": 60, "status": "inactive"},
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    assert Decimal(updated.json()["price_amount"]) == Decimal("25.50")
    assert updated.json()["duration_minutes"] == 60
    assert updated.json()["status"] == ServiceStatus.INACTIVE.value

    owner_all = client.get(
        f"/api/v1/businesses/{business['id']}/services",
        headers=headers,
    )
    assert owner_all.status_code == 200
    assert owner_all.json()["total"] == 1

    owner_active = client.get(
        f"/api/v1/businesses/{business['id']}/services",
        params={"status": "active"},
        headers=headers,
    )
    assert owner_active.json()["total"] == 0

    owner_inactive = client.get(
        f"/api/v1/businesses/{business['id']}/services",
        params={"status": "INACTIVE"},
        headers=headers,
    )
    assert owner_inactive.json()["total"] == 1

    public_list = client.get(f"/api/v1/businesses/{business['id']}/services")
    assert public_list.status_code == 200
    assert public_list.json()["total"] == 0

    public_detail = client.get(f"/api/v1/businesses/{business['id']}/services/{body['id']}")
    assert public_detail.status_code == 404
    assert public_detail.json()["error"]["code"] == "SERVICE_NOT_FOUND"


def test_service_validation_rejects_invalid_values_and_unknown_fields(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, headers = _make_authed_user(make_user, login, "owner@example.com")
    business = _create_business(client, headers)
    url = f"/api/v1/businesses/{business['id']}/services"

    invalid_payloads = [
        {"name": "Bad", "duration_minutes": 0, "price_amount": "10.00"},
        {
            "name": "Bad",
            "duration_minutes": 30,
            "buffer_minutes": -1,
            "price_amount": "10.00",
        },
        {"name": "Bad", "duration_minutes": 30, "price_amount": "-1.00"},
        {"name": "Bad", "duration_minutes": 30, "price_amount": "10.00", "currency": "EURO"},
        {"name": "Bad", "duration_minutes": 30, "price_amount": "10.00", "status": "paused"},
        {
            "name": "Bad",
            "duration_minutes": 30,
            "price_amount": "10.00",
            "unexpected": True,
        },
    ]
    for payload in invalid_payloads:
        response = client.post(url, json=payload, headers=headers)
        assert response.status_code == 422, (payload, response.text)
        assert response.json()["error"]["code"] == "validation_error"

    service = _create_service(client, headers, business["id"])
    service_url = f"{url}/{service['id']}"

    empty = client.patch(service_url, json={}, headers=headers)
    assert empty.status_code == 422

    unknown = client.patch(service_url, json={"price": "10.00"}, headers=headers)
    assert unknown.status_code == 422
    assert unknown.json()["error"]["code"] == "validation_error"


def test_service_writes_require_owner(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _, staff_headers = _make_authed_user(make_user, login, "staff@example.com")
    _, customer_headers = _make_authed_user(make_user, login, "customer@example.com")
    business = _create_business(client, owner_headers)
    _add_staff(client, owner_headers, business["id"], "staff@example.com")
    service = _create_service(client, owner_headers, business["id"])
    url = f"/api/v1/businesses/{business['id']}/services"

    unauthenticated = client.post(url, json={"name": "Nope", "duration_minutes": 30})
    assert unauthenticated.status_code == 401

    staff_create = client.post(
        url,
        json={"name": "Staff Service", "duration_minutes": 30, "price_amount": "10.00"},
        headers=staff_headers,
    )
    assert staff_create.status_code == 403
    assert staff_create.json()["error"]["code"] == "INSUFFICIENT_BUSINESS_ROLE"

    customer_create = client.post(
        url,
        json={"name": "Customer Service", "duration_minutes": 30, "price_amount": "10.00"},
        headers=customer_headers,
    )
    assert customer_create.status_code == 403
    assert customer_create.json()["error"]["code"] == "NOT_A_BUSINESS_MEMBER"

    staff_update = client.patch(
        f"{url}/{service['id']}",
        json={"name": "Changed by staff"},
        headers=staff_headers,
    )
    assert staff_update.status_code == 403
    assert staff_update.json()["error"]["code"] == "INSUFFICIENT_BUSINESS_ROLE"

    customer_update = client.patch(
        f"{url}/{service['id']}",
        json={"name": "Changed by customer"},
        headers=customer_headers,
    )
    assert customer_update.status_code == 403
    assert customer_update.json()["error"]["code"] == "NOT_A_BUSINESS_MEMBER"


def test_service_tenant_isolation(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_a_headers = _make_authed_user(make_user, login, "ownera@example.com")
    _, owner_b_headers = _make_authed_user(make_user, login, "ownerb@example.com")
    business_a = _create_business(client, owner_a_headers, "Shop A")
    business_b = _create_business(client, owner_b_headers, "Shop B")
    service_b = _create_service(client, owner_b_headers, business_b["id"], "Shop B Cut")

    wrong_path = client.get(
        f"/api/v1/businesses/{business_a['id']}/services/{service_b['id']}",
        headers=owner_a_headers,
    )
    assert wrong_path.status_code == 404
    assert wrong_path.json()["error"]["code"] == "SERVICE_NOT_FOUND"

    wrong_update = client.patch(
        f"/api/v1/businesses/{business_a['id']}/services/{service_b['id']}",
        json={"name": "Hijacked"},
        headers=owner_a_headers,
    )
    assert wrong_update.status_code == 404
    assert wrong_update.json()["error"]["code"] == "SERVICE_NOT_FOUND"

    other_business_write = client.patch(
        f"/api/v1/businesses/{business_b['id']}/services/{service_b['id']}",
        json={"name": "Hijacked"},
        headers=owner_a_headers,
    )
    assert other_business_write.status_code == 403
    assert other_business_write.json()["error"]["code"] == "NOT_A_BUSINESS_MEMBER"

    client.patch(
        f"/api/v1/businesses/{business_b['id']}/services/{service_b['id']}",
        json={"status": "inactive"},
        headers=owner_b_headers,
    )
    hidden_from_non_owner = client.get(
        f"/api/v1/businesses/{business_b['id']}/services/{service_b['id']}",
        headers=owner_a_headers,
    )
    assert hidden_from_non_owner.status_code == 404
    assert hidden_from_non_owner.json()["error"]["code"] == "SERVICE_NOT_FOUND"


def test_service_visibility_for_owner_public_staff_and_inactive_business(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _, staff_headers = _make_authed_user(make_user, login, "staff@example.com")
    business = _create_business(client, owner_headers)
    _add_staff(client, owner_headers, business["id"], "staff@example.com")
    active = _create_service(client, owner_headers, business["id"], "Active Cut")
    inactive = _create_service(
        client,
        owner_headers,
        business["id"],
        "Inactive Cut",
        status="inactive",
    )

    owner_list = client.get(
        f"/api/v1/businesses/{business['id']}/services",
        headers=owner_headers,
    )
    assert owner_list.json()["total"] == 2

    staff_list = client.get(
        f"/api/v1/businesses/{business['id']}/services",
        headers=staff_headers,
    )
    assert staff_list.status_code == 200
    assert [item["id"] for item in staff_list.json()["items"]] == [active["id"]]

    public_list = client.get(f"/api/v1/businesses/{business['id']}/services")
    assert public_list.status_code == 200
    assert [item["id"] for item in public_list.json()["items"]] == [active["id"]]

    public_inactive = client.get(f"/api/v1/businesses/{business['id']}/services/{inactive['id']}")
    assert public_inactive.status_code == 404

    paused = client.patch(
        f"/api/v1/businesses/{business['id']}/status",
        json={"status": "PAUSED"},
        headers=owner_headers,
    )
    assert paused.status_code == 200, paused.text

    assert client.get(f"/api/v1/businesses/{business['id']}/services").status_code == 404
    hidden_detail = client.get(f"/api/v1/businesses/{business['id']}/services/{active['id']}")
    assert hidden_detail.status_code == 404
    assert hidden_detail.json()["error"]["code"] == "BUSINESS_NOT_FOUND"

    owner_while_paused = client.get(
        f"/api/v1/businesses/{business['id']}/services",
        headers=owner_headers,
    )
    assert owner_while_paused.status_code == 200
    assert owner_while_paused.json()["total"] == 2

    stored_business = db.get(Business, uuid.UUID(business["id"]))
    assert stored_business is not None
    stored_business.status = BusinessStatus.SUSPENDED.value
    db.commit()

    assert client.get(f"/api/v1/businesses/{business['id']}/services").status_code == 404
    owner_while_suspended = client.get(
        f"/api/v1/businesses/{business['id']}/services",
        headers=owner_headers,
    )
    assert owner_while_suspended.status_code == 200
    assert owner_while_suspended.json()["total"] == 2


def test_duplicate_active_service_name_is_case_insensitive(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, headers = _make_authed_user(make_user, login, "owner@example.com")
    business = _create_business(client, headers)
    url = f"/api/v1/businesses/{business['id']}/services"
    first = _create_service(client, headers, business["id"], "Cut")

    duplicate = client.post(
        url,
        json={"name": "  cut  ", "duration_minutes": 30, "price_amount": "10.00"},
        headers=headers,
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "SERVICE_NAME_EXISTS"

    same_service_case_change = client.patch(
        f"{url}/{first['id']}",
        json={"name": "CUT"},
        headers=headers,
    )
    assert same_service_case_change.status_code == 200

    client.patch(f"{url}/{first['id']}", json={"status": "inactive"}, headers=headers)
    replacement = _create_service(client, headers, business["id"], "CUT")

    reactivate = client.patch(
        f"{url}/{first['id']}",
        json={"status": "active"},
        headers=headers,
    )
    assert reactivate.status_code == 409
    assert reactivate.json()["error"]["code"] == "SERVICE_NAME_EXISTS"

    stored = client.get(f"{url}/{replacement['id']}", headers=headers)
    assert stored.status_code == 200
    assert stored.json()["status"] == ServiceStatus.ACTIVE.value


def test_staff_assignment_rejects_invalid_and_inactive_services_atomically(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _, owner_b_headers = _make_authed_user(make_user, login, "ownerb@example.com")
    _make_authed_user(make_user, login, "staff@example.com")
    business = _create_business(client, owner_headers, "Shop A")
    business_b = _create_business(client, owner_b_headers, "Shop B")
    active = _create_service(client, owner_headers, business["id"], "Active Cut")
    inactive = _create_service(
        client,
        owner_headers,
        business["id"],
        "Inactive Cut",
        status="inactive",
    )
    other_business_service = _create_service(
        client,
        owner_b_headers,
        business_b["id"],
        "Other Cut",
    )
    staff = _add_staff(client, owner_headers, business["id"], "staff@example.com")
    staff_url = f"/api/v1/businesses/{business['id']}/staff/{staff['id']}/services"

    assigned = client.put(
        staff_url,
        json={"service_ids": [active["id"], active["id"]]},
        headers=owner_headers,
    )
    assert assigned.status_code == 200, assigned.text
    assert assigned.json()["service_ids"] == [active["id"]]
    assert assigned.json()["services"][0]["id"] == active["id"]
    assert assigned.json()["services"][0]["status"] == ServiceStatus.ACTIVE.value

    cross_business = client.put(
        staff_url,
        json={"service_ids": [active["id"], other_business_service["id"]]},
        headers=owner_headers,
    )
    assert cross_business.status_code == 422
    assert cross_business.json()["error"]["code"] == "SERVICE_NOT_IN_BUSINESS"
    assert any(
        other_business_service["id"] in detail.get("invalid_service_ids", [])
        for detail in cross_business.json()["error"]["details"]
    )

    still_assigned = client.get(staff_url, headers=owner_headers)
    assert still_assigned.json()["service_ids"] == [active["id"]]

    inactive_rejected = client.put(
        staff_url,
        json={"service_ids": [active["id"], inactive["id"]]},
        headers=owner_headers,
    )
    assert inactive_rejected.status_code == 422
    assert inactive_rejected.json()["error"]["code"] == "SERVICE_INACTIVE"
    assert any(
        inactive["id"] in detail.get("inactive_service_ids", [])
        for detail in inactive_rejected.json()["error"]["details"]
    )
    still_assigned = client.get(staff_url, headers=owner_headers)
    assert still_assigned.json()["service_ids"] == [active["id"]]

    deactivated = client.patch(
        f"/api/v1/businesses/{business['id']}/services/{active['id']}",
        json={"status": "inactive"},
        headers=owner_headers,
    )
    assert deactivated.status_code == 200

    assigned_after_deactivation = client.get(staff_url, headers=owner_headers)
    assert assigned_after_deactivation.status_code == 200
    assert assigned_after_deactivation.json()["service_ids"] == [active["id"]]
    assert assigned_after_deactivation.json()["services"][0]["status"] == (
        ServiceStatus.INACTIVE.value
    )
    assert db.query(StaffService).filter_by(staff_id=uuid.UUID(staff["id"])).count() == 1

    rejected_after_deactivation = client.put(
        staff_url,
        json={"service_ids": [active["id"]]},
        headers=owner_headers,
    )
    assert rejected_after_deactivation.status_code == 422
    assert rejected_after_deactivation.json()["error"]["code"] == "SERVICE_INACTIVE"

    public_staff = client.get(f"/api/v1/businesses/{business['id']}/staff")
    assert public_staff.status_code == 200
    assert set(public_staff.json()["items"][0]) == {"id", "display_name"}
