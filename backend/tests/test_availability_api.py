"""API tests for public availability search (use case 8)."""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models import Business, BusinessStatus

BUSINESS_TIMEZONE = "Africa/Tunis"


def _auth_headers(token_data: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": f"Bearer {token_data['access_token']}"}


def _make_authed_user(
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
    email: str,
) -> tuple[Any, dict[str, str]]:
    user = make_user(email=email)
    return user, _auth_headers(login(email))


def _future_local_date(days: int = 7) -> str:
    today = datetime.now(UTC).astimezone(ZoneInfo(BUSINESS_TIMEZONE)).date()
    return (today + timedelta(days=days)).isoformat()


def _create_business(
    client: TestClient,
    headers: dict[str, str],
    name: str = "Availability Shop",
) -> dict[str, Any]:
    response = client.post(
        "/api/v1/businesses",
        json={"name": name, "timezone": BUSINESS_TIMEZONE},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _create_service(
    client: TestClient,
    headers: dict[str, str],
    business_id: str,
    name: str = "Signature Cut",
    *,
    duration_minutes: int = 30,
    buffer_minutes: int = 10,
) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/businesses/{business_id}/services",
        json={
            "name": name,
            "duration_minutes": duration_minutes,
            "buffer_minutes": buffer_minutes,
            "price_amount": "19.99",
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _add_staff(
    client: TestClient,
    headers: dict[str, str],
    business_id: str,
    email: str,
    *,
    display_name: str,
    service_ids: list[str] | None = None,
) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/businesses/{business_id}/staff",
        json={
            "email": email,
            "display_name": display_name,
            "service_ids": service_ids or [],
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _set_business_hours(
    client: TestClient,
    headers: dict[str, str],
    business_id: str,
    *,
    weekdays: tuple[int, ...] = tuple(range(7)),
) -> None:
    response = client.put(
        f"/api/v1/businesses/{business_id}/hours",
        json={
            "hours": [
                {"weekday": weekday, "opens_at": "09:00", "closes_at": "17:00"}
                for weekday in weekdays
            ]
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text


def _set_working_hours(
    client: TestClient,
    headers: dict[str, str],
    business_id: str,
    staff_id: str,
    *,
    weekdays: tuple[int, ...] = tuple(range(7)),
) -> None:
    response = client.put(
        f"/api/v1/businesses/{business_id}/staff/{staff_id}/working-hours",
        json={
            "hours": [
                {"weekday": weekday, "starts_at": "09:00", "ends_at": "17:00"}
                for weekday in weekdays
            ]
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text


def _deactivate_staff(
    client: TestClient,
    headers: dict[str, str],
    business_id: str,
    staff_id: str,
) -> None:
    response = client.patch(
        f"/api/v1/businesses/{business_id}/staff/{staff_id}/status",
        json={"status": "INACTIVE"},
        headers=headers,
    )
    assert response.status_code == 200, response.text


def _deactivate_service(
    client: TestClient,
    headers: dict[str, str],
    business_id: str,
    service_id: str,
) -> None:
    response = client.patch(
        f"/api/v1/businesses/{business_id}/services/{service_id}",
        json={"status": "inactive"},
        headers=headers,
    )
    assert response.status_code == 200, response.text


def _set_business_status(db: Session, business_id: str, status: BusinessStatus) -> None:
    business = db.get(Business, uuid.UUID(business_id))
    assert business is not None
    business.status = status.value
    db.commit()


def _availability(
    client: TestClient,
    business_id: str,
    *,
    service_id: str,
    date_from: str,
    date_to: str | None = None,
    staff_id: str | None = None,
) -> Any:
    params: dict[str, str] = {
        "service_id": service_id,
        "date_from": date_from,
    }
    if date_to is not None:
        params["date_to"] = date_to
    if staff_id is not None:
        params["staff_id"] = staff_id
    return client.get(
        f"/api/v1/businesses/{business_id}/availability",
        params=params,
    )


def _parse_datetime(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def test_anonymous_availability_returns_slots_and_advisory_notice(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _make_authed_user(make_user, login, "barber@example.com")
    business = _create_business(client, owner_headers)
    service = _create_service(client, owner_headers, business["id"])
    staff = _add_staff(
        client,
        owner_headers,
        business["id"],
        "barber@example.com",
        display_name="Ali Barber",
        service_ids=[service["id"]],
    )
    _set_business_hours(client, owner_headers, business["id"])
    _set_working_hours(client, owner_headers, business["id"], staff["id"])

    local_date = _future_local_date()
    response = _availability(
        client,
        business["id"],
        service_id=service["id"],
        date_from=local_date,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {
        "timezone",
        "service",
        "slots",
        "slots_are_advisory",
        "notice",
    }
    assert body["timezone"] == BUSINESS_TIMEZONE
    assert body["service"] == {
        "id": service["id"],
        "name": "Signature Cut",
        "duration_minutes": 30,
        "buffer_minutes": 10,
    }
    assert body["slots_are_advisory"] is True
    assert "not held" in body["notice"].lower()
    assert "not held" in response.text.lower()
    assert body["slots"]
    assert set(body["slots"][0]) == {
        "starts_at",
        "ends_at",
        "staff_id",
        "staff_display_name",
    }
    assert body["slots"][0]["staff_id"] == staff["id"]
    assert body["slots"][0]["staff_display_name"] == "Ali Barber"

    starts = [_parse_datetime(slot["starts_at"]) for slot in body["slots"]]
    ends = [_parse_datetime(slot["ends_at"]) for slot in body["slots"]]
    assert all(start.tzinfo is not None for start in starts)
    assert starts == sorted(starts)
    assert all(
        end - start == timedelta(minutes=40) for start, end in zip(starts, ends, strict=True)
    )
    assert {
        start.astimezone(ZoneInfo(BUSINESS_TIMEZONE)).date().isoformat() for start in starts
    } == {local_date}


def test_no_slots_returns_200_with_empty_list(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _make_authed_user(make_user, login, "barber@example.com")
    business = _create_business(client, owner_headers)
    service = _create_service(client, owner_headers, business["id"])
    staff = _add_staff(
        client,
        owner_headers,
        business["id"],
        "barber@example.com",
        display_name="Ali Barber",
        service_ids=[service["id"]],
    )
    _set_business_hours(client, owner_headers, business["id"])
    _set_working_hours(client, owner_headers, business["id"], staff["id"])
    _set_business_hours(client, owner_headers, business["id"], weekdays=())

    response = _availability(
        client,
        business["id"],
        service_id=service["id"],
        date_from=_future_local_date(),
    )
    assert response.status_code == 200, response.text
    assert response.json()["slots"] == []


def test_inactive_business_service_and_cross_tenant_service_return_404(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_a_headers = _make_authed_user(make_user, login, "ownera@example.com")
    _, owner_b_headers = _make_authed_user(make_user, login, "ownerb@example.com")
    business_a = _create_business(client, owner_a_headers, "Shop A")
    business_b = _create_business(client, owner_b_headers, "Shop B")
    service_a = _create_service(client, owner_a_headers, business_a["id"])
    service_b = _create_service(client, owner_b_headers, business_b["id"])
    _set_business_hours(client, owner_a_headers, business_a["id"])
    _set_business_hours(client, owner_b_headers, business_b["id"])

    paused = client.patch(
        f"/api/v1/businesses/{business_a['id']}/status",
        json={"status": "PAUSED"},
        headers=owner_a_headers,
    )
    assert paused.status_code == 200, paused.text
    paused_response = _availability(
        client,
        business_a["id"],
        service_id=service_a["id"],
        date_from=_future_local_date(),
    )
    assert paused_response.status_code == 404
    assert paused_response.json()["error"]["code"] == "BUSINESS_NOT_FOUND"

    _set_business_status(db, business_a["id"], BusinessStatus.SUSPENDED)
    suspended_response = _availability(
        client,
        business_a["id"],
        service_id=service_a["id"],
        date_from=_future_local_date(),
    )
    assert suspended_response.status_code == 404
    assert suspended_response.json()["error"]["code"] == "BUSINESS_NOT_FOUND"

    _set_business_status(db, business_a["id"], BusinessStatus.ACTIVE)
    _deactivate_service(client, owner_a_headers, business_a["id"], service_a["id"])
    inactive_response = _availability(
        client,
        business_a["id"],
        service_id=service_a["id"],
        date_from=_future_local_date(),
    )
    assert inactive_response.status_code == 404
    assert inactive_response.json()["error"]["code"] == "SERVICE_NOT_FOUND"

    cross_tenant = _availability(
        client,
        business_a["id"],
        service_id=service_b["id"],
        date_from=_future_local_date(),
    )
    assert cross_tenant.status_code == 404
    assert cross_tenant.json()["error"]["code"] == "SERVICE_NOT_FOUND"


def test_staff_filter_rejects_unqualified_inactive_and_cross_tenant_staff(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _make_authed_user(make_user, login, "qualified@example.com")
    _make_authed_user(make_user, login, "unqualified@example.com")
    business = _create_business(client, owner_headers)
    service = _create_service(client, owner_headers, business["id"])
    qualified = _add_staff(
        client,
        owner_headers,
        business["id"],
        "qualified@example.com",
        display_name="Qualified Barber",
        service_ids=[service["id"]],
    )
    unqualified = _add_staff(
        client,
        owner_headers,
        business["id"],
        "unqualified@example.com",
        display_name="Unqualified Barber",
    )
    _set_business_hours(client, owner_headers, business["id"])
    _set_working_hours(client, owner_headers, business["id"], qualified["id"])
    _set_working_hours(client, owner_headers, business["id"], unqualified["id"])

    local_date = _future_local_date()
    all_staff = _availability(
        client,
        business["id"],
        service_id=service["id"],
        date_from=local_date,
    )
    assert all_staff.status_code == 200, all_staff.text
    assert {slot["staff_id"] for slot in all_staff.json()["slots"]} == {qualified["id"]}

    unqualified_response = _availability(
        client,
        business["id"],
        service_id=service["id"],
        date_from=local_date,
        staff_id=unqualified["id"],
    )
    assert unqualified_response.status_code == 404
    assert unqualified_response.json()["error"]["code"] == "STAFF_NOT_FOUND"

    _deactivate_staff(client, owner_headers, business["id"], qualified["id"])
    inactive_response = _availability(
        client,
        business["id"],
        service_id=service["id"],
        date_from=local_date,
        staff_id=qualified["id"],
    )
    assert inactive_response.status_code == 404
    assert inactive_response.json()["error"]["code"] == "STAFF_NOT_FOUND"

    _, other_owner_headers = _make_authed_user(make_user, login, "other@example.com")
    other_business = _create_business(client, other_owner_headers, "Other Shop")
    other_service = _create_service(client, other_owner_headers, other_business["id"])
    other_staff = _add_staff(
        client,
        other_owner_headers,
        other_business["id"],
        "qualified@example.com",
        display_name="Cross Tenant Barber",
        service_ids=[other_service["id"]],
    )
    cross_tenant_response = _availability(
        client,
        business["id"],
        service_id=service["id"],
        date_from=local_date,
        staff_id=other_staff["id"],
    )
    assert cross_tenant_response.status_code == 404
    assert cross_tenant_response.json()["error"]["code"] == "STAFF_NOT_FOUND"


def test_date_range_and_horizon_validation(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    business = _create_business(client, owner_headers)
    service = _create_service(client, owner_headers, business["id"])
    _set_business_hours(client, owner_headers, business["id"])

    local_date = _future_local_date()

    reversed_range = _availability(
        client,
        business["id"],
        service_id=service["id"],
        date_from=local_date,
        date_to=_future_local_date(days=6),
    )
    assert reversed_range.status_code == 422
    assert reversed_range.json()["error"]["code"] == "validation_error"

    too_long = _availability(
        client,
        business["id"],
        service_id=service["id"],
        date_from=local_date,
        date_to=_future_local_date(days=22),
    )
    assert too_long.status_code == 422
    assert too_long.json()["error"]["code"] == "validation_error"

    beyond_horizon = _availability(
        client,
        business["id"],
        service_id=service["id"],
        date_from=_future_local_date(days=61),
    )
    assert beyond_horizon.status_code == 422
    assert beyond_horizon.json()["error"]["code"] == "validation_error"


def test_multi_day_range_returns_slots_grouped_by_local_date(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _make_authed_user(make_user, login, "barber@example.com")
    business = _create_business(client, owner_headers)
    service = _create_service(client, owner_headers, business["id"])
    staff = _add_staff(
        client,
        owner_headers,
        business["id"],
        "barber@example.com",
        display_name="Ali Barber",
        service_ids=[service["id"]],
    )
    _set_business_hours(client, owner_headers, business["id"])
    _set_working_hours(client, owner_headers, business["id"], staff["id"])

    date_from = _future_local_date()
    date_to = _future_local_date(days=8)
    response = _availability(
        client,
        business["id"],
        service_id=service["id"],
        date_from=date_from,
        date_to=date_to,
    )
    assert response.status_code == 200, response.text
    slots = response.json()["slots"]
    assert slots
    local_dates = {
        _parse_datetime(slot["starts_at"])
        .astimezone(ZoneInfo(BUSINESS_TIMEZONE))
        .date()
        .isoformat()
        for slot in slots
    }
    assert local_dates == {date_from, date_to}
    starts = [_parse_datetime(slot["starts_at"]) for slot in slots]
    assert starts == sorted(starts)
