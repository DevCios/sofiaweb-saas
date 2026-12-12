from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.modules.branding.router import router as branding_router

from app.core.config import settings
from app.core.rate_limit import SecurityAndRateLimitMiddleware
from app.modules.auth.router import router as auth_router
from app.modules.customers.router import router as customers_router
from app.modules.domains.router import router as domains_router
from app.modules.email.router import router as email_router
from app.modules.operations.router import router as operations_router
from app.modules.orders.router import router as orders_router
from app.modules.payments.router import router as payments_router
from app.modules.plans.router import router as plans_router
from app.modules.provisioning.router import router as provisioning_router
from app.modules.site_domains.router import router as site_domains_router
from app.modules.subdomains.router import router as subdomains_router
from app.modules.wizard.router import router as wizard_router
from app.modules.wordpress_releases.router import router as wordpress_releases_router


def create_app() -> FastAPI:
    app = FastAPI(
        title="GON.PE API",
        version="0.1.0",
        description="Plataforma SaaS de subdominios gon.pe, hosting WordPress y correo empresarial.",
        docs_url="/api/docs" if settings.APP_ENV != "production" else None,
        redoc_url="/api/redoc" if settings.APP_ENV != "production" else None,
    )

    app.add_middleware(SecurityAndRateLimitMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Requested-With", "Idempotency-Key"],
    )

    @app.get("/health", tags=["Sistema"])
    async def health() -> dict[str, str]:
        return {
            "status": "ok",
            "service": settings.APP_NAME,
            "base_domain": settings.BASE_DOMAIN,
            "env": settings.APP_ENV,
        }

    prefix = settings.API_V1_PREFIX
    app.include_router(auth_router, prefix=prefix)
    app.include_router(branding_router, prefix=prefix)
    app.include_router(customers_router, prefix=prefix)
    app.include_router(plans_router, prefix=prefix)
    app.include_router(subdomains_router, prefix=prefix)
    app.include_router(domains_router, prefix=prefix)
    app.include_router(site_domains_router, prefix=prefix)
    app.include_router(orders_router, prefix=prefix)
    app.include_router(payments_router, prefix=prefix)
    app.include_router(wizard_router, prefix=prefix)
    app.include_router(provisioning_router, prefix=prefix)
    app.include_router(email_router, prefix=prefix)
    app.include_router(operations_router, prefix=prefix)
    app.include_router(wordpress_releases_router, prefix=prefix)

    return app


app = create_app()
