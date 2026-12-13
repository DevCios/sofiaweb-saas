from pydantic import ValidationError
import pytest

from app.core.config import Settings

STRONG = "x7Qm2pLd9Rk4Tn8Vb3Hs6Wj1Yc5Za0Fe"


@pytest.mark.parametrize(
    ("jwt_key", "wizard_key"),
    [
        ("dev-only-change-in-production-at-least-32-bytes-key", STRONG),
        ("CHANGE_ME_AT_LEAST_32_CHARS_RANDOM_SECRET", STRONG),
        (STRONG, ""),
        (STRONG, "CHANGE_ME_FERNET_OR_32_BYTES_KEY"),
    ],
)
def test_production_rejects_missing_or_example_secrets(jwt_key: str, wizard_key: str) -> None:
    with pytest.raises(ValidationError):
        Settings(APP_ENV="Production", JWT_SECRET_KEY=jwt_key, WIZARD_ENCRYPTION_KEY=wizard_key)


def test_production_accepts_real_secrets() -> None:
    cfg = Settings(
        APP_ENV="production",
        JWT_SECRET_KEY=STRONG,
        WIZARD_ENCRYPTION_KEY=STRONG,
        TURNSTILE_SECRET_KEY=STRONG,
    )
    assert cfg.APP_ENV == "production"


def test_smtp_username_fallback_populates_smtp_user() -> None:
    cfg = Settings(SMTP_USER="", SMTP_USERNAME="no-reply@gon.pe")
    assert cfg.SMTP_USER == "no-reply@gon.pe"
