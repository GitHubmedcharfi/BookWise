"""Tests for public business discovery (use case 6)."""

import uuid
from collections.abc import Callable
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models.business import Business, BusinessStatus

PUBLIC_BUSINESS_KEYS = {
    "id",
    "name",
    "description",
    "address",
    "phone",
    "timezone",
    "currency",
}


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
    name: str,
    **extra: Any,
) -> dict[str, Any]:
    payload = {"name": name, "timezone": "Africa/Tunis", **extra}
    response = client.post("/api/v1/businesses", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _set_status(db: Session, business_id: str, status: BusinessStatus) -> None:
    business = db.get(Business, uuid.UUID(business_id))
    assert business is not None
    business.status = status.value
    db.commit()


def test_public_list_returns_only_active_businesses(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    active = _create_business(client, owner_headers, "Active Shop")
    paused = _create_business(client, owner_headers, "Paused Shop")
    suspended = _create_business(client, owner_headers, "Suspended Shop")

    pause_response = client.patch(
        f"/api/v1/businesses/{paused['id']}/status",
        json={"status": "PAUSED"},
        headers=owner_headers,
    )
    assert pause_response.status_code == 200, pause_response.text
    _set_status(db, suspended["id"], BusinessStatus.SUSPENDED)

    response = client.get("/api/v1/businesses")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total"] == 1
    assert [item["id"] for item in body["items"]] == [active["id"]]
    assert body["limit"] == 20
    assert body["offset"] == 0
    assert set(body["items"][0]) == PUBLIC_BUSINESS_KEYS


def test_public_list_search_matches_name_and_address_case_insensitively(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    alpha = _create_business(
        client,
        owner_headers,
        "Alpha Cuts",
        address="1 Main Street",
    )
    beta = _create_business(
        client,
        owner_headers,
        "Beta Barber",
        address="99 Avenue Habib Bourguiba",
    )
    gamma = _create_business(
        client,
        owner_headers,
        "Gamma Studio",
        address="Downtown Tunis",
    )
    paused = _create_business(
        client,
        owner_headers,
        "Alpha Paused",
        address="Hidden Address",
    )
    pause_response = client.patch(
        f"/api/v1/businesses/{paused['id']}/status",
        json={"status": "PAUSED"},
        headers=owner_headers,
    )
    assert pause_response.status_code == 200, pause_response.text

    cases = [
        ("alpha", [alpha["id"]]),
        ("HABIB", [beta["id"]]),
        ("downtown", [gamma["id"]]),
        ("main", [alpha["id"]]),
        ("no-such-business", []),
    ]
    for query, expected_ids in cases:
        response = client.get("/api/v1/businesses", params={"q": query})
        assert response.status_code == 200, response.text
        body = response.json()
        assert [item["id"] for item in body["items"]] == expected_ids
        assert body["total"] == len(expected_ids)


def test_public_list_pagination_and_stable_order(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    created = [
        _create_business(client, owner_headers, "Bravo"),
        _create_business(client, owner_headers, "Alpha"),
        _create_business(client, owner_headers, "Alpha"),
    ]
    expected = sorted(created, key=lambda business: (business["name"], business["id"]))

    first_page = client.get("/api/v1/businesses", params={"limit": 2, "offset": 0})
    assert first_page.status_code == 200, first_page.text
    first_body = first_page.json()
    assert first_body["total"] == 3
    assert first_body["limit"] == 2
    assert first_body["offset"] == 0
    assert [item["id"] for item in first_body["items"]] == [
        business["id"] for business in expected[:2]
    ]

    second_page = client.get("/api/v1/businesses", params={"limit": 2, "offset": 2})
    assert second_page.status_code == 200, second_page.text
    assert [item["id"] for item in second_page.json()["items"]] == [
        business["id"] for business in expected[2:]
    ]

    repeated = client.get("/api/v1/businesses", params={"limit": 2, "offset": 0})
    assert repeated.json()["items"] == first_body["items"]

    too_large = client.get("/api/v1/businesses", params={"limit": 101})
    assert too_large.status_code == 422
    assert too_large.json()["error"]["code"] == "validation_error"


def test_public_profile_uses_exact_public_schema(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    business = _create_business(
        client,
        owner_headers,
        "Fade Factory",
        description="Modern barbershop.",
        address="12 Avenue Habib Bourguiba",
        phone="+216 71 000 000",
        currency="TND",
    )

    response = client.get(f"/api/v1/businesses/{business['id']}")
    assert response.status_code == 200, response.text
    body = response.json()

    assert set(body) == PUBLIC_BUSINESS_KEYS
    assert body == {
        "id": business["id"],
        "name": "Fade Factory",
        "description": "Modern barbershop.",
        "address": "12 Avenue Habib Bourguiba",
        "phone": "+216 71 000 000",
        "timezone": "Africa/Tunis",
        "currency": "TND",
    }


def test_non_active_business_hidden_from_public_but_visible_to_owner(
    client: TestClient,
    db: Session,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _, customer_headers = _make_authed_user(make_user, login, "customer@example.com")
    business = _create_business(client, owner_headers, "Paused Salon")

    pause_response = client.patch(
        f"/api/v1/businesses/{business['id']}/status",
        json={"status": "PAUSED"},
        headers=owner_headers,
    )
    assert pause_response.status_code == 200, pause_response.text

    assert client.get(f"/api/v1/businesses/{business['id']}").status_code == 404
    customer_view = client.get(
        f"/api/v1/businesses/{business['id']}",
        headers=customer_headers,
    )
    assert customer_view.status_code == 404

    owner_view = client.get(
        f"/api/v1/businesses/{business['id']}",
        headers=owner_headers,
    )
    assert owner_view.status_code == 200, owner_view.text
    assert owner_view.json()["status"] == "PAUSED"
    assert owner_view.json()["my_role"] == "OWNER"

    _set_status(db, business["id"], BusinessStatus.SUSPENDED)
    assert client.get(f"/api/v1/businesses/{business['id']}").status_code == 404
    suspended_owner_view = client.get(
        f"/api/v1/businesses/{business['id']}",
        headers=owner_headers,
    )
    assert suspended_owner_view.status_code == 200, suspended_owner_view.text
    assert suspended_owner_view.json()["status"] == "SUSPENDED"


def test_nonexistent_and_non_active_404_bodies_are_identical(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    business = _create_business(client, owner_headers, "Hidden Salon")
    pause_response = client.patch(
        f"/api/v1/businesses/{business['id']}/status",
        json={"status": "PAUSED"},
        headers=owner_headers,
    )
    assert pause_response.status_code == 200, pause_response.text

    hidden = client.get(f"/api/v1/businesses/{business['id']}")
    missing = client.get(f"/api/v1/businesses/{uuid.uuid4()}")

    assert hidden.status_code == 404
    assert missing.status_code == 404
    assert hidden.json() == missing.json()


def test_logged_in_customer_sees_same_public_data_as_visitor(
    client: TestClient,
    make_user: Callable[..., Any],
    login: Callable[..., dict[str, Any]],
) -> None:
    _, owner_headers = _make_authed_user(make_user, login, "owner@example.com")
    _, customer_headers = _make_authed_user(make_user, login, "customer@example.com")
    business = _create_business(client, owner_headers, "Public Salon")

    visitor_view = client.get(f"/api/v1/businesses/{business['id']}")
    customer_view = client.get(
        f"/api/v1/businesses/{business['id']}",
        headers=customer_headers,
    )

    assert visitor_view.status_code == 200, visitor_view.text
    assert customer_view.status_code == 200, customer_view.text
    assert customer_view.json() == visitor_view.json()
    assert set(customer_view.json()) == PUBLIC_BUSINESS_KEYS
