from datetime import timedelta

from httpx import AsyncClient
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import utc_now
from app.models.subdomain import SubdomainReservation


@pytest.mark.asyncio
async def test_subdomain_syntax_and_reserved_validation(client: AsyncClient) -> None:
    invalid_cases = [
        "ab",                  # too short
        "-invalido",           # leading hyphen
        "invalido-",           # trailing hyphen
        "doble--guion",        # consecutive hyphens
        "sub.nivel",           # extra dot
        "www",                 # system reserved
        "mail",                # system reserved
        "admin",               # system reserved
        "mi-sunat-oficial",    # blocked substring
    ]
    for candidate in invalid_cases:
        resp = await client.post("/api/v1/subdomains/check", json={"subdomain": candidate})
        assert resp.status_code == 200
        assert resp.json()["available"] is False, f"{candidate} should NOT be available"
        assert resp.json()["reason"]

    # Valid subdomain (also accepts typing full .gon.pe suffix)
    ok = await client.post("/api/v1/subdomains/check", json={"subdomain": "FerreteriaLima.gon.pe"})
    assert ok.status_code == 200
    body = ok.json()
    assert body["available"] is True
    assert body["label"] == "ferreterialima"
    assert body["fqdn"] == "ferreterialima.gon.pe"


@pytest.mark.asyncio
async def test_subdomain_reservation_prevents_duplicates_and_releases_on_expiry(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    # Reserve subdomain
    r1 = await client.post("/api/v1/subdomains/reserve", json={"subdomain": "consultorio-norte"})
    assert r1.status_code == 201
    res_data = r1.json()
    assert res_data["fqdn"] == "consultorio-norte.gon.pe"
    assert res_data["status"] == "ACTIVE"

    # Second check shows unavailable
    chk = await client.post("/api/v1/subdomains/check", json={"subdomain": "consultorio-norte"})
    assert chk.json()["available"] is False

    # Second reserve fails with 409 Conflict
    r2 = await client.post("/api/v1/subdomains/reserve", json={"subdomain": "consultorio-norte"})
    assert r2.status_code == 409

    # Simulate expiration in DB -> subdomain becomes available again automatically
    stmt = select(SubdomainReservation).where(
        SubdomainReservation.reservation_token == res_data["reservation_token"]
    )
    row = (await db_session.execute(stmt)).scalar_one()
    row.expires_at = utc_now() - timedelta(minutes=1)
    await db_session.commit()

    chk_after = await client.post("/api/v1/subdomains/check", json={"subdomain": "consultorio-norte"})
    assert chk_after.json()["available"] is True

    # New reservation now succeeds
    r3 = await client.post("/api/v1/subdomains/reserve", json={"subdomain": "consultorio-norte"})
    assert r3.status_code == 201
