from httpx import AsyncClient
import pytest

from tests.conftest import register_customer


@pytest.mark.asyncio
async def test_health_endpoint(client: AsyncClient) -> None:
    resp = await client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["base_domain"] == "gon.pe"


@pytest.mark.asyncio
async def test_register_login_refresh_and_me(client: AsyncClient) -> None:
    reg = await register_customer(client, "cliente1@ejemplo.pe", "Password2026!", "Juan Pérez")
    assert reg["user"]["email"] == "cliente1@ejemplo.pe"
    assert reg["user"]["role"] == "CUSTOMER"
    assert reg["user"]["customer"]["customer_ref"].startswith("CUS-")

    # Duplicate email fails with 409
    dup = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "cliente1@ejemplo.pe",
            "password": "Password2026!",
            "full_name": "Otro",
            "turnstile_token": "test-turnstile-token",
        },
    )
    assert dup.status_code == 409

    # Login with wrong password fails
    bad = await client.post(
        "/api/v1/auth/login",
        json={"email": "cliente1@ejemplo.pe", "password": "WrongPassword!"},
    )
    assert bad.status_code == 401

    # Login succeeds
    ok = await client.post(
        "/api/v1/auth/login",
        json={"email": "cliente1@ejemplo.pe", "password": "Password2026!"},
    )
    assert ok.status_code == 200
    tokens = ok.json()

    # Access /me
    me = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert me.status_code == 200
    assert me.json()["email"] == "cliente1@ejemplo.pe"

    # Refresh token issues new pair
    refreshed = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens["refresh_token"]},
    )
    assert refreshed.status_code == 200
    assert "access_token" in refreshed.json()


@pytest.mark.asyncio
async def test_customer_cannot_access_admin_endpoints(client: AsyncClient) -> None:
    reg = await register_customer(client, "normal@ejemplo.pe")
    headers = {"Authorization": f"Bearer {reg['access_token']}"}

    for path in ["/api/v1/admin/dashboard", "/api/v1/admin/customers", "/api/v1/admin/plans", "/api/v1/admin/orders"]:
        resp = await client.get(path, headers=headers)
        assert resp.status_code == 403, f"Expected 403 for {path}, got {resp.status_code}"
