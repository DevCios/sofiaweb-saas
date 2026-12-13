from functools import lru_cache
from typing import List

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_ENV: str = "development"
    APP_NAME: str = "GON.PE"
    BASE_DOMAIN: str = "gon.pe"
    PUBLIC_APP_URL: str = "https://gon.pe"
    API_V1_PREFIX: str = "/api/v1"
    CORS_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000"
    BRANDING_STORAGE_PATH: str = "./var/branding"

    # Transactional SMTP (e.g. mail.gon.pe:587 STARTTLS)
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = "no-reply@gon.pe"
    SMTP_FROM_NAME: str = "GON.PE"
    SMTP_USE_TLS: bool = True
    PASSWORD_RESET_EXPIRE_MINUTES: int = 30

    # Production uses PostgreSQL (postgresql+asyncpg://...).
    # Local dev defaults to async SQLite so Phase 1 can run without Docker if needed.
    DATABASE_URL: str = "sqlite+aiosqlite:///./gonpe_dev.db"
    REDIS_URL: str = "redis://localhost:6379/0"

    JWT_SECRET_KEY: str = "dev-only-change-in-production-at-least-32-bytes-key"
    WIZARD_ENCRYPTION_KEY: str = ""
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # Dedicated, per-node credentials for long-running heartbeat agents.
    HEARTBEAT_TOKEN_VPS1: str = ""
    HEARTBEAT_TOKEN_VPS2: str = ""

    SUBDOMAIN_RESERVATION_TTL_MINUTES: int = 30
    ORDER_EXPIRES_MINUTES: int = 1440  # 24h aligned with PAY SOFIA default

    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_AUTH_PER_MINUTE: int = 30
    RATE_LIMIT_SUBDOMAIN_PER_MINUTE: int = 60
    RATE_LIMIT_DOMAIN_PER_MINUTE: int = 20

    # Domain sales through Namecheap. Sales stay disabled until the USD->PEN
    # rate is set (PEN charged = sale price in USD x rate).
    DOMAIN_USD_TO_PEN_RATE: str = ""
    # TLDs offered; avoid ones that need Namecheap "extended attributes"
    # (.us, .eu, .ca, .uk, .au, .es, .de, .fr...).
    DOMAIN_ALLOWED_TLDS: str = "com,net,org,info,store,online,site"
    DOMAIN_MAX_REGISTRATION_ATTEMPTS: int = 5

    TURNSTILE_SECRET_KEY: str = ""
    TURNSTILE_EXPECTED_ACTION: str = "register"
    TURNSTILE_EXPECTED_HOSTNAME: str = ""

    # Set true in production VPS 1 so confirming the wizard dispatches Celery immediately
    CELERY_AUTO_DISPATCH: bool = False

    @property
    def domain_allowed_tlds(self) -> set[str]:
        return {t.strip().lower().lstrip(".") for t in self.DOMAIN_ALLOWED_TLDS.split(",") if t.strip()}

    @property
    def cors_origins_list(self) -> List[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    @field_validator("BASE_DOMAIN")
    @classmethod
    def normalize_base_domain(cls, v: str) -> str:
        return v.strip().lower().strip(".")

    @field_validator("APP_ENV")
    @classmethod
    def normalize_app_env(cls, v: str) -> str:
        return v.strip().lower()

    @model_validator(mode="after")
    def require_real_secrets_in_production(self) -> "Settings":
        if not self.SMTP_USER.strip() and self.SMTP_USERNAME.strip():
            self.SMTP_USER = self.SMTP_USERNAME.strip()
        if self.APP_ENV != "production":
            return self
        weak: list[str] = []
        jwt_key = self.JWT_SECRET_KEY.strip()
        if len(jwt_key) < 32 or jwt_key.startswith(("CHANGE_ME", "dev-only")):
            weak.append("JWT_SECRET_KEY")
        wizard_key = self.WIZARD_ENCRYPTION_KEY.strip()
        if len(wizard_key) < 32 or wizard_key.startswith("CHANGE_ME"):
            weak.append("WIZARD_ENCRYPTION_KEY")
        turnstile_key = self.TURNSTILE_SECRET_KEY.strip()
        if not turnstile_key or turnstile_key.startswith("CHANGE_ME"):
            weak.append("TURNSTILE_SECRET_KEY")
        if weak:
            raise ValueError(
                f"Secretos ausentes o de ejemplo en producción: {', '.join(weak)}."
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
