"""Hardened declarative WP-CLI Runner for VPS 2 (GON.PE Data Plane).

Security invariants:
- Listens strictly on WireGuard IP (10.50.0.2:8450), never on 0.0.0.0.
- Authenticated via constant-time Bearer token (WP_RUNNER_API_TOKEN).
- NEVER invokes shell=True; executes strictly parameterized argv lists via `sudo -u <system_user> -- wp ...`.
- Strictly validates domain (*.gon.pe), system_user, DB identifiers, and allowlisted WordPress themes.
"""

import hmac
import os
import re
import subprocess
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, status
import httpx
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

ALLOWED_WP_THEMES: set[str] = {"astra", "kadence", "generatepress", "blocksy"}
DOMAIN_REGEX = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,61}[a-z0-9])?\.gon\.pe$")
SYSUSER_REGEX = re.compile(r"^[a-z][a-z0-9_]{2,31}$")
DB_IDENT_REGEX = re.compile(r"^[a-zA-Z0-9_]{3,64}$")
WP_ADMIN_REGEX = re.compile(r"^[a-z][a-z0-9_]{3,31}$")
LOCALE_REGEX = re.compile(r"^[a-z]{2}_[A-Z]{2}$")
TIMEZONE_REGEX = re.compile(r"^[A-Za-z_]+/[A-Za-z_]+$")

app = FastAPI(title="GON.PE VPS2 WP-CLI Runner", docs_url=None, redoc_url=None)


def verify_bearer_token(authorization: str | None = Header(default=None)) -> None:
    expected = os.environ.get("WP_RUNNER_API_TOKEN", "").strip()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WP_RUNNER_API_TOKEN no configurado.",
        )
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="No autorizado.")
    provided = authorization[7:].strip()
    if not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token inválido.")


class WpInstallRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain_name: str
    system_user: str
    db_name: str
    db_user: str
    db_password: str = Field(min_length=8, max_length=128)
    site_url: str = Field(min_length=10, max_length=255)
    site_title: str = Field(min_length=2, max_length=120)
    admin_user: str
    admin_password: str = Field(min_length=10, max_length=128)
    admin_email: EmailStr
    locale: str = "es_PE"

    @field_validator("domain_name")
    @classmethod
    def check_domain(cls, v: str) -> str:
        val = v.strip().lower()
        if not DOMAIN_REGEX.match(val):
            raise ValueError("Dominio fuera de *.gon.pe o inválido.")
        return val

    @field_validator("system_user")
    @classmethod
    def check_sysuser(cls, v: str) -> str:
        if not SYSUSER_REGEX.match(v):
            raise ValueError("Usuario Linux inválido.")
        return v

    @field_validator("db_name", "db_user")
    @classmethod
    def check_db_ident(cls, v: str) -> str:
        if not DB_IDENT_REGEX.match(v):
            raise ValueError("Identificador de BD inválido.")
        return v

    @field_validator("admin_user")
    @classmethod
    def check_admin_user(cls, v: str) -> str:
        if not WP_ADMIN_REGEX.match(v) or v in {"root", "admin", "administrator"}:
            raise ValueError("Usuario administrador WordPress no permitido.")
        return v

    @field_validator("locale")
    @classmethod
    def check_locale(cls, v: str) -> str:
        if not LOCALE_REGEX.match(v):
            raise ValueError("Locale inválido.")
        return v


class SmtpConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str = Field(min_length=3, max_length=120)
    port: int = Field(ge=25, le=65535)
    encryption: str = Field(pattern=r"^(tls|ssl)$")
    username: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=8, max_length=128)


class WpConfigureRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain_name: str
    system_user: str
    theme: str
    timezone: str = "America/Lima"
    permalink_structure: str = "/%postname%/"
    business_name: str = Field(min_length=2, max_length=160)
    blogdescription: str = Field(default="", max_length=500)
    smtp: SmtpConfig | None = None

    @field_validator("domain_name")
    @classmethod
    def check_domain(cls, v: str) -> str:
        val = v.strip().lower()
        if not DOMAIN_REGEX.match(val):
            raise ValueError("Dominio inválido.")
        return val

    @field_validator("system_user")
    @classmethod
    def check_sysuser(cls, v: str) -> str:
        if not SYSUSER_REGEX.match(v):
            raise ValueError("Usuario Linux inválido.")
        return v

    @field_validator("theme")
    @classmethod
    def check_theme(cls, v: str) -> str:
        val = v.strip().lower()
        if val not in ALLOWED_WP_THEMES:
            raise ValueError(f"Tema '{val}' no está en el catálogo autorizado.")
        return val

    @field_validator("timezone")
    @classmethod
    def check_tz(cls, v: str) -> str:
        if not TIMEZONE_REGEX.match(v):
            raise ValueError("Zona horaria inválida.")
        return v


class WpVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain_name: str
    expected_https: bool = True

    @field_validator("domain_name")
    @classmethod
    def check_domain(cls, v: str) -> str:
        val = v.strip().lower()
        if not DOMAIN_REGEX.match(val):
            raise ValueError("Dominio inválido.")
        return val


def run_wp_cli(system_user: str, domain_name: str, wp_args: list[str]) -> str:
    """Executes WP-CLI without a shell under the site's isolated Linux user."""
    docroot = f"/home/{domain_name}/public_html"
    cmd = [
        "sudo",
        "-u",
        system_user,
        "--",
        "wp",
        f"--path={docroot}",
        "--no-color",
        *wp_args,
    ]
    proc = subprocess.run(
        cmd,
        shell=False,
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    if proc.returncode != 0:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"WP-CLI falló ({wp_args[:2]}): {proc.stderr.strip()[:250]}",
        )
    return proc.stdout.strip()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "gonpe-wp-runner"}


@app.post("/wp/install", dependencies=[Depends(verify_bearer_token)])
def wp_install(payload: WpInstallRequest) -> dict[str, Any]:
    run_wp_cli(
        payload.system_user,
        payload.domain_name,
        ["core", "download", f"--locale={payload.locale}", "--skip-content", "--force"],
    )
    run_wp_cli(
        payload.system_user,
        payload.domain_name,
        [
            "config",
            "create",
            f"--dbname={payload.db_name}",
            f"--dbuser={payload.db_user}",
            f"--dbpass={payload.db_password}",
            "--dbhost=localhost",
            "--force",
        ],
    )
    run_wp_cli(
        payload.system_user,
        payload.domain_name,
        [
            "core",
            "install",
            f"--url=https://{payload.domain_name}",
            f"--title={payload.site_title}",
            f"--admin_user={payload.admin_user}",
            f"--admin_password={payload.admin_password}",
            f"--admin_email={payload.admin_email}",
            "--skip-email",
        ],
    )
    return {"ok": True, "domain": payload.domain_name}


@app.post("/wp/configure", dependencies=[Depends(verify_bearer_token)])
def wp_configure(payload: WpConfigureRequest) -> dict[str, Any]:
    run_wp_cli(
        payload.system_user,
        payload.domain_name,
        ["option", "update", "timezone_string", payload.timezone],
    )
    run_wp_cli(
        payload.system_user,
        payload.domain_name,
        ["option", "update", "blogdescription", payload.blogdescription],
    )
    run_wp_cli(
        payload.system_user,
        payload.domain_name,
        ["rewrite", "structure", payload.permalink_structure, "--hard"],
    )
    run_wp_cli(
        payload.system_user,
        payload.domain_name,
        ["theme", "install", payload.theme, "--activate"],
    )
    if payload.smtp:
        run_wp_cli(
            payload.system_user,
            payload.domain_name,
            ["option", "update", "gonpe_smtp_host", payload.smtp.host],
        )
        run_wp_cli(
            payload.system_user,
            payload.domain_name,
            ["option", "update", "gonpe_smtp_port", str(payload.smtp.port)],
        )
        run_wp_cli(
            payload.system_user,
            payload.domain_name,
            ["option", "update", "gonpe_smtp_user", payload.smtp.username],
        )
    return {"ok": True, "theme": payload.theme}


@app.post("/wp/verify", dependencies=[Depends(verify_bearer_token)])
async def wp_verify(payload: WpVerifyRequest) -> dict[str, Any]:
    scheme = "https" if payload.expected_https else "http"
    url = f"{scheme}://{payload.domain_name}/"
    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            resp = await client.get(url)
            ok = resp.status_code == 200
            return {
                "ok": ok,
                "http_status": resp.status_code,
                "detail": "OK" if ok else f"HTTP {resp.status_code}",
            }
    except Exception as exc:
        return {"ok": False, "http_status": 0, "detail": str(exc)[:200]}
