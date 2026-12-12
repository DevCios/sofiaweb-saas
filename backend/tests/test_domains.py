from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import parse_qs

import httpx
from httpx import AsyncClient
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.enums import OrderStatus
from app.integrations.namecheap import NamecheapAPIError, NamecheapClient, NamecheapConfig
from app.main import app
from app.models.domain import Domain
from app.models.operations import AuditLog
from app.models.order import Order
from app.modules.domains.router import get_namecheap_client
from app.modules.domains.service import process_domain_registrations
from app.modules.payments.router import get_pay_sofia_client
from tests.conftest import register_customer
from tests.test_pay_sofia_and_payments import FakePaySofiaServer

NS = 'xmlns="http://api.namecheap.com/xml.response"'

CONTACT = {
    "first_name": "Ana",
    "last_name": "Quispe",
    "address1": "Av. Arequipa 123",
    "city": "Lima",
    "state_province": "Lima",
    "postal_code": "15001",
    "country": "PE",
    "phone": "+51.987654321",
    "email": "ana@ejemplo.pe",
}


def _ok(command: str, inner: str) -> str:
    return (
        f'<?xml version="1.0" encoding="utf-8"?><ApiResponse {NS} Status="OK"><Errors/>'
        f"<RequestedCommand>{command}</RequestedCommand>"
        f'<CommandResponse Type="{command}">{inner}</CommandResponse></ApiResponse>'
    )


def _error(number: str, message: str) -> str:
    return (
        f'<?xml version="1.0" encoding="utf-8"?><ApiResponse {NS} Status="ERROR">'
        f'<Errors><Error Number="{number}">{message}</Error></Errors></ApiResponse>'
    )


class FakeNamecheap:
    """In-memory Namecheap XML API following the documented responses."""

    def __init__(self) -> None:
        self.taken: set[str] = {"ocupado.com"}
        self.premium: set[str] = {"premium.com"}
        self.prices = {"com": "10.28", "net": "12.98"}
        self.registered: set[str] = set()
        self.calls: list[dict[str, str]] = []
        self.urls: list[str] = []
        self.create_error: str | None = None  # error number to return on create
        self.create_network_failure = False

    def make_client(self) -> NamecheapClient:
        cfg = NamecheapConfig(
            NAMECHEAP_SANDBOX=True,
            NAMECHEAP_API_USER="gonpe",
            NAMECHEAP_API_KEY="nc_test_key_never_real",
            NAMECHEAP_CLIENT_IP="203.0.113.10",
        )
        return NamecheapClient(config=cfg, transport=httpx.MockTransport(self._handler))

    def _handler(self, request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        self.urls.append(str(request.url))
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        assert form["ApiKey"] == "nc_test_key_never_real"
        assert form["ClientIp"] == "203.0.113.10"
        self.calls.append(form)
        cmd = form["Command"]

        if cmd == "namecheap.domains.check":
            items = []
            for d in form["DomainList"].split(","):
                available = d not in self.taken and d not in self.registered
                premium = d in self.premium
                items.append(
                    f'<DomainCheckResult Domain="{d}" Available="{str(available).lower()}" '
                    f'IsPremiumName="{str(premium).lower()}" IcannFee="0.18"/>'
                )
            return httpx.Response(200, text=_ok(cmd, "".join(items)))

        if cmd == "namecheap.users.getPricing":
            tld = form["ProductName"].lower()
            price = self.prices.get(tld)
            product = (
                f'<Product Name="{tld}"><Price Duration="1" DurationType="YEAR" Price="{price}" '
                f'RegularPrice="{price}" YourPrice="{price}" Currency="USD"/></Product>'
                if price
                else ""
            )
            inner = (
                '<UserGetPricingResult><ProductType Name="DOMAIN">'
                f'<ProductCategory Name="REGISTER">{product}</ProductCategory>'
                "</ProductType></UserGetPricingResult>"
            )
            return httpx.Response(200, text=_ok(cmd, inner))

        if cmd == "namecheap.domains.create":
            domain = form["DomainName"]
            if self.create_network_failure:
                self.create_network_failure = False
                self.registered.add(domain)  # registered, but the response is lost
                raise httpx.ReadTimeout("timeout", request=request)
            if self.create_error:
                return httpx.Response(200, text=_error(self.create_error, "Domain not available"))
            self.registered.add(domain)
            inner = (
                f'<DomainCreateResult Domain="{domain}" Registered="true" ChargedAmount="10.4600" '
                'DomainID="9001" OrderID="7001" TransactionID="5001" WhoisguardEnable="true" '
                'NonRealTimeDomain="false"/>'
            )
            return httpx.Response(200, text=_ok(cmd, inner))

        if cmd == "namecheap.domains.getInfo":
            domain = form["DomainName"]
            if domain not in self.registered:
                return httpx.Response(200, text=_error("4011103", "DomainName not Available"))
            inner = (
                f'<DomainGetInfoResult Status="Ok" ID="9001" DomainName="{domain}" OwnerName="gonpe" '
                'IsOwner="true" IsPremium="false"><DomainDetails><CreatedDate>12/11/2026</CreatedDate>'
                "<ExpiredDate>12/11/2027</ExpiredDate></DomainDetails></DomainGetInfoResult>"
            )
            return httpx.Response(200, text=_ok(cmd, inner))

        if cmd == "namecheap.domains.dns.setCustom":
            domain = f"{form['SLD']}.{form['TLD']}"
            inner = f'<DomainDNSSetCustomResult Domain="{domain}" Updated="true"/>'
            return httpx.Response(200, text=_ok(cmd, inner))

        return httpx.Response(200, text=_error("2011166", "Unknown command"))

    def commands(self, name: str) -> list[dict[str, str]]:
        return [c for c in self.calls if c["Command"] == name]


@pytest.fixture
def fake_nc(monkeypatch) -> FakeNamecheap:
    fake = FakeNamecheap()
    monkeypatch.setattr(settings, "DOMAIN_USD_TO_PEN_RATE", "3.75")
    app.dependency_overrides[get_namecheap_client] = fake.make_client
    yield fake
    app.dependency_overrides.pop(get_namecheap_client, None)


@pytest.fixture
def fake_pay() -> FakePaySofiaServer:
    fake = FakePaySofiaServer()
    app.dependency_overrides[get_pay_sofia_client] = lambda: fake.make_client()
    yield fake
    app.dependency_overrides.pop(get_pay_sofia_client, None)


async def _customer(client: AsyncClient, email: str) -> dict[str, str]:
    data = await register_customer(client, email)
    return {"Authorization": f"Bearer {data['access_token']}"}


async def _order_and_pay(
    client: AsyncClient,
    fake_pay: FakePaySofiaServer,
    headers: dict[str, str],
    domain: str,
) -> dict:
    resp = await client.post(
        "/api/v1/domains/orders", headers=headers, json={"domain": domain, "contact": CONTACT}
    )
    assert resp.status_code == 201, resp.text
    order = resp.json()["order"]
    pay = await client.post(f"/api/v1/orders/{order['id']}/pay", headers=headers)
    assert pay.status_code == 200, pay.text
    po_id = pay.json()["payment"]["pay_sofia_order_id"]
    fake_pay.orders[po_id]["status"] = "approved"
    st = await client.get(f"/api/v1/orders/{order['id']}/payment-status", headers=headers)
    assert st.status_code == 200, st.text
    assert st.json()["order_status"] == "PAID"
    assert st.json()["wizard_enabled"] is False
    return order


# --- Quote -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_check_available_domain_returns_price_in_pen(
    client: AsyncClient, fake_nc: FakeNamecheap
) -> None:
    resp = await client.post("/api/v1/domains/check", json={"domain": "  MiEmpresa.COM "})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # cost 10.28 + ICANN 0.18 = 10.46 -> +25 % = 13.08 USD -> x 3.75 = 49.05 PEN
    assert body == {
        "domain": "miempresa.com",
        "available": True,
        "years": 1,
        "currency": "PEN",
        "price_pen": "49.05",
        "reason": None,
    }
    # Cost and commission are never exposed to customers.
    assert "cost_usd" not in body


@pytest.mark.asyncio
async def test_check_taken_premium_and_unsupported_domains(
    client: AsyncClient, fake_nc: FakeNamecheap
) -> None:
    taken = (await client.post("/api/v1/domains/check", json={"domain": "ocupado.com"})).json()
    assert taken["available"] is False and taken["price_pen"] is None

    premium = (await client.post("/api/v1/domains/check", json={"domain": "premium.com"})).json()
    assert premium["available"] is False
    assert "premium" in premium["reason"]

    bad_tld = await client.post("/api/v1/domains/check", json={"domain": "miempresa.pe"})
    assert bad_tld.status_code == 422

    bad_name = await client.post("/api/v1/domains/check", json={"domain": "-mal_nombre.com"})
    assert bad_name.status_code == 422


@pytest.mark.asyncio
async def test_sales_disabled_without_exchange_rate(
    client: AsyncClient, fake_nc: FakeNamecheap, monkeypatch
) -> None:
    monkeypatch.setattr(settings, "DOMAIN_USD_TO_PEN_RATE", "")
    resp = await client.post("/api/v1/domains/check", json={"domain": "miempresa.com"})
    assert resp.status_code == 503


# --- Order, payment and registration -----------------------------------------


@pytest.mark.asyncio
async def test_domain_order_paid_then_registered(
    client: AsyncClient,
    db_session: AsyncSession,
    fake_nc: FakeNamecheap,
    fake_pay: FakePaySofiaServer,
) -> None:
    headers = await _customer(client, "dominio@ejemplo.pe")
    order = await _order_and_pay(client, fake_pay, headers, "miempresa.com")
    assert order["order_type"] == "DOMAIN"
    assert order["total_amount"] == "49.05"
    assert order["items"][0]["plan_id"] is None

    # Nothing is registered before the worker runs
    assert fake_nc.commands("namecheap.domains.create") == []

    nc = fake_nc.make_client()
    result = await process_domain_registrations(db_session, client=nc)
    assert result["active"] == 1

    created = fake_nc.commands("namecheap.domains.create")
    assert len(created) == 1
    sent = created[0]
    assert sent["DomainName"] == "miempresa.com"
    assert sent["Years"] == "1"
    assert sent["AddFreeWhoisguard"] == "yes" and sent["WGEnabled"] == "yes"
    for role in ("Registrant", "Tech", "Admin", "AuxBilling"):
        assert sent[f"{role}Phone"] == "+51.987654321"
        assert sent[f"{role}Country"] == "PE"
    # The API key travels in the POST body, never in the URL.
    assert all("nc_test_key_never_real" not in url for url in fake_nc.urls)

    record = (await db_session.execute(select(Domain))).scalar_one()
    assert record.status.value == "ACTIVE"
    assert record.namecheap_order_id == "7001"
    assert record.charged_amount_usd == Decimal("10.46")
    assert record.cost_usd == Decimal("10.46")
    assert record.commission_rate == Decimal("0.25")
    db_order = (await db_session.execute(select(Order).where(Order.id == record.order_id))).scalar_one()
    assert db_order.status.value == "ACTIVE"

    # Running again never registers twice
    again = await process_domain_registrations(db_session, client=nc)
    assert again["checked"] == 0
    assert len(fake_nc.commands("namecheap.domains.create")) == 1

    mine = (await client.get("/api/v1/domains/me", headers=headers)).json()
    assert [d["domain_name"] for d in mine] == ["miempresa.com"]
    assert mine[0]["status"] == "ACTIVE"
    assert "cost_usd" not in mine[0]

    # Domain orders have no configuration wizard
    wiz = await client.get(f"/api/v1/orders/{order['id']}/wizard", headers=headers)
    assert wiz.status_code == 409


@pytest.mark.asyncio
async def test_worker_claims_domains_one_by_one_and_skips_closed_orders(
    client: AsyncClient,
    db_session: AsyncSession,
    fake_nc: FakeNamecheap,
    fake_pay: FakePaySofiaServer,
) -> None:
    headers = await _customer(client, "varios@ejemplo.pe")
    for name in ("uno.com", "dos.com", "devuelto.com"):
        await _order_and_pay(client, fake_pay, headers, name)
    refunded = (
        await db_session.execute(select(Domain).where(Domain.domain_name == "devuelto.com"))
    ).scalar_one()
    closed = (await db_session.execute(select(Order).where(Order.id == refunded.order_id))).scalar_one()
    closed.status = OrderStatus.REFUNDED
    await db_session.commit()

    result = await process_domain_registrations(db_session, client=fake_nc.make_client(), batch_limit=10)
    assert result == {"checked": 2, "active": 2, "pending": 0, "failed": 0}
    sent = sorted(c["DomainName"] for c in fake_nc.commands("namecheap.domains.create"))
    assert sent == ["dos.com", "uno.com"]
    await db_session.refresh(refunded)
    assert refunded.status.value == "PAID"  # never sent to Namecheap

    # Later runs keep leaving the closed order's domain alone.
    assert (await process_domain_registrations(db_session, client=fake_nc.make_client(), batch_limit=1))[
        "checked"
    ] == 0


@pytest.mark.asyncio
async def test_unavailable_at_registration_marks_failed_and_requires_refund(
    client: AsyncClient,
    db_session: AsyncSession,
    fake_nc: FakeNamecheap,
    fake_pay: FakePaySofiaServer,
) -> None:
    headers = await _customer(client, "tarde@ejemplo.pe")
    await _order_and_pay(client, fake_pay, headers, "carrera.com")

    fake_nc.create_error = "3019166"  # someone else registered it meanwhile
    result = await process_domain_registrations(db_session, client=fake_nc.make_client())
    assert result["failed"] == 1

    record = (await db_session.execute(select(Domain))).scalar_one()
    assert record.status.value == "FAILED"
    db_order = (await db_session.execute(select(Order).where(Order.id == record.order_id))).scalar_one()
    assert db_order.status.value == "PROVISIONING_FAILED"
    audit = (
        await db_session.execute(select(AuditLog).where(AuditLog.action == "payment.requires_refund"))
    ).scalar_one()
    assert audit.after_state["domain"] == "carrera.com"


@pytest.mark.asyncio
async def test_lost_response_is_confirmed_with_getinfo_without_registering_twice(
    client: AsyncClient,
    db_session: AsyncSession,
    fake_nc: FakeNamecheap,
    fake_pay: FakePaySofiaServer,
) -> None:
    headers = await _customer(client, "timeout@ejemplo.pe")
    await _order_and_pay(client, fake_pay, headers, "lento.com")

    fake_nc.create_network_failure = True
    first = await process_domain_registrations(db_session, client=fake_nc.make_client())
    assert first["pending"] == 1
    record = (await db_session.execute(select(Domain))).scalar_one()
    assert record.status.value == "REGISTERING"

    # Make the row eligible for the re-check right away
    record.last_attempt_at = datetime(2020, 1, 1, tzinfo=timezone.utc)
    await db_session.commit()

    second = await process_domain_registrations(db_session, client=fake_nc.make_client())
    assert second["active"] == 1
    assert len(fake_nc.commands("namecheap.domains.create")) == 1
    await db_session.refresh(record)
    assert record.status.value == "ACTIVE"
    assert record.expires_at.year == 2027


@pytest.mark.asyncio
async def test_same_domain_cannot_be_ordered_twice(
    client: AsyncClient,
    fake_nc: FakeNamecheap,
) -> None:
    h1 = await _customer(client, "uno@ejemplo.pe")
    h2 = await _customer(client, "dos@ejemplo.pe")
    first = await client.post(
        "/api/v1/domains/orders", headers=h1, json={"domain": "unico.com", "contact": CONTACT}
    )
    assert first.status_code == 201
    second = await client.post(
        "/api/v1/domains/orders", headers=h2, json={"domain": "unico.com", "contact": CONTACT}
    )
    assert second.status_code == 409


@pytest.mark.asyncio
async def test_invalid_contact_phone_rejected(client: AsyncClient, fake_nc: FakeNamecheap) -> None:
    headers = await _customer(client, "fono@ejemplo.pe")
    bad = {**CONTACT, "phone": "987654321"}
    resp = await client.post(
        "/api/v1/domains/orders", headers=headers, json={"domain": "fono.com", "contact": bad}
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_namecheap_error_parsing() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=_error("1011102", "API Key is invalid or API access has not been enabled"))

    cfg = NamecheapConfig(
        NAMECHEAP_API_USER="gonpe", NAMECHEAP_API_KEY="k", NAMECHEAP_CLIENT_IP="203.0.113.10"
    )
    nc = NamecheapClient(config=cfg, transport=httpx.MockTransport(handler))
    with pytest.raises(NamecheapAPIError) as exc_info:
        await nc.check_domains(["x.com"])
    assert exc_info.value.error_numbers == ["1011102"]
    assert "API Key is invalid" in str(exc_info.value)
