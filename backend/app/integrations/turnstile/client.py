from uuid import uuid4

import httpx

from app.core.config import settings

SITEVERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"


class TurnstileRejected(Exception):
    """The submitted Turnstile token is invalid or does not match this action."""


class TurnstileUnavailable(Exception):
    """Turnstile could not be reached or is not configured."""


async def verify_turnstile_token(token: str) -> None:
    secret = settings.TURNSTILE_SECRET_KEY.strip()
    if not secret:
        raise TurnstileUnavailable("Turnstile secret is not configured")

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.post(
                SITEVERIFY_URL,
                json={
                    "secret": secret,
                    "response": token,
                    "idempotency_key": str(uuid4()),
                },
            )
            response.raise_for_status()
            result = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise TurnstileUnavailable("Turnstile validation request failed") from exc

    if not isinstance(result, dict) or not result.get("success"):
        raise TurnstileRejected("Turnstile rejected the token")

    expected_action = settings.TURNSTILE_EXPECTED_ACTION.strip()
    if expected_action and result.get("action") != expected_action:
        raise TurnstileRejected("Turnstile action does not match")

    expected_hostname = settings.TURNSTILE_EXPECTED_HOSTNAME.strip().lower()
    if expected_hostname and str(result.get("hostname", "")).lower() != expected_hostname:
        raise TurnstileRejected("Turnstile hostname does not match")
