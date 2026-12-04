"""Tests for public service and barber browsing (use case 7)."""

import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models import Business, BusinessStatus

PUBLIC_SERVICE_KEYS = {
    "id",
    "name",
    "description",
    "duration_minutes",
    "buffer_minutes",
    "price_amount",
    "currency",
}
PUBLIC_STAFF_KEYS = {"id", "display_name"}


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
    name: str = "Public Shop",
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
    name: str,
    *,
    status: str = "active",
    price: str = "19.99",
    **extra: Any,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": name,
        "duration_minutes": 30,
        "buffer_minutes": 0,
        "price_amount": price,
        "status": status,
    }
    payload.update(extra)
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
    *,
    display_name: str | None = None,
    service_ids: list[str] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {"email": email}
    if display_name is not None:
        payload["display_name"] = display_name
    if service_ids is not None:
        payload["service_ids"] = service_ids
    response = client.post(
        f"/api/v1/businesses/{business_id}/staff",
        json=payload,
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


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


def test_public_service_list_and_detail_schema_and_price(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _, customer_headers = _make_authed_user(make_user, login, "customer@example.com")
    business = _create_business(client, owner_headers)
    active = _create_service(
        client,
        owner_headers,
        business["id"],
        "Signature Cut",
        price="19.99",
        description="Consultation, wash, cut, and finish.",
        duration_minutes=45,
        buffer_minutes=10,
    )
    inactive = _create_service(
        client,
        owner_headers,
        business["id"],
        "Retired Cut",
        status="inactive",
    )

    anon_list = client.get(f"/api/v1/businesses/{business['id']}/services")
    assert anon_list.status_code == 200, anon_list.text
    list_body = anon_list.json()
    assert list_body["total"] == 1
    assert list_body["limit"] == 20
    assert list_body["offset"] == 0
    assert len(list_body["items"]) == 1

    item = list_body["items"][0]
    assert set(item) == PUBLIC_SERVICE_KEYS
    assert item["id"] == active["id"]
    assert item["price_amount"] == "19.99"
    assert Decimal(item["price_amount"]) == Decimal("19.99")
    assert "business_id" not in item
    assert "status" not in item
    assert "created_at" not in item
    assert "updated_at" not in item

    anon_detail = client.get(f"/api/v1/businesses/{business['id']}/services/{active['id']}")
    assert anon_detail.status_code == 200, anon_detail.text
    assert anon_detail.json() == item

    customer_list = client.get(
        f"/api/v1/businesses/{business['id']}/services",
        headers=customer_headers,
    )
    assert customer_list.status_code == 200, customer_list.text
    assert customer_list.json() == list_body
    customer_detail = client.get(
        f"/api/v1/businesses/{business['id']}/services/{active['id']}",
        headers=customer_headers,
    )
    assert customer_detail.status_code == 200, customer_detail.text
    assert customer_detail.json() == item

    hidden_detail = client.get(f"/api/v1/businesses/{business['id']}/services/{inactive['id']}")
    assert hidden_detail.status_code == 404
    assert hidden_detail.json()["error"]["code"] == "SERVICE_NOT_FOUND"

    owner_list = client.get(
        f"/api/v1/businesses/{business['id']}/services",
        headers=owner_headers,
    )
    assert owner_list.status_code == 200, owner_list.text
    assert owner_list.json()["total"] == 2
    owner_item = owner_list.json()["items"][0]
    assert owner_item["business_id"] == business["id"]
    assert owner_item["status"] in {"ACTIVE", "INACTIVE"}
    assert "created_at" in owner_item

    owner_detail = client.get(
        f"/api/v1/businesses/{business['id']}/services/{inactive['id']}",
        headers=owner_headers,
    )
    assert owner_detail.status_code == 200, owner_detail.text
    assert owner_detail.json()["status"] == "INACTIVE"


def test_public_services_hidden_when_business_not_active(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _, customer_headers = _make_authed_user(make_user, login, "customer@example.com")
    business = _create_business(client, owner_headers)
    service = _create_service(client, owner_headers, business["id"], "Signature Cut")
    inactive = _create_service(
        client,
        owner_headers,
        business["id"],
        "Retired Cut",
        status="inactive",
    )

    pause_response = client.patch(
        f"/api/v1/businesses/{business['id']}/status",
        json={"status": "PAUSED"},
        headers=owner_headers,
    )
    assert pause_response.status_code == 200, pause_response.text

    missing_list = client.get(f"/api/v1/businesses/{uuid.uuid4()}/services")
    paused_list = client.get(f"/api/v1/businesses/{business['id']}/services")
    assert paused_list.status_code == 404
    assert paused_list.json() == missing_list.json()

    missing_detail = client.get(f"/api/v1/businesses/{uuid.uuid4()}/services/{service['id']}")
    paused_detail = client.get(f"/api/v1/businesses/{business['id']}/services/{service['id']}")
    assert paused_detail.status_code == 404
    assert paused_detail.json() == missing_detail.json()

    assert (
        client.get(
            f"/api/v1/businesses/{business['id']}/services",
            headers=customer_headers,
        ).status_code
        == 404
    )

    owner_list = client.get(
        f"/api/v1/businesses/{business['id']}/services",
        headers=owner_headers,
    )
    assert owner_list.status_code == 200, owner_list.text
    assert owner_list.json()["total"] == 2
    owner_detail = client.get(
        f"/api/v1/businesses/{business['id']}/services/{service['id']}",
        headers=owner_headers,
    )
    assert owner_detail.status_code == 200, owner_detail.text
    owner_inactive_detail = client.get(
        f"/api/v1/businesses/{business['id']}/services/{inactive['id']}",
        headers=owner_headers,
    )
    assert owner_inactive_detail.status_code == 200, owner_inactive_detail.text
    assert owner_inactive_detail.json()["status"] == "INACTIVE"

    _set_business_status(db, business["id"], BusinessStatus.SUSPENDED)
    suspended_list = client.get(f"/api/v1/businesses/{business['id']}/services")
    assert suspended_list.status_code == 404
    assert suspended_list.json() == missing_list.json()
    assert (
        client.get(
            f"/api/v1/businesses/{business['id']}/services",
            headers=owner_headers,
        ).status_code
        == 200
    )


def test_public_service_q_filter_pagination_and_limit(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    business = _create_business(client, owner_headers)
    _create_service(client, owner_headers, business["id"], "Bravo Cut")
    _create_service(client, owner_headers, business["id"], "Alpha Cut")
    _create_service(client, owner_headers, business["id"], "Charlie Cut")
    _create_service(
        client,
        owner_headers,
        business["id"],
        "Hidden Alpha",
        status="inactive",
    )

    all_services = client.get(f"/api/v1/businesses/{business['id']}/services")
    assert all_services.status_code == 200, all_services.text
    assert all_services.json()["total"] == 3
    assert [item["name"] for item in all_services.json()["items"]] == [
        "Alpha Cut",
        "Bravo Cut",
        "Charlie Cut",
    ]

    for query in ("alpha", "ALPHA", "  alpha  "):
        filtered = client.get(
            f"/api/v1/businesses/{business['id']}/services",
            params={"q": query},
        )
        assert filtered.status_code == 200, filtered.text
        assert filtered.json()["total"] == 1
        assert filtered.json()["items"][0]["name"] == "Alpha Cut"

    no_match = client.get(
        f"/api/v1/businesses/{business['id']}/services",
        params={"q": "no-such-service"},
    )
    assert no_match.status_code == 200
    assert no_match.json()["items"] == []
    assert no_match.json()["total"] == 0

    first_page = client.get(
        f"/api/v1/businesses/{business['id']}/services",
        params={"limit": 2, "offset": 0},
    )
    assert first_page.status_code == 200, first_page.text
    assert first_page.json()["total"] == 3
    assert first_page.json()["limit"] == 2
    assert [item["name"] for item in first_page.json()["items"]] == [
        "Alpha Cut",
        "Bravo Cut",
    ]

    second_page = client.get(
        f"/api/v1/businesses/{business['id']}/services",
        params={"limit": 2, "offset": 2},
    )
    assert second_page.status_code == 200
    assert [item["name"] for item in second_page.json()["items"]] == ["Charlie Cut"]

    repeated = client.get(
        f"/api/v1/businesses/{business['id']}/services",
        params={"limit": 2, "offset": 0},
    )
    assert repeated.json()["items"] == first_page.json()["items"]

    too_large = client.get(
        f"/api/v1/businesses/{business['id']}/services",
        params={"limit": 101},
    )
    assert too_large.status_code == 422
    assert too_large.json()["error"]["code"] == "validation_error"


def test_public_staff_schema_visibility_and_member_access(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _, staff_headers = _make_authed_user(make_user, login, "alice@example.com")
    _, customer_headers = _make_authed_user(make_user, login, "customer@example.com")
    _make_authed_user(make_user, login, "bob@example.com")
    business = _create_business(client, owner_headers)

    alice = _add_staff(
        client,
        owner_headers,
        business["id"],
        "alice@example.com",
        display_name="Alice",
    )
    bob = _add_staff(
        client,
        owner_headers,
        business["id"],
        "bob@example.com",
        display_name="Bob",
    )
    _deactivate_staff(client, owner_headers, business["id"], bob["id"])

    anon_list = client.get(f"/api/v1/businesses/{business['id']}/staff")
    assert anon_list.status_code == 200, anon_list.text
    body = anon_list.json()
    assert body["total"] == 1
    assert len(body["items"]) == 1
    item = body["items"][0]
    assert set(item) == PUBLIC_STAFF_KEYS
    assert item == {"id": alice["id"], "display_name": "Alice"}
    assert "email" not in item
    assert "user_id" not in item
    assert "phone" not in item
    assert "status" not in item
    assert "service_ids" not in item

    customer_list = client.get(
        f"/api/v1/businesses/{business['id']}/staff",
        headers=customer_headers,
    )
    assert customer_list.status_code == 200, customer_list.text
    assert customer_list.json() == body

    owner_list = client.get(
        f"/api/v1/businesses/{business['id']}/staff",
        headers=owner_headers,
    )
    assert owner_list.status_code == 200, owner_list.text
    owner_item = owner_list.json()["items"][0]
    assert owner_item["email"] == "alice@example.com"
    assert "user_id" in owner_item
    assert "status" in owner_item

    owner_with_inactive = client.get(
        f"/api/v1/businesses/{business['id']}/staff",
        params={"include_inactive": True},
        headers=owner_headers,
    )
    assert owner_with_inactive.status_code == 200
    assert owner_with_inactive.json()["total"] == 2

    pause_response = client.patch(
        f"/api/v1/businesses/{business['id']}/status",
        json={"status": "PAUSED"},
        headers=owner_headers,
    )
    assert pause_response.status_code == 200, pause_response.text

    missing = client.get(f"/api/v1/businesses/{uuid.uuid4()}/staff")
    paused_anon = client.get(f"/api/v1/businesses/{business['id']}/staff")
    assert paused_anon.status_code == 404
    assert paused_anon.json() == missing.json()

    paused_customer = client.get(
        f"/api/v1/businesses/{business['id']}/staff",
        headers=customer_headers,
    )
    assert paused_customer.status_code == 404

    for headers in (owner_headers, staff_headers):
        member_view = client.get(
            f"/api/v1/businesses/{business['id']}/staff",
            headers=headers,
        )
        assert member_view.status_code == 200, member_view.text

    _set_business_status(db, business["id"], BusinessStatus.SUSPENDED)
    suspended = client.get(f"/api/v1/businesses/{business['id']}/staff")
    assert suspended.status_code == 404
    assert suspended.json() == missing.json()
    assert (
        client.get(
            f"/api/v1/businesses/{business['id']}/staff",
            headers=owner_headers,
        ).status_code
        == 200
    )


def test_public_staff_filter_by_service(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_a_headers = _make_authed_user(make_user, login, "ownera@example.com")
    _, owner_b_headers = _make_authed_user(make_user, login, "ownerb@example.com")
    _make_authed_user(make_user, login, "alice@example.com")
    _make_authed_user(make_user, login, "bob@example.com")
    _make_authed_user(make_user, login, "carol@example.com")
    _make_authed_user(make_user, login, "dave@example.com")
    _make_authed_user(make_user, login, "eve@example.com")

    business_a = _create_business(client, owner_a_headers, "Shop A")
    business_b = _create_business(client, owner_b_headers, "Shop B")
    cut = _create_service(client, owner_a_headers, business_a["id"], "Cut")
    beard = _create_service(client, owner_a_headers, business_a["id"], "Beard")
    retired = _create_service(client, owner_a_headers, business_a["id"], "Retired")
    other_service = _create_service(
        client,
        owner_b_headers,
        business_b["id"],
        "Other Shop Cut",
    )

    _add_staff(
        client,
        owner_a_headers,
        business_a["id"],
        "alice@example.com",
        display_name="Alice",
        service_ids=[cut["id"], beard["id"]],
    )
    _add_staff(
        client,
        owner_a_headers,
        business_a["id"],
        "bob@example.com",
        display_name="Bob",
        service_ids=[cut["id"]],
    )
    carol = _add_staff(
        client,
        owner_a_headers,
        business_a["id"],
        "carol@example.com",
        display_name="Carol",
        service_ids=[cut["id"]],
    )
    _deactivate_staff(client, owner_a_headers, business_a["id"], carol["id"])
    _add_staff(
        client,
        owner_a_headers,
        business_a["id"],
        "dave@example.com",
        display_name="Dave",
    )
    _add_staff(
        client,
        owner_a_headers,
        business_a["id"],
        "eve@example.com",
        display_name="Eve",
        service_ids=[retired["id"]],
    )
    _deactivate_service(client, owner_a_headers, business_a["id"], retired["id"])

    cut_staff = client.get(
        f"/api/v1/businesses/{business_a['id']}/staff",
        params={"service_id": cut["id"]},
    )
    assert cut_staff.status_code == 200, cut_staff.text
    assert cut_staff.json()["total"] == 2
    assert [item["display_name"] for item in cut_staff.json()["items"]] == [
        "Alice",
        "Bob",
    ]

    beard_staff = client.get(
        f"/api/v1/businesses/{business_a['id']}/staff",
        params={"service_id": beard["id"]},
    )
    assert beard_staff.status_code == 200
    assert [item["display_name"] for item in beard_staff.json()["items"]] == ["Alice"]

    inactive_service = client.get(
        f"/api/v1/businesses/{business_a['id']}/staff",
        params={"service_id": retired["id"]},
    )
    assert inactive_service.status_code == 200
    assert inactive_service.json()["items"] == []
    assert inactive_service.json()["total"] == 0

    cross_business = client.get(
        f"/api/v1/businesses/{business_a['id']}/staff",
        params={"service_id": other_service["id"]},
    )
    assert cross_business.status_code == 200
    assert cross_business.json()["items"] == []
    assert cross_business.json()["total"] == 0


def test_public_service_tenant_isolation(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_a_headers = _make_authed_user(make_user, login, "ownera@example.com")
    _, owner_b_headers = _make_authed_user(make_user, login, "ownerb@example.com")
    business_a = _create_business(client, owner_a_headers, "Shop A")
    business_b = _create_business(client, owner_b_headers, "Shop B")
    service_b = _create_service(
        client,
        owner_b_headers,
        business_b["id"],
        "Business B Cut",
    )

    cross_path = client.get(f"/api/v1/businesses/{business_a['id']}/services/{service_b['id']}")
    assert cross_path.status_code == 404
    assert cross_path.json()["error"]["code"] == "SERVICE_NOT_FOUND"

    cross_path_owner = client.get(
        f"/api/v1/businesses/{business_a['id']}/services/{service_b['id']}",
        headers=owner_a_headers,
    )
    assert cross_path_owner.status_code == 404
    assert cross_path_owner.json()["error"]["code"] == "SERVICE_NOT_FOUND"

    cross_search = client.get(
        f"/api/v1/businesses/{business_a['id']}/services",
        params={"q": "Business B Cut"},
    )
    assert cross_search.status_code == 200
    assert cross_search.json()["items"] == []
    assert cross_search.json()["total"] == 0
