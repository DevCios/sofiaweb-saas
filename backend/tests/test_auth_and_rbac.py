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


@pytest.mark.asyncio
async def test_forgot_and_reset_password_single_use_flow(client: AsyncClient, monkeypatch) -> None:
    captured_links: list[str] = []

    async def _fake_send_reset(*, to_email: str, full_name: str, reset_url: str) -> bool:
        captured_links.append(reset_url)
        return True

    monkeypatch.setattr("app.modules.auth.router.send_password_reset_email", _fake_send_reset)

    await register_customer(client, "resetme@ejemplo.pe", "ClaveInicial2026!", "Usuario Reset")

    # Unknown email still returns 200 (anti-enumeration) without sending email
    unknown = await client.post("/api/v1/auth/forgot-password", json={"email": "noexiste@ejemplo.pe"})
    assert unknown.status_code == 200
    assert len(captured_links) == 0

    # Registered email generates a signed reset link
    req = await client.post("/api/v1/auth/forgot-password", json={"email": "resetme@ejemplo.pe"})
    assert req.status_code == 200
    assert len(captured_links) == 1
    token = captured_links[0].split("token=", 1)[1]

    # Reset succeeds and updates password
    done = await client.post(
        "/api/v1/auth/reset-password",
        json={"token": token, "new_password": "NuevaClaveSegura2026!"},
    )
    assert done.status_code == 200, done.text

    # Reusing the same token must fail (single-use bound to password hash)
    replay = await client.post(
        "/api/v1/auth/reset-password",
        json={"token": token, "new_password": "OtraClave2026!"},
    )
    assert replay.status_code == 400

    # Login works with new password and fails with old password
    old_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "resetme@ejemplo.pe", "password": "ClaveInicial2026!"},
    )
    assert old_login.status_code == 401
    new_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "resetme@ejemplo.pe", "password": "NuevaClaveSegura2026!"},
    )
    assert new_login.status_code == 200
