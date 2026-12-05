from uuid import UUID

from httpx import AsyncClient
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import OrderStatus
from app.main import app
from app.models.operations import ProvisioningJob, ProvisioningJobStep
from app.models.order import Order, WizardConfiguration
from app.modules.payments.router import get_pay_sofia_client
from tests.conftest import register_customer
from tests.test_pay_sofia_and_payments import FakePaySofiaServer, _create_order_for_customer


async def _create_paid_order(
    client: AsyncClient,
    headers: dict[str, str],
    subdomain: str,
    plan_code: str = "GON_NEGOCIO",
) -> dict:
    fake = FakePaySofiaServer()
    app.dependency_overrides[get_pay_sofia_client] = lambda: fake.make_client()
    try:
        order = await _create_order_for_customer(client, headers, subdomain, plan_code=plan_code)
        pay = (await client.post(f"/api/v1/orders/{order['id']}/pay", headers=headers)).json()
        po_id = pay["payment"]["pay_sofia_order_id"]
        fake.orders[po_id]["status"] = "approved"
        st = await client.get(f"/api/v1/orders/{order['id']}/payment-status", headers=headers)
        assert st.status_code == 200
        assert st.json()["order_status"] == "PAID"
        return order
    finally:
        app.dependency_overrides.pop(get_pay_sofia_client, None)


@pytest.mark.asyncio
async def test_wizard_blocked_before_payment_and_anti_idor(client: AsyncClient) -> None:
    c1 = await register_customer(client, "wiz-owner@ejemplo.pe")
    c2 = await register_customer(client, "wiz-other@ejemplo.pe")
    h1 = {"Authorization": f"Bearer {c1['access_token']}"}
    h2 = {"Authorization": f"Bearer {c2['access_token']}"}

    # Unpaid order cannot access wizard
    unpaid = await _create_order_for_customer(client, h1, "sinpagar-web")
    r_unpaid = await client.get(f"/api/v1/orders/{unpaid['id']}/wizard", headers=h1)
    assert r_unpaid.status_code == 409

    # Paid order unlocks wizard for owner ONLY
    paid = await _create_paid_order(client, h1, "pagado-web")
    r_owner = await client.get(f"/api/v1/orders/{paid['id']}/wizard", headers=h1)
    assert r_owner.status_code == 200
    assert r_owner.json()["order_status"] == "CONFIGURING"

    # Anti-IDOR: Customer B cannot access Customer A's wizard
    r_other = await client.get(f"/api/v1/orders/{paid['id']}/wizard", headers=h2)
    assert r_other.status_code == 404


@pytest.mark.asyncio
async def test_wizard_bundle_validation_encryption_recovery_and_confirm(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    c1 = await register_customer(client, "wiz-bundle@ejemplo.pe")
    h1 = {"Authorization": f"Bearer {c1['access_token']}"}
    order = await _create_paid_order(client, h1, "ferreteria-andes", plan_code="GON_NEGOCIO")
    oid = order["id"]

    # 1. WordPress validation: reject unauthorized template & reserved admin username & weak password
    bad_tpl = await client.put(
        f"/api/v1/orders/{oid}/wizard/wordpress",
        headers=h1,
        json={
            "site_title": "Ferretería Andes",
            "business_name": "Ferretería Andes SAC",
            "business_category": "ferreteria",
            "template_slug": "untrusted-evil-theme",
            "contact_email": "dueno@ejemplo.pe",
            "wp_admin_user": "gestorwp",
            "wp_admin_password": "StrongPassword2026",
        },
    )
    assert bad_tpl.status_code == 422

    bad_user = await client.put(
        f"/api/v1/orders/{oid}/wizard/wordpress",
        headers=h1,
        json={
            "site_title": "Ferretería Andes",
            "business_name": "Ferretería Andes SAC",
            "business_category": "ferreteria",
            "template_slug": "astra-negocio",
            "contact_email": "dueno@ejemplo.pe",
            "wp_admin_user": "admin",
            "wp_admin_password": "StrongPassword2026",
        },
    )
    assert bad_user.status_code == 422

    # 2. Save valid WordPress draft
    wp_secret = "FerreteriaPass2026!"
    wp_ok = await client.put(
        f"/api/v1/orders/{oid}/wizard/wordpress",
        headers=h1,
        json={
            "site_title": "Ferretería Andes",
            "business_name": "Ferretería Andes SAC",
            "description": "Materiales de construcción en Lima",
            "business_category": "ferreteria",
            "template_slug": "astra-negocio",
            "contact_phone": "+51 999 111 222",
            "contact_email": "contacto@ferreteria-andes.gon.pe",
            "wp_admin_user": "gestor_andes",
            "wp_admin_password": wp_secret,
        },
    )
    assert wp_ok.status_code == 200, wp_ok.text
    wp_body = wp_ok.json()
    assert wp_body["is_wordpress_ready"] is True
    assert wp_body["is_email_ready"] is False
    assert wp_body["can_confirm"] is False
    assert wp_body["wp_config"]["has_admin_password"] is True
    assert wp_secret not in wp_ok.text  # Never leaked in response

    # Verify secret is encrypted at rest in DB (no plaintext)
    wiz_row = (
        await db_session.execute(
            select(WizardConfiguration).where(WizardConfiguration.order_id == UUID(order["id"]))
        )
    ).scalar_one()
    assert wiz_row.encrypted_secrets is not None
    assert wp_secret not in wiz_row.encrypted_secrets

    # 3. Resume draft later and update site_title WITHOUT re-entering password
    wp_edit = await client.put(
        f"/api/v1/orders/{oid}/wizard/wordpress",
        headers=h1,
        json={
            "site_title": "Ferretería Los Andes",
            "business_name": "Ferretería Andes SAC",
            "business_category": "ferreteria",
            "template_slug": "blocksy-comercio",
            "contact_email": "contacto@ferreteria-andes.gon.pe",
            "wp_admin_user": "gestor_andes",
        },
    )
    assert wp_edit.status_code == 200
    assert wp_edit.json()["wp_config"]["has_admin_password"] is True

    # 4. Email validation against GON_NEGOCIO limits (max 5 mailboxes, 2048 MB/mailbox)
    too_many_mb = await client.put(
        f"/api/v1/orders/{oid}/wizard/email",
        headers=h1,
        json={
            "mailboxes": [
                {"local_part": f"user{i}", "quota_mb": 512, "password": "MailPassword2026"}
                for i in range(6)
            ],
            "aliases": [],
        },
    )
    assert too_many_mb.status_code == 422

    over_quota = await client.put(
        f"/api/v1/orders/{oid}/wizard/email",
        headers=h1,
        json={
            "mailboxes": [
                {"local_part": "contacto", "quota_mb": 4096, "password": "MailPassword2026"}
            ],
            "aliases": [],
        },
    )
    assert over_quota.status_code == 422

    reserved_mb = await client.put(
        f"/api/v1/orders/{oid}/wizard/email",
        headers=h1,
        json={
            "mailboxes": [
                {"local_part": "postmaster", "quota_mb": 1024, "password": "MailPassword2026"}
            ],
            "aliases": [],
        },
    )
    assert reserved_mb.status_code == 422

    # 5. Save valid mailboxes & alias
    mb_secret = "CorreoSeguro2026!"
    email_ok = await client.put(
        f"/api/v1/orders/{oid}/wizard/email",
        headers=h1,
        json={
            "mailboxes": [
                {"local_part": "contacto", "display_name": "Contacto", "quota_mb": 2048, "password": mb_secret},
                {"local_part": "ventas", "display_name": "Ventas", "quota_mb": 2048, "password": mb_secret},
            ],
            "aliases": [
                {
                    "source_local_part": "info",
                    "destinations": ["contacto@ferreteria-andes.gon.pe"],
                }
            ],
        },
    )
    assert email_ok.status_code == 200, email_ok.text
    e_body = email_ok.json()
    assert e_body["is_email_ready"] is True
    assert e_body["can_confirm"] is True
    assert e_body["email_config"]["total_allocated_mb"] == 4096
    assert mb_secret not in email_ok.text

    # 6. Confirmation requires explicit confirm_installation=True
    no_confirm = await client.post(
        f"/api/v1/orders/{oid}/wizard/confirm",
        headers=h1,
        json={"confirm_installation": False},
    )
    assert no_confirm.status_code == 400

    # 7. Confirm installation -> order moves to PROVISIONING & queues ProvisioningJob + Steps
    confirmed = await client.post(
        f"/api/v1/orders/{oid}/wizard/confirm",
        headers=h1,
        json={"confirm_installation": True},
    )
    assert confirmed.status_code == 200, confirmed.text
    c_body = confirmed.json()
    assert c_body["order_status"] == OrderStatus.PROVISIONING.value
    assert c_body["confirmed_at"] is not None
    assert c_body["provisioning_job_id"] is not None

    # Verify provisioning steps were created in DB
    jobs = (
        await db_session.execute(
            select(ProvisioningJob).where(ProvisioningJob.order_id == UUID(order["id"]))
        )
    ).scalars().all()
    assert len(jobs) == 1
    steps = (
        await db_session.execute(
            select(ProvisioningJobStep)
            .where(ProvisioningJobStep.job_id == jobs[0].id)
            .order_by(ProvisioningJobStep.step_order.asc())
        )
    ).scalars().all()
    step_names = [s.step_name for s in steps]
    assert "create_cyberpanel_site" in step_names
    assert "install_wordpress_wpcli" in step_names
    assert "create_mailu_domain" in step_names
    assert "publish_dkim_and_email_dns" in step_names
    assert "verify_web_access" in step_names
    assert "verify_email_service" in step_names

    # Editing after confirmation is rejected (409)
    post_edit = await client.put(
        f"/api/v1/orders/{oid}/wizard/email",
        headers=h1,
        json={
            "mailboxes": [
                {"local_part": "contacto", "quota_mb": 1024, "password": mb_secret}
            ],
            "aliases": [],
        },
    )
    assert post_edit.status_code == 409


@pytest.mark.asyncio
async def test_wizard_email_only_plan_skips_wordpress(client: AsyncClient) -> None:
    c1 = await register_customer(client, "wiz-mailonly@ejemplo.pe")
    h1 = {"Authorization": f"Bearer {c1['access_token']}"}
    order = await _create_paid_order(client, h1, "estudio-mail", plan_code="GON_CORREO")
    oid = order["id"]

    # WordPress endpoint rejected for Email-only plan
    wp_rej = await client.put(
        f"/api/v1/orders/{oid}/wizard/wordpress",
        headers=h1,
        json={
            "site_title": "Test",
            "business_name": "Test SAC",
            "business_category": "otros",
            "template_slug": "astra-negocio",
            "contact_email": "test@ejemplo.pe",
            "wp_admin_user": "gestor_test",
            "wp_admin_password": "StrongPassword2026",
        },
    )
    assert wp_rej.status_code == 400

    # Save email & confirm directly
    await client.put(
        f"/api/v1/orders/{oid}/wizard/email",
        headers=h1,
        json={
            "mailboxes": [
                {"local_part": "contacto", "quota_mb": 1024, "password": "CorreoPassword2026"}
            ],
            "aliases": [],
        },
    )
    conf = await client.post(
        f"/api/v1/orders/{oid}/wizard/confirm",
        headers=h1,
        json={"confirm_installation": True},
    )
    assert conf.status_code == 200
    assert conf.json()["order_status"] == "PROVISIONING"


@pytest.mark.asyncio
@pytest.mark.parametrize("broker_down", [False, True])
async def test_wizard_confirm_publishes_provisioning_job(
    client: AsyncClient,
    db_session: AsyncSession,
    enqueued_jobs: list[str],
    monkeypatch,
    broker_down: bool,
) -> None:
    if broker_down:

        def _fail(_job_id: str) -> None:
            raise ConnectionError("broker caído")

        monkeypatch.setattr("app.modules.provisioning.queue._publish", _fail)

    c1 = await register_customer(client, "wiz-queue@ejemplo.pe")
    h1 = {"Authorization": f"Bearer {c1['access_token']}"}
    order = await _create_paid_order(client, h1, "taller-cola", plan_code="GON_CORREO")
    await client.put(
        f"/api/v1/orders/{order['id']}/wizard/email",
        headers=h1,
        json={
            "mailboxes": [
                {"local_part": "contacto", "quota_mb": 1024, "password": "CorreoPassword2026"}
            ],
            "aliases": [],
        },
    )
    conf = await client.post(
        f"/api/v1/orders/{order['id']}/wizard/confirm",
        headers=h1,
        json={"confirm_installation": True},
    )

    assert conf.status_code == 200, conf.text
    job_id = conf.json()["provisioning_job_id"]
    assert enqueued_jobs == ([] if broker_down else [job_id])
    job = (
        await db_session.execute(select(ProvisioningJob).where(ProvisioningJob.id == UUID(job_id)))
    ).scalar_one()
    assert job.celery_task_id == (None if broker_down else f"task-{job_id}")
