"""API tests for public availability search (use case 8 & 9)."""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models import Business, BusinessStatus
from app.modules.availability.provider import BusyInterval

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
    headers: dict[str, str] | None = None,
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
        headers=headers,
    )


def _parse_datetime(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


AVAILABILITY_RESPONSE_KEYS = {
    "timezone",
    "service",
    "slots",
    "slots_are_advisory",
    "notice",
}
AVAILABILITY_SLOT_KEYS = {"starts_at", "ends_at", "staff_id", "staff_display_name"}
AVAILABILITY_SERVICE_KEYS = {"id", "name", "duration_minutes", "buffer_minutes"}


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
    assert set(body) == AVAILABILITY_RESPONSE_KEYS
    assert body["timezone"] == BUSINESS_TIMEZONE
    assert set(body["service"]) == AVAILABILITY_SERVICE_KEYS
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
    assert set(body["slots"][0]) == AVAILABILITY_SLOT_KEYS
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


def test_invalid_or_expired_token_behaves_as_anonymous(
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

    # Invalid token
    invalid_response = _availability(
        client,
        business["id"],
        service_id=service["id"],
        date_from=local_date,
        headers={"Authorization": "Bearer invalid.token.here"},
    )
    assert invalid_response.status_code == 200, invalid_response.text

    # Expired token (malformed but valid JWT structure would need actual expiry)
    # We test with a token that will fail validation
    expired_token = (
        "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
        "eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4gRG9lIiwiaWF0IjoxNTE2MjM5MDIyfQ."
        "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
    )
    expired_response = _availability(
        client,
        business["id"],
        service_id=service["id"],
        date_from=local_date,
        headers={"Authorization": expired_token},
    )
    assert expired_response.status_code == 200, expired_response.text

    # Both should return same data as anonymous
    anon_response = _availability(
        client,
        business["id"],
        service_id=service["id"],
        date_from=local_date,
    )
    assert invalid_response.json() == anon_response.json()
    assert expired_response.json() == anon_response.json()


def test_anonymous_and_customer_responses_identical(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _, customer_headers = _make_authed_user(make_user, login, "customer@example.com")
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

    anon_response = _availability(
        client,
        business["id"],
        service_id=service["id"],
        date_from=local_date,
    )
    customer_response = _availability(
        client,
        business["id"],
        service_id=service["id"],
        date_from=local_date,
        headers=customer_headers,
    )

    assert anon_response.status_code == 200
    assert customer_response.status_code == 200
    assert anon_response.json() == customer_response.json()


def test_exact_key_set_no_leaked_fields(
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

    # Top-level keys
    assert set(body) == AVAILABILITY_RESPONSE_KEYS

    # Service keys
    assert set(body["service"]) == AVAILABILITY_SERVICE_KEYS
    assert "price_amount" not in body["service"]
    assert "currency" not in body["service"]
    assert "description" not in body["service"]
    assert "status" not in body["service"]

    # Slot keys
    for slot in body["slots"]:
        assert set(slot) == AVAILABILITY_SLOT_KEYS
        assert "booking_id" not in slot
        assert "customer_id" not in slot
        assert "busy_interval" not in slot
        assert "exception_reason" not in slot
        assert "working_hours" not in slot
        assert "booked" not in slot


def test_paused_and_suspended_business_404_identical_to_nonexistent(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    business = _create_business(client, owner_headers)
    service = _create_service(client, owner_headers, business["id"])
    _set_business_hours(client, owner_headers, business["id"])

    # PAUSED
    paused = client.patch(
        f"/api/v1/businesses/{business['id']}/status",
        json={"status": "PAUSED"},
        headers=owner_headers,
    )
    assert paused.status_code == 200, paused.text
    paused_response = _availability(
        client,
        business["id"],
        service_id=service["id"],
        date_from=_future_local_date(),
    )
    assert paused_response.status_code == 404
    assert paused_response.json()["error"]["code"] == "BUSINESS_NOT_FOUND"

    # SUSPENDED
    _set_business_status(db, business["id"], BusinessStatus.SUSPENDED)
    suspended_response = _availability(
        client,
        business["id"],
        service_id=service["id"],
        date_from=_future_local_date(),
    )
    assert suspended_response.status_code == 404
    assert suspended_response.json()["error"]["code"] == "BUSINESS_NOT_FOUND"

    # Nonexistent business
    missing_response = _availability(
        client,
        str(uuid.uuid4()),
        service_id=service["id"],
        date_from=_future_local_date(),
    )
    assert missing_response.status_code == 404
    assert missing_response.json()["error"]["code"] == "BUSINESS_NOT_FOUND"

    # All three 404 bodies must be identical
    assert paused_response.json() == suspended_response.json() == missing_response.json()


def test_cache_control_header_present(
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
    assert response.status_code == 200
    assert "cache-control" in response.headers
    assert response.headers["cache-control"] == "no-store"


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


def test_busy_interval_blocks_slots_without_revealing_reason(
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

    # First, get baseline slots without busy interval
    baseline_response = _availability(
        client,
        business["id"],
        service_id=service["id"],
        date_from=local_date,
    )
    assert baseline_response.status_code == 200
    baseline_slots = baseline_response.json()["slots"]
    assert baseline_slots

    # Now use a custom provider that returns a busy interval
    # We need to test this at the service level since the router uses the default provider
    from app.db.session import SessionLocal
    from app.modules.availability.service import AvailabilityService

    db = SessionLocal()
    try:
        # Create a provider that returns a busy interval covering exactly one slot
        # Use a 15-minute busy interval (matching granularity) to block exactly one slot
        class BusyProvider:
            def get_active_busy_intervals(self, staff_ids, start_utc, end_utc):
                if not baseline_slots:
                    return []
                first_slot_start = _parse_datetime(baseline_slots[0]["starts_at"])
                # Block exactly one 15-minute granularity slot
                first_slot_end = first_slot_start + timedelta(minutes=15)
                return [
                    BusyInterval(
                        staff_id=uuid.UUID(staff["id"]),
                        starts_at=first_slot_start,
                        ends_at=first_slot_end,
                    )
                ]

        service_with_busy = AvailabilityService(db, busy_provider=BusyProvider())
        result = service_with_busy.get_availability(
            uuid.UUID(business["id"]),
            uuid.UUID(service["id"]),
            date_from=datetime.fromisoformat(local_date).date(),
            date_to=None,
            staff_id=None,
        )

        # The first slot should be blocked (exactly one slot removed)
        assert len(result.slots) == len(baseline_slots) - 1
        # The blocked slot should not appear
        blocked_start = baseline_slots[0]["starts_at"]
        blocked_starts = {
            slot.starts_at.isoformat().replace("+00:00", "Z") for slot in result.slots
        }
        assert blocked_start not in blocked_starts

        # Response should not reveal why the slot was blocked
        response_dict = result.model_dump()
        assert set(response_dict) == AVAILABILITY_RESPONSE_KEYS
        for slot in response_dict["slots"]:
            assert set(slot) == AVAILABILITY_SLOT_KEYS
            assert "booked" not in slot
            assert "busy" not in slot
            assert "blocked" not in slot
    finally:
        db.close()
