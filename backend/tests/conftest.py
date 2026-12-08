from collections.abc import AsyncGenerator

from httpx import ASGITransport, AsyncClient
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.enums import UserRole
from app.core.rate_limit import rate_limiter
from app.core.security import create_access_token, hash_password
from app.db.base import Base
from app.db.seed import seed_database
from app.db.session import get_db
from app.main import app
from app.models.user import User


@pytest.fixture(autouse=True)
def enqueued_jobs(monkeypatch) -> list[str]:
    """Replaces the Celery publish so tests never need a Redis broker."""
    published: list[str] = []

    def _fake_publish(job_id: str) -> str:
        published.append(job_id)
        return f"task-{job_id}"

    monkeypatch.setattr("app.modules.provisioning.queue._publish", _fake_publish)
    monkeypatch.setattr(settings, "CELERY_AUTO_DISPATCH", True)
    return published


@pytest.fixture(autouse=True)
def mock_turnstile(monkeypatch) -> None:
    """Bypasses external Cloudflare Turnstile HTTP verification in automated tests."""
    async def _ok(_token: str) -> None:
        return None

    monkeypatch.setattr("app.modules.auth.router.verify_turnstile_token", _ok)


@pytest_asyncio.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    async with session_factory() as session:
        await seed_database(session)
        yield session

    await engine.dispose()


@pytest_asyncio.fixture
async def client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    rate_limiter.clear()

    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def admin_headers(db_session: AsyncSession) -> dict[str, str]:
    admin = User(
        email="ops-admin@gon.pe",
        password_hash=hash_password("SuperSecureAdmin123!"),
        full_name="Admin Operaciones",
        role=UserRole.ADMIN,
        is_active=True,
    )
    db_session.add(admin)
    await db_session.commit()
    token = create_access_token(admin.id, admin.role.value)
    return {"Authorization": f"Bearer {token}"}


async def register_customer(
    client: AsyncClient,
    email: str,
    password: str = "ClaveSegura123!",
    full_name: str = "Cliente Prueba",
) -> dict:
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": password,
            "full_name": full_name,
            "business_name": "Mi Negocio SAC",
            "turnstile_token": "test-turnstile-token",
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()
