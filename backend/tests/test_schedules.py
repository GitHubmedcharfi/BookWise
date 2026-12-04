"""Tests for business closures, exception typing, and interval validation."""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models import ScheduleException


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
    *,
    timezone: str = "Africa/Tunis",
) -> dict[str, Any]:
    response = client.post(
        "/api/v1/businesses",
        json={"name": name, "timezone": timezone},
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


def _closure_payload(
    starts_at: str = "2026-12-24T00:00:00Z",
    ends_at: str = "2026-12-26T00:00:00Z",
    **extra: Any,
) -> dict[str, Any]:
    return {"starts_at": starts_at, "ends_at": ends_at, **extra}


def _parse_datetime(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def test_business_closure_crud_and_permissions(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _, staff_headers = _make_authed_user(make_user, login, "staff@example.com")
    _, customer_headers = _make_authed_user(make_user, login, "customer@example.com")
    business = _create_business(client, owner_headers)
    _add_staff(client, owner_headers, business["id"], "staff@example.com")
    url = f"/api/v1/businesses/{business['id']}/schedule-exceptions"

    created = client.post(
        url,
        json=_closure_payload(reason="Public holiday"),
        headers=owner_headers,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["type"] == "CLOSURE"
    assert body["staff_id"] is None
    assert body["business_id"] == business["id"]
    assert body["reason"] == "Public holiday"

    owner_list = client.get(url, headers=owner_headers)
    assert owner_list.status_code == 200, owner_list.text
    assert owner_list.json()["total"] == 1

    staff_list = client.get(url, headers=staff_headers)
    assert staff_list.status_code == 200, staff_list.text
    assert staff_list.json()["total"] == 1

    assert client.get(url).status_code == 401

    staff_create = client.post(url, json=_closure_payload(), headers=staff_headers)
    assert staff_create.status_code == 403
    assert staff_create.json()["error"]["code"] == "INSUFFICIENT_BUSINESS_ROLE"

    customer_create = client.post(url, json=_closure_payload(), headers=customer_headers)
    assert customer_create.status_code == 403
    assert customer_create.json()["error"]["code"] == "NOT_A_BUSINESS_MEMBER"

    exception_id = body["id"]
    staff_update = client.patch(
        f"{url}/{exception_id}",
        json={"reason": "Hacked"},
        headers=staff_headers,
    )
    assert staff_update.status_code == 403

    staff_delete = client.delete(f"{url}/{exception_id}", headers=staff_headers)
    assert staff_delete.status_code == 403

    updated = client.patch(
        f"{url}/{exception_id}",
        json={"reason": "New Year holiday"},
        headers=owner_headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["reason"] == "New Year holiday"

    null_type = client.patch(
        f"{url}/{exception_id}",
        json={"type": None},
        headers=owner_headers,
    )
    assert null_type.status_code == 422

    deleted = client.delete(f"{url}/{exception_id}", headers=owner_headers)
    assert deleted.status_code == 204
    assert client.get(url, headers=owner_headers).json()["total"] == 0

    assert client.post(url, json=_closure_payload()).status_code == 401


def test_exception_type_scope_and_duplicate_validation(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _make_authed_user(make_user, login, "staff@example.com")
    business = _create_business(client, owner_headers)
    staff = _add_staff(client, owner_headers, business["id"], "staff@example.com")
    closure_url = f"/api/v1/businesses/{business['id']}/schedule-exceptions"
    staff_url = f"/api/v1/businesses/{business['id']}/staff/{staff['id']}/schedule-exceptions"

    closure_with_staff = client.post(
        closure_url,
        json=_closure_payload(staff_id=staff["id"]),
        headers=owner_headers,
    )
    assert closure_with_staff.status_code == 422

    break_without_staff = client.post(
        closure_url,
        json=_closure_payload(type="BREAK"),
        headers=owner_headers,
    )
    assert break_without_staff.status_code == 422

    invalid_type = client.post(
        closure_url,
        json=_closure_payload(type="VACATION"),
        headers=owner_headers,
    )
    assert invalid_type.status_code == 422

    staff_closure = client.post(
        staff_url,
        json=_closure_payload(type="CLOSURE"),
        headers=owner_headers,
    )
    assert staff_closure.status_code == 422

    invalid_staff_type = client.post(
        staff_url,
        json=_closure_payload(type="OTHER"),
        headers=owner_headers,
    )
    assert invalid_staff_type.status_code == 422

    reversed_range = client.post(
        closure_url,
        json=_closure_payload(
            starts_at="2026-12-26T00:00:00Z",
            ends_at="2026-12-24T00:00:00Z",
        ),
        headers=owner_headers,
    )
    assert reversed_range.status_code == 422

    staff_reversed_range = client.post(
        staff_url,
        json=_closure_payload(
            starts_at="2026-12-26T00:00:00Z",
            ends_at="2026-12-24T00:00:00Z",
            type="LEAVE",
        ),
        headers=owner_headers,
    )
    assert staff_reversed_range.status_code == 422

    closure = client.post(
        closure_url,
        json=_closure_payload(staff_id=None),
        headers=owner_headers,
    )
    assert closure.status_code == 201, closure.text
    duplicate_closure = client.post(
        closure_url,
        json=_closure_payload(),
        headers=owner_headers,
    )
    assert duplicate_closure.status_code == 409
    assert duplicate_closure.json()["error"]["code"] == "SCHEDULE_EXCEPTION_EXISTS"

    staff_exception = client.post(
        staff_url,
        json=_closure_payload(type="LEAVE"),
        headers=owner_headers,
    )
    assert staff_exception.status_code == 201, staff_exception.text
    duplicate_staff_exception = client.post(
        staff_url,
        json=_closure_payload(type="LEAVE"),
        headers=owner_headers,
    )
    assert duplicate_staff_exception.status_code == 409
    assert duplicate_staff_exception.json()["error"]["code"] == "SCHEDULE_EXCEPTION_EXISTS"

    overlapping = client.post(
        staff_url,
        json=_closure_payload(
            starts_at="2026-12-24T00:00:00Z",
            ends_at="2026-12-25T00:00:00Z",
            type="LEAVE",
        ),
        headers=owner_headers,
    )
    assert overlapping.status_code == 201, overlapping.text


def test_schedule_exception_tenant_isolation(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_a_headers = _make_authed_user(make_user, login, "ownera@example.com")
    _, owner_b_headers = _make_authed_user(make_user, login, "ownerb@example.com")
    _make_authed_user(make_user, login, "barberb@example.com")
    business_a = _create_business(client, owner_a_headers, "Shop A")
    business_b = _create_business(client, owner_b_headers, "Shop B")
    staff_b = _add_staff(client, owner_b_headers, business_b["id"], "barberb@example.com")

    closure_b = client.post(
        f"/api/v1/businesses/{business_b['id']}/schedule-exceptions",
        json=_closure_payload(),
        headers=owner_b_headers,
    )
    assert closure_b.status_code == 201, closure_b.text
    closure_b_id = closure_b.json()["id"]

    staff_exception_b = client.post(
        f"/api/v1/businesses/{business_b['id']}/staff/{staff_b['id']}/schedule-exceptions",
        json=_closure_payload(type="LEAVE"),
        headers=owner_b_headers,
    )
    assert staff_exception_b.status_code == 201, staff_exception_b.text
    staff_exception_b_id = staff_exception_b.json()["id"]

    closure_url_b = f"/api/v1/businesses/{business_b['id']}/schedule-exceptions"
    staff_url_b = f"/api/v1/businesses/{business_b['id']}/staff/{staff_b['id']}/schedule-exceptions"

    assert client.get(closure_url_b, headers=owner_a_headers).status_code == 403
    assert (
        client.post(closure_url_b, json=_closure_payload(), headers=owner_a_headers).status_code
        == 403
    )
    assert (
        client.patch(
            f"{closure_url_b}/{closure_b_id}",
            json={"reason": "Hacked"},
            headers=owner_a_headers,
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"{closure_url_b}/{closure_b_id}",
            headers=owner_a_headers,
        ).status_code
        == 403
    )

    assert client.get(staff_url_b, headers=owner_a_headers).status_code == 403
    assert (
        client.post(
            staff_url_b,
            json=_closure_payload(type="LEAVE"),
            headers=owner_a_headers,
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"{staff_url_b}/{staff_exception_b_id}",
            json={"reason": "Hacked"},
            headers=owner_a_headers,
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"{staff_url_b}/{staff_exception_b_id}",
            headers=owner_a_headers,
        ).status_code
        == 403
    )

    cross_id_patch = client.patch(
        f"/api/v1/businesses/{business_a['id']}/schedule-exceptions/{closure_b_id}",
        json={"reason": "Hacked"},
        headers=owner_a_headers,
    )
    assert cross_id_patch.status_code == 404
    assert cross_id_patch.json()["error"]["code"] == "SCHEDULE_EXCEPTION_NOT_FOUND"

    cross_staff = client.get(
        f"/api/v1/businesses/{business_a['id']}/staff/{staff_b['id']}/schedule-exceptions",
        headers=owner_a_headers,
    )
    assert cross_staff.status_code == 404
    assert cross_staff.json()["error"]["code"] == "STAFF_NOT_FOUND"


def test_business_closures_and_staff_exceptions_are_separate(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _make_authed_user(make_user, login, "staff@example.com")
    business = _create_business(client, owner_headers)
    staff = _add_staff(client, owner_headers, business["id"], "staff@example.com")

    closure = client.post(
        f"/api/v1/businesses/{business['id']}/schedule-exceptions",
        json=_closure_payload(),
        headers=owner_headers,
    )
    assert closure.status_code == 201, closure.text

    staff_exception = client.post(
        f"/api/v1/businesses/{business['id']}/staff/{staff['id']}/schedule-exceptions",
        json=_closure_payload(type="LEAVE"),
        headers=owner_headers,
    )
    assert staff_exception.status_code == 201, staff_exception.text

    closures = client.get(
        f"/api/v1/businesses/{business['id']}/schedule-exceptions",
        headers=owner_headers,
    )
    assert closures.status_code == 200
    assert closures.json()["total"] == 1
    assert closures.json()["items"][0]["staff_id"] is None

    staff_exceptions = client.get(
        f"/api/v1/businesses/{business['id']}/staff/{staff['id']}/schedule-exceptions",
        headers=owner_headers,
    )
    assert staff_exceptions.status_code == 200
    assert staff_exceptions.json()["total"] == 1
    assert staff_exceptions.json()["items"][0]["staff_id"] == staff["id"]


def test_working_hours_overlap_touch_atomicity_and_business_hours(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _make_authed_user(make_user, login, "staff@example.com")
    business = _create_business(client, owner_headers)
    staff = _add_staff(client, owner_headers, business["id"], "staff@example.com")

    business_hours = client.put(
        f"/api/v1/businesses/{business['id']}/hours",
        json={
            "hours": [
                {"weekday": 0, "opens_at": "09:00", "closes_at": "18:00"},
                {"weekday": 1, "opens_at": "09:00", "closes_at": "12:00"},
                {"weekday": 1, "opens_at": "13:00", "closes_at": "18:00"},
                {"weekday": 2, "is_closed": True},
            ]
        },
        headers=owner_headers,
    )
    assert business_hours.status_code == 200, business_hours.text

    url = f"/api/v1/businesses/{business['id']}/staff/{staff['id']}/working-hours"
    valid = client.put(
        url,
        json={
            "hours": [
                {"weekday": 0, "starts_at": "09:00", "ends_at": "12:00"},
                {"weekday": 0, "starts_at": "13:00", "ends_at": "15:00"},
            ]
        },
        headers=owner_headers,
    )
    assert valid.status_code == 200, valid.text
    assert len(valid.json()["hours"]) == 2

    touching = client.put(
        url,
        json={
            "hours": [
                {"weekday": 0, "starts_at": "09:00", "ends_at": "12:00"},
                {"weekday": 0, "starts_at": "12:00", "ends_at": "14:00"},
            ]
        },
        headers=owner_headers,
    )
    assert touching.status_code == 422
    assert touching.json()["error"]["code"] == "validation_error"

    overlapping = client.put(
        url,
        json={
            "hours": [
                {"weekday": 0, "starts_at": "09:00", "ends_at": "12:00"},
                {"weekday": 0, "starts_at": "11:00", "ends_at": "14:00"},
            ]
        },
        headers=owner_headers,
    )
    assert overlapping.status_code == 422
    assert overlapping.json()["error"]["code"] == "validation_error"

    outside_hours = client.put(
        url,
        json={"hours": [{"weekday": 0, "starts_at": "09:00", "ends_at": "19:00"}]},
        headers=owner_headers,
    )
    assert outside_hours.status_code == 422
    assert outside_hours.json()["error"]["code"] == "validation_error"

    closed_day = client.put(
        url,
        json={"hours": [{"weekday": 2, "starts_at": "09:00", "ends_at": "12:00"}]},
        headers=owner_headers,
    )
    assert closed_day.status_code == 422
    assert closed_day.json()["error"]["code"] == "validation_error"

    split_shift_gap = client.put(
        url,
        json={"hours": [{"weekday": 1, "starts_at": "12:30", "ends_at": "13:30"}]},
        headers=owner_headers,
    )
    assert split_shift_gap.status_code == 422
    assert split_shift_gap.json()["error"]["code"] == "validation_error"

    unchanged = client.get(url, headers=owner_headers)
    assert unchanged.status_code == 200
    assert len(unchanged.json()["hours"]) == 2


def test_business_hours_closed_days_and_duplicate_validation(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    business = _create_business(client, owner_headers)
    url = f"/api/v1/businesses/{business['id']}/hours"

    closed = client.put(
        url,
        json={"hours": [{"weekday": 0, "is_closed": True}]},
        headers=owner_headers,
    )
    assert closed.status_code == 200, closed.text
    assert closed.json()["hours"][0]["is_closed"] is True
    assert closed.json()["hours"][0]["opens_at"] is None

    duplicate_closed = client.put(
        url,
        json={
            "hours": [
                {"weekday": 0, "is_closed": True},
                {"weekday": 0, "is_closed": True},
            ]
        },
        headers=owner_headers,
    )
    assert duplicate_closed.status_code == 422

    mixed_closed_open = client.put(
        url,
        json={
            "hours": [
                {"weekday": 0, "is_closed": True},
                {"weekday": 0, "opens_at": "09:00", "closes_at": "17:00"},
            ]
        },
        headers=owner_headers,
    )
    assert mixed_closed_open.status_code == 422

    missing_close = client.put(
        url,
        json={"hours": [{"weekday": 1, "opens_at": "09:00"}]},
        headers=owner_headers,
    )
    assert missing_close.status_code == 422

    reversed_range = client.put(
        url,
        json={"hours": [{"weekday": 1, "opens_at": "17:00", "closes_at": "09:00"}]},
        headers=owner_headers,
    )
    assert reversed_range.status_code == 422

    unchanged = client.get(url, headers=owner_headers)
    assert unchanged.json()["hours"][0]["is_closed"] is True


def test_closure_date_only_uses_business_timezone(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    business = _create_business(
        client,
        owner_headers,
        timezone="Africa/Tunis",
    )
    url = f"/api/v1/businesses/{business['id']}/schedule-exceptions"

    created = client.post(
        url,
        json={
            "starts_at": "2026-12-24",
            "ends_at": "2026-12-25",
            "reason": "Holiday",
        },
        headers=owner_headers,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    expected_start = datetime(2026, 12, 23, 23, 0, tzinfo=UTC)
    expected_end = datetime(2026, 12, 24, 23, 0, tzinfo=UTC)
    assert _parse_datetime(body["starts_at"]) == expected_start
    assert _parse_datetime(body["ends_at"]) == expected_end

    stored = db.get(ScheduleException, uuid.UUID(body["id"]))
    assert stored is not None
    assert stored.starts_at == expected_start
    assert stored.ends_at == expected_end

    in_range = client.get(
        url,
        params={"from": "2026-12-24", "to": "2026-12-24"},
        headers=owner_headers,
    )
    assert in_range.status_code == 200, in_range.text
    assert in_range.json()["total"] == 1

    out_of_range = client.get(
        url,
        params={"from": "2026-12-25", "to": "2026-12-25"},
        headers=owner_headers,
    )
    assert out_of_range.status_code == 200
    assert out_of_range.json()["total"] == 0

    huge_range = client.get(
        url,
        params={"from": "2025-01-01", "to": "2027-12-31"},
        headers=owner_headers,
    )
    assert huge_range.status_code == 422

    invalid_range = client.get(
        url,
        params={"from": "2026-12-25", "to": "2026-12-24"},
        headers=owner_headers,
    )
    assert invalid_range.status_code == 422

    paginated = client.get(
        url,
        params={"limit": 1, "offset": 0},
        headers=owner_headers,
    )
    assert paginated.status_code == 200
    assert paginated.json()["total"] == 1
    assert len(paginated.json()["items"]) == 1
