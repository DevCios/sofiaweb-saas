"""Hardened declarative WP-CLI Runner for VPS 2 (GON.PE Data Plane).

Security invariants:
- Listens strictly on WireGuard IP (10.50.0.2:8450), never on 0.0.0.0.
- Authenticated via constant-time Bearer token (WP_RUNNER_API_TOKEN).
- NEVER invokes shell=True; executes strictly parameterized argv lists via `sudo -u <system_user> -- wp ...`.
- Strictly validates domain (*.gon.pe), system_user, DB identifiers, versions, channels, and slugs.
- Supports ADR-009: shared read-only WordPress Core & Base Plugins with writable per-tenant `wp-content/plugins/`
  so customers can still install, update, and remove their own plugins freely.
"""

import hmac
import io
import json
import os
from pathlib import Path, PurePosixPath
try:
    import pwd
except ImportError:  # Windows test host
    pwd = None  # type: ignore[assignment]
import re
import shutil
import subprocess
import tempfile
import uuid
from typing import Any, Literal
import zipfile

from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile, status
import httpx
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

ALLOWED_WP_THEMES: set[str] = {"astra", "kadence", "generatepress", "blocksy"}
DOMAIN_REGEX = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,61}[a-z0-9])?\.gon\.pe$")
SYSUSER_REGEX = re.compile(r"^[a-z][a-z0-9_]{2,31}$")
DB_IDENT_REGEX = re.compile(r"^[a-zA-Z0-9_]{3,64}$")
WP_ADMIN_REGEX = re.compile(r"^[a-z][a-z0-9_]{3,31}$")
LOCALE_REGEX = re.compile(r"^[a-z]{2}_[A-Z]{2}$")
TIMEZONE_REGEX = re.compile(r"^[A-Za-z_]+/[A-Za-z_]+$")
VERSION_REGEX = re.compile(r"^[0-9]+\.[0-9]+(?:\.[0-9]+)?(?:-[a-zA-Z0-9._-]+)?$")
PLUGIN_SLUG_REGEX = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")

MAX_PLUGIN_BYTES = 200 * 1024 * 1024
MAX_STATIC_ARCHIVE_BYTES = 25 * 1024 * 1024
MAX_STATIC_EXPANDED_BYTES = 100 * 1024 * 1024
MAX_STATIC_FILES = 2000
STATIC_FORBIDDEN_SUFFIXES = {".php", ".php3", ".php4", ".php5", ".php7", ".php8", ".phtml", ".phar", ".phps", ".cgi", ".fcgi", ".pl", ".py", ".sh", ".rb", ".jsp", ".jspx", ".asp", ".aspx", ".shtml", ".htaccess", ".user.ini"}
SHARED_CORE_SKIP_ENTRIES: set[str] = {"wp-content", "wp-config.php", "wp-config-sample.php"}

app = FastAPI(title="GON.PE VPS2 WP-CLI Runner", docs_url=None, redoc_url=None)


def get_releases_root() -> Path:
    return Path(os.environ.get("WP_RELEASES_BASE_DIR", "/opt/gonpe/wp-releases"))


def get_sites_root() -> Path:
    return Path(os.environ.get("WP_SITES_BASE_DIR", "/home"))


def get_static_staging_root() -> Path:
    return Path(os.environ.get("STATIC_SITE_STAGING_DIR", "/opt/gonpe/static-staging"))


def _validate_static_archive(content: bytes) -> tuple[int, int]:
    if not content or len(content) > MAX_STATIC_ARCHIVE_BYTES:
        raise HTTPException(status_code=413, detail="ZIP vacío o supera 25 MB.")
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            infos = archive.infolist()
            files = [item for item in infos if not item.is_dir()]
            expanded = sum(item.file_size for item in files)
            if not files or len(files) > MAX_STATIC_FILES or expanded > MAX_STATIC_EXPANDED_BYTES:
                raise HTTPException(status_code=422, detail="El ZIP excede los límites de archivos o espacio.")
            has_index = False
            for item in files:
                path = PurePosixPath(item.filename)
                mode = item.external_attr >> 16
                if path.is_absolute() or ".." in path.parts or "\\" in item.filename or any(p.startswith(".") for p in path.parts):
                    raise HTTPException(status_code=422, detail="El ZIP contiene rutas no permitidas.")
                if mode and (mode & 0o170000) == 0o120000:
                    raise HTTPException(status_code=422, detail="No se permiten enlaces simbólicos en el ZIP.")
                if path.suffix.lower() in STATIC_FORBIDDEN_SUFFIXES:
                    raise HTTPException(status_code=422, detail="El ZIP contiene archivos ejecutables no permitidos.")
                if path.as_posix().lower() == "index.html":
                    has_index = True
                if item.file_size and item.compress_size == 0:
                    raise HTTPException(status_code=422, detail="El ZIP contiene una entrada inválida.")
                if item.compress_size and item.file_size / item.compress_size > 100:
                    raise HTTPException(status_code=422, detail="El ZIP contiene una entrada con compresión excesiva.")
            if not has_index:
                raise HTTPException(status_code=422, detail="El ZIP debe incluir index.html en la raíz.")
            return len(files), expanded
    except zipfile.BadZipFile as exc:
        raise HTTPException(status_code=422, detail="El archivo no es un ZIP válido.") from exc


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


def _atomic_symlink(target: Path, link_path: Path) -> None:
    """Atomically creates or replaces a symlink pointing to target."""
    link_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_link = link_path.parent / f".{link_path.name}.tmp.{os.getpid()}"
    if tmp_link.exists() or tmp_link.is_symlink():
        tmp_link.unlink()
    os.symlink(str(target), str(tmp_link))
    os.replace(str(tmp_link), str(link_path))


def _hardlink_or_copy(source: str, destination: str) -> str:
    """Materialize a regular tenant path while sharing immutable file inodes when possible."""
    try:
        os.link(source, destination, follow_symlinks=True)
    except OSError:
        shutil.copy2(source, destination, follow_symlinks=True)
    return destination


def _replace_with_tenant_core_entry(source: Path, destination: Path) -> None:
    """Expose a shared core entry at a real tenant path (PHP resolves symlinks in __FILE__)."""
    temp_parent = Path(tempfile.mkdtemp(prefix=".gonpe-core-", dir=str(destination.parent)))
    staged = temp_parent / destination.name
    backup = temp_parent / "previous"
    moved_old = False
    try:
        if source.is_dir():
            shutil.copytree(source, staged, copy_function=_hardlink_or_copy)
        else:
            _hardlink_or_copy(str(source), str(staged))

        if destination.is_symlink() or destination.is_file():
            os.replace(destination, backup)
            moved_old = True
        elif destination.is_dir():
            os.replace(destination, backup)
            moved_old = True

        try:
            os.replace(staged, destination)
        except Exception:
            if moved_old:
                os.replace(backup, destination)
                moved_old = False
            raise

        if moved_old:
            if backup.is_symlink() or backup.is_file():
                backup.unlink()
            elif backup.is_dir():
                shutil.rmtree(backup)
    finally:
        if temp_parent.exists():
            shutil.rmtree(temp_parent)


def _update_managed_plugins_manifest(slug: str, channel: str, version: str) -> None:
    root = get_releases_root()
    root.mkdir(parents=True, exist_ok=True)
    manifest_path = root / "managed-plugins.json"
    data: dict[str, Any] = {"plugins": {}}
    if manifest_path.exists():
        try:
            loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("plugins"), dict):
                data = loaded
        except json.JSONDecodeError:
            data = {"plugins": {}}

    entry = data["plugins"].setdefault(slug, {})
    entry[channel] = version

    fd, tmp_name = tempfile.mkstemp(dir=str(root), prefix=".managed-plugins.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, sort_keys=True)
        os.replace(tmp_name, str(manifest_path))
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def _link_tenant_shared_layout(
    *,
    domain_name: str,
    channel: str,
    base_plugins: list[str],
    link_core: bool = True,
    tenant_releases_root: Path | None = None,
) -> dict[str, Any]:
    """Materializes the shared core at tenant paths and links read-only shared plugins.

    Preserves tenant-owned `wp-config.php`, `wp-content/uploads`, and any customer-installed
    plugins inside `wp-content/plugins/`.
    """
    releases = get_releases_root()
    link_releases = tenant_releases_root or releases
    docroot = get_sites_root() / domain_name / "public_html"
    site_stat = (get_sites_root() / domain_name).stat()
    docroot.mkdir(mode=0o755, parents=True, exist_ok=True)
    os.chown(docroot, site_stat.st_uid, site_stat.st_gid)
    docroot.chmod(0o755)

    linked_core = False
    materialized_core_entries = 0
    core_channel_link = releases / "core" / "channels" / channel
    if link_core and not core_channel_link.is_dir():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"El canal compartido de WordPress no está instalado: {channel}.",
        )
    if link_core:
        for entry in core_channel_link.iterdir():
            if entry.name in SHARED_CORE_SKIP_ENTRIES:
                continue
            dest = docroot / entry.name
            _replace_with_tenant_core_entry(entry, dest)
            materialized_core_entries += 1
        if materialized_core_entries == 0 or not (docroot / "wp-load.php").is_file():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"El canal WordPress {channel} está vacío o incompleto (wp-load.php ausente).",
            )
        linked_core = True

    wp_content = docroot / "wp-content"
    writable_dirs = (
        wp_content,
        wp_content / "uploads",
        wp_content / "themes",
        wp_content / "plugins",
        wp_content / "upgrade",
    )
    for writable_dir in writable_dirs:
        if writable_dir.is_symlink():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Se rechazó un directorio WordPress enlazado inesperadamente: {writable_dir.name}.",
            )
        writable_dir.mkdir(mode=0o755, parents=True, exist_ok=True)
        if not writable_dir.is_dir():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"La ruta WordPress esperada no es un directorio: {writable_dir.name}.",
            )
        os.chown(writable_dir, site_stat.st_uid, site_stat.st_gid)
        writable_dir.chmod(0o755)
    plugins_dir = wp_content / "plugins"

    mu_channel = releases / "mu-plugins" / "channels" / channel
    linked_mu = False
    if mu_channel.exists():
        mu_dest = wp_content / "mu-plugins"
        if mu_dest.is_symlink() or not mu_dest.exists():
            _atomic_symlink(link_releases / "mu-plugins" / "channels" / channel, mu_dest)
            linked_mu = True

    linked_plugins: list[str] = []
    for slug in base_plugins:
        plugin_channel = releases / "plugins" / slug / "channels" / channel
        if not plugin_channel.exists():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"El plugin base {slug} no está instalado en el canal {channel}.",
            )
        dest = plugins_dir / slug
        link_target = link_releases / "plugins" / slug / "channels" / channel
        # Only create or update if not already a customer-owned non-symlink directory
        if dest.is_symlink():
            try:
                current_raw = os.readlink(dest)
            except OSError:
                current_raw = None
            if current_raw != str(link_target):
                _atomic_symlink(link_target, dest)
            linked_plugins.append(slug)
        elif not dest.exists():
            _atomic_symlink(link_target, dest)
            linked_plugins.append(slug)

    return {
        "linked_core": linked_core,
        "materialized_core_entries": materialized_core_entries,
        "linked_mu_plugins": linked_mu,
        "linked_base_plugins": linked_plugins,
    }


def _link_tenant_shared_layout_as_root(
    *,
    domain_name: str,
    channel: str,
    base_plugins: list[str],
) -> dict[str, Any]:
    """Run the validated shared-layout operation through its narrow root helper."""
    helper = "/usr/local/bin/gonpe-wp-shared-layout"
    proc = subprocess.run(
        ["sudo", "-n", "--", helper, domain_name, channel, *base_plugins],
        shell=False,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if proc.returncode != 0:
        helper_lines = [line.strip() for line in proc.stderr.splitlines() if line.strip()]
        helper_error = helper_lines[-1] if helper_lines else "el helper terminó sin explicar el error"
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"No se pudo enlazar el layout compartido: {helper_error[:450]}",
        )
    try:
        result = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="El helper de layout compartido devolvió una respuesta inválida.",
        ) from exc
    if not isinstance(result, dict):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="El helper de layout compartido devolvió una respuesta inválida.",
        )
    return result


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
    locale: str = "es_MX"
    use_shared_core: bool = True
    release_channel: Literal["canary", "stable"] = "stable"
    base_plugins: list[str] = Field(default_factory=list, max_length=30)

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

    @field_validator("base_plugins")
    @classmethod
    def check_base_plugins(cls, v: list[str]) -> list[str]:
        cleaned: list[str] = []
        for slug in v:
            s = slug.strip().lower()
            if not PLUGIN_SLUG_REGEX.match(s):
                raise ValueError(f"Slug de plugin inválido: '{slug}'.")
            cleaned.append(s)
        return cleaned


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
    system_user: str
    expected_https: bool = True
    check_wp_db: bool = True

    @field_validator("domain_name")
    @classmethod
    def check_domain(cls, v: str) -> str:
        val = v.strip().lower()
        if not DOMAIN_REGEX.match(val):
            raise ValueError("Dominio inválido.")
        return val

    @field_validator("system_user")
    @classmethod
    def check_system_user(cls, v: str) -> str:
        if not SYSUSER_REGEX.fullmatch(v):
            raise ValueError("Usuario Linux inválido.")
        return v


class CoreStageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str
    locale: str = "es_MX"

    @field_validator("version")
    @classmethod
    def check_version(cls, v: str) -> str:
        val = v.strip()
        if not VERSION_REGEX.match(val):
            raise ValueError("Versión de WordPress Core inválida.")
        return val

    @field_validator("locale")
    @classmethod
    def check_locale(cls, v: str) -> str:
        if not LOCALE_REGEX.match(v):
            raise ValueError("Locale inválido.")
        return v


class CorePromoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str
    channel: Literal["canary", "stable"]

    @field_validator("version")
    @classmethod
    def check_version(cls, v: str) -> str:
        val = v.strip()
        if not VERSION_REGEX.match(val):
            raise ValueError("Versión de WordPress Core inválida.")
        return val


class PluginStageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str
    version: str

    @field_validator("slug")
    @classmethod
    def check_slug(cls, v: str) -> str:
        val = v.strip().lower()
        if not PLUGIN_SLUG_REGEX.match(val):
            raise ValueError("Slug de plugin inválido.")
        return val

    @field_validator("version")
    @classmethod
    def check_version(cls, v: str) -> str:
        val = v.strip()
        if not VERSION_REGEX.match(val):
            raise ValueError("Versión de plugin inválida.")
        return val


class PluginPromoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str
    version: str
    channel: Literal["canary", "stable"]

    @field_validator("slug")
    @classmethod
    def check_slug(cls, v: str) -> str:
        val = v.strip().lower()
        if not PLUGIN_SLUG_REGEX.match(val):
            raise ValueError("Slug de plugin inválido.")
        return val

    @field_validator("version")
    @classmethod
    def check_version(cls, v: str) -> str:
        val = v.strip()
        if not VERSION_REGEX.match(val):
            raise ValueError("Versión de plugin inválida.")
        return val


class TenantSyncRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain_name: str
    system_user: str
    channel: Literal["canary", "stable"]
    base_plugins: list[str] = Field(default_factory=list, max_length=30)
    activate_plugins: list[str] = Field(default_factory=list, max_length=30)
    run_db_upgrade: bool = True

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

    @field_validator("base_plugins", "activate_plugins")
    @classmethod
    def check_slugs(cls, v: list[str]) -> list[str]:
        cleaned: list[str] = []
        for slug in v:
            s = slug.strip().lower()
            if not PLUGIN_SLUG_REGEX.match(s):
                raise ValueError(f"Slug de plugin inválido: '{slug}'.")
            cleaned.append(s)
        return cleaned


class TenantUpgradeDbRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain_name: str
    system_user: str
    flush_cache: bool = True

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


def resolve_tenant_linux_user(domain_name: str, requested_user: str) -> str:
    """Resolves the real Linux system user owning /home/<domain>.

    CyberPanel's `websiteOwner` panel account often differs from the actual Linux
    system user created for the virtual host. Always prefer the real non-root
    owner of /home/<domain> when available on POSIX hosts.
    """
    if pwd is None:
        return requested_user

    tenant_home = get_sites_root() / domain_name
    try:
        st = tenant_home.stat()
        owner = pwd.getpwuid(st.st_uid).pw_name
        if st.st_uid > 0 and owner != "root" and SYSUSER_REGEX.fullmatch(owner):
            return owner
    except (OSError, KeyError):
        pass

    try:
        entry = pwd.getpwnam(requested_user)
        if entry.pw_uid > 0:
            return requested_user
    except KeyError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                f"No se encontró un usuario Linux válido para {domain_name} "
                f"(solicitado: {requested_user}). Verifica que el sitio exista en CyberPanel."
            ),
        )
    return requested_user


def run_wp_cli(
    system_user: str,
    domain_name: str,
    wp_args: list[str],
    *,
    timeout_seconds: float = 180.0,
) -> str:
    """Executes WP-CLI without a shell under the site's isolated Linux user."""
    effective_user = resolve_tenant_linux_user(domain_name, system_user)
    docroot = str(get_sites_root() / domain_name / "public_html")
    cmd = [
        "sudo",
        "-u",
        effective_user,
        "--",
        "wp",
        f"--path={docroot}",
        "--no-color",
        *wp_args,
    ]
    try:
        proc = subprocess.run(
            cmd,
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=f"WP-CLI agotó el límite de {int(timeout_seconds)}s en {wp_args[:2]}.",
        ) from exc
    if proc.returncode != 0:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"WP-CLI falló ({wp_args[:2]}): {proc.stderr.strip()[:250]}",
        )
    return proc.stdout.strip()


def run_release_wp_cli(target_path: Path, wp_args: list[str]) -> str:
    """Executes WP-CLI for staging shared read-only releases (never shell=True, never --allow-root)."""
    release_user = os.environ.get("WP_RELEASE_SYSTEM_USER", "gonpe_rel").strip()
    if not SYSUSER_REGEX.match(release_user):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="WP_RELEASE_SYSTEM_USER inválido.",
        )
    cmd = [
        "sudo",
        "-u",
        release_user,
        "--",
        "wp",
        f"--path={target_path}",
        "--no-color",
        *wp_args,
    ]
    proc = subprocess.run(
        cmd,
        shell=False,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if proc.returncode != 0:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"WP-CLI release falló ({wp_args[:2]}): {proc.stderr.strip()[:250]}",
        )
    return proc.stdout.strip()


def _download_plugin_zip(slug: str, version: str) -> bytes:
    """Downloads an official release from wordpress.org (slug and version are pre-validated)."""
    url = f"https://downloads.wordpress.org/plugin/{slug}.{version}.zip"
    try:
        resp = httpx.get(url, timeout=60.0, follow_redirects=False)
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"No se pudo descargar {slug}@{version} ({type(exc).__name__}).",
        ) from exc
    if resp.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"wordpress.org respondió HTTP {resp.status_code} para {slug}@{version}.",
        )
    return resp.content


def _extract_plugin_zip(content: bytes, slug: str, target_dir: Path) -> None:
    """Extracts `<slug>/...` from the zip so that its files sit directly in target_dir."""
    invalid = HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY, detail="Paquete de plugin inválido."
    )
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=str(target_dir.parent), prefix=".stage-") as tmp:
        staging = Path(tmp) / "plugin"
        staging.mkdir()
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                if sum(i.file_size for i in archive.infolist()) > MAX_PLUGIN_BYTES:
                    raise invalid
                for info in archive.infolist():
                    parts = PurePosixPath(info.filename).parts
                    if len(parts) < 2 and info.is_dir():
                        continue
                    if len(parts) < 2 or parts[0] != slug or ".." in parts or "\\" in info.filename:
                        raise invalid
                    dest = staging.joinpath(*parts[1:])
                    if info.is_dir():
                        dest.mkdir(parents=True, exist_ok=True)
                        continue
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(archive.read(info))
        except zipfile.BadZipFile as exc:
            raise invalid from exc

        if not any(staging.iterdir()):
            raise invalid
        # Tenants need read access to the shared tree.
        for path in (staging, *staging.rglob("*")):
            path.chmod(0o755 if path.is_dir() else 0o644)
        if target_dir.is_dir():
            target_dir.rmdir()  # only reached when empty
        os.replace(staging, target_dir)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "gonpe-wp-runner"}


class StaticPublishRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order_id: str
    domain_name: str
    system_user: str

    @field_validator("order_id")
    @classmethod
    def check_order_id(cls, value: str) -> str:
        return str(uuid.UUID(value))

    @field_validator("domain_name")
    @classmethod
    def check_static_domain(cls, value: str) -> str:
        value = value.strip().lower()
        if not DOMAIN_REGEX.fullmatch(value):
            raise ValueError("Dominio inválido.")
        return value

    @field_validator("system_user")
    @classmethod
    def check_static_user(cls, value: str) -> str:
        if not SYSUSER_REGEX.fullmatch(value):
            raise ValueError("Usuario Linux inválido.")
        return value


@app.post("/static/stage/{order_id}", dependencies=[Depends(verify_bearer_token)])
async def stage_static_site(order_id: str, archive: UploadFile = File(...)) -> dict[str, Any]:
    try:
        safe_order_id = str(uuid.UUID(order_id))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Identificador de pedido inválido.") from exc
    content = await archive.read(MAX_STATIC_ARCHIVE_BYTES + 1)
    if len(content) > MAX_STATIC_ARCHIVE_BYTES:
        raise HTTPException(status_code=413, detail="El ZIP no puede superar 25 MB.")
    file_count, total_size = _validate_static_archive(content)
    root = get_static_staging_root()
    root.mkdir(parents=True, exist_ok=True)
    target = root / f"{safe_order_id}.zip"
    fd, tmp_name = tempfile.mkstemp(dir=str(root), prefix=f".{safe_order_id}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, target)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
    return {"order_id": safe_order_id, "file_count": file_count, "total_size": total_size}


@app.post("/static/publish", dependencies=[Depends(verify_bearer_token)])
def publish_static_site(payload: StaticPublishRequest) -> dict[str, Any]:
    staged = get_static_staging_root() / f"{payload.order_id}.zip"
    # A root-owned, narrowly-scoped helper extracts into the CyberPanel site's own user context.
    helper = Path(os.environ.get("STATIC_SITE_PUBLISH_HELPER", "/usr/local/bin/gonpe-static-publish"))
    effective_user = resolve_tenant_linux_user(payload.domain_name, payload.system_user)
    proc = subprocess.run(
        ["sudo", "--", str(helper), payload.order_id, payload.domain_name, effective_user],
        shell=False,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if proc.returncode != 0:
        raise HTTPException(status_code=502, detail=f"No se pudo publicar el sitio estático: {proc.stderr.strip()[:250]}")
    staged.unlink(missing_ok=True)
    return {"published": True, "domain": payload.domain_name, "detail": proc.stdout.strip()[:250]}


@app.post("/wp/install", dependencies=[Depends(verify_bearer_token)])
def wp_install(payload: WpInstallRequest) -> dict[str, Any]:
    shared_meta: dict[str, Any] = {"linked_core": False, "linked_base_plugins": []}
    if payload.use_shared_core:
        shared_meta = _link_tenant_shared_layout_as_root(
            domain_name=payload.domain_name,
            channel=payload.release_channel,
            base_plugins=payload.base_plugins,
        )

    effective_user = shared_meta.get("linux_user") or resolve_tenant_linux_user(
        payload.domain_name, payload.system_user
    )

    if not shared_meta["linked_core"]:
        run_wp_cli(
            effective_user,
            payload.domain_name,
            ["core", "download", f"--locale={payload.locale}", "--skip-content", "--force"],
        )

    extra_php = (
        "define('WP_AUTO_UPDATE_CORE', false);\n"
        "define('AUTOMATIC_UPDATER_DISABLED', true);\n"
    )
    # Never stat() /home/<domain>/public_html directly from the unprivileged gonpe-runner process:
    # CyberPanel isolates tenant home directories so direct filesystem access raises PermissionError (HTTP 500).
    # Probe existing wp-config.php strictly via WP-CLI running as the tenant's isolated Linux user.
    config_matches = False
    try:
        current_db_name = run_wp_cli(effective_user, payload.domain_name, ["config", "get", "DB_NAME"])
        current_db_user = run_wp_cli(effective_user, payload.domain_name, ["config", "get", "DB_USER"])
        current_db_host = run_wp_cli(effective_user, payload.domain_name, ["config", "get", "DB_HOST"])
        config_matches = (
            current_db_name == payload.db_name
            and current_db_user == payload.db_user
            and current_db_host == "localhost"
        )
    except HTTPException:
        config_matches = False

    if not config_matches:
        run_wp_cli(
            effective_user,
            payload.domain_name,
            [
                "config",
                "create",
                f"--dbname={payload.db_name}",
                f"--dbuser={payload.db_user}",
                f"--dbpass={payload.db_password}",
                "--dbhost=localhost",
                f"--extra-php={extra_php}",
                "--force",
            ],
        )

    # Fail here with the precise DB error before attempting the installer.
    run_wp_cli(effective_user, payload.domain_name, ["db", "check"])

    is_installed = True
    try:
        run_wp_cli(
            effective_user,
            payload.domain_name,
            ["core", "is-installed"],
            timeout_seconds=60.0,
        )
    except HTTPException:
        is_installed = False

    if not is_installed:
        run_wp_cli(
            effective_user,
            payload.domain_name,
            [
                "core",
                "install",
                f"--url={payload.site_url}",
                f"--title={payload.site_title}",
                f"--admin_user={payload.admin_user}",
                f"--admin_password={payload.admin_password}",
                f"--admin_email={payload.admin_email}",
                f"--locale={payload.locale}",
                "--skip-email",
            ],
        )
    for slug in shared_meta["linked_base_plugins"]:
        run_wp_cli(
            effective_user,
            payload.domain_name,
            ["plugin", "activate", slug],
        )

    return {
        "ok": True,
        "domain": payload.domain_name,
        "linux_user": effective_user,
        "shared_core": shared_meta["linked_core"],
        "release_channel": payload.release_channel,
        "linked_base_plugins": shared_meta["linked_base_plugins"],
    }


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
    installed_themes = set(
        run_wp_cli(payload.system_user, payload.domain_name, ["theme", "list", "--field=name"]).splitlines()
    )
    if payload.theme not in installed_themes:
        run_wp_cli(payload.system_user, payload.domain_name, ["theme", "install", payload.theme])
    run_wp_cli(payload.system_user, payload.domain_name, ["theme", "activate", payload.theme])
    if payload.smtp:
        smtp_constants = [
            ("GONPE_SMTP_HOST", payload.smtp.host),
            ("GONPE_SMTP_PORT", str(payload.smtp.port)),
            ("GONPE_SMTP_ENCRYPTION", payload.smtp.encryption),
            ("GONPE_SMTP_USER", payload.smtp.username),
            ("GONPE_SMTP_PASS", payload.smtp.password),
            ("GONPE_SMTP_FROM_NAME", payload.business_name),
        ]
        for const_name, const_val in smtp_constants:
            run_wp_cli(
                payload.system_user,
                payload.domain_name,
                ["config", "set", const_name, const_val, "--type=constant"],
            )
    return {"ok": True, "theme": payload.theme, "smtp_configured": bool(payload.smtp)}


def _verify_web_via_local_resolve(domain_name: str, expected_https: bool, url: str) -> tuple[int, str, str]:
    """Verifies the live OpenLiteSpeed vhost and real TLS cert via loopback --resolve (immune to local NXDOMAIN cache)."""
    port = 443 if expected_https else 80
    marker = "\n__GONPE_META__:"
    cmd = [
        "curl",
        "-sS",
        "-L",
        "--max-time",
        "20",
        "--resolve",
        f"{domain_name}:{port}:127.0.0.1",
        "-H",
        "Cache-Control: no-cache, no-store",
        "-H",
        "Pragma: no-cache",
        "-w",
        f"{marker}%{{http_code}} %{{url_effective}}",
        url,
    ]
    proc = subprocess.run(cmd, shell=False, capture_output=True, text=True, timeout=25, check=False)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip()[:200] or f"curl falló con código {proc.returncode}")
    if marker not in proc.stdout:
        raise RuntimeError("Respuesta inesperada al verificar vía loopback TLS.")
    body, meta = proc.stdout.rsplit(marker, 1)
    parts = meta.strip().split(" ", 1)
    http_code = int(parts[0])
    final_url = parts[1] if len(parts) > 1 else url
    return http_code, final_url, body


@app.post("/wp/verify", dependencies=[Depends(verify_bearer_token)])
async def wp_verify(payload: WpVerifyRequest) -> dict[str, Any]:
    if payload.check_wp_db:
        try:
            run_wp_cli(payload.system_user, payload.domain_name, ["db", "check"])
        except HTTPException as exc:
            detail = exc.detail if isinstance(exc.detail, str) else "No se pudo verificar MariaDB con WP-CLI."
            return {"ok": False, "http_status": 0, "detail": detail[:200]}

    scheme = "https" if payload.expected_https else "http"
    url = f"{scheme}://{payload.domain_name}/?gonpe_verify={uuid.uuid4().hex}"
    try:
        try:
            async with httpx.AsyncClient(
                timeout=20.0,
                follow_redirects=True,
                headers={"Cache-Control": "no-cache, no-store", "Pragma": "no-cache"},
            ) as client:
                resp = await client.get(url)
                http_status = resp.status_code
                final_url = httpx.URL(str(resp.url))
                body_lower = resp.text[:200_000].lower()
        except httpx.ConnectError as exc:
            if "name or service not known" not in str(exc).lower() and "temporary failure in name resolution" not in str(exc).lower():
                raise
            http_status, final_url_str, body = _verify_web_via_local_resolve(
                payload.domain_name, payload.expected_https, url
            )
            final_url = httpx.URL(final_url_str)
            body_lower = body[:200_000].lower()

        setup_config = final_url.path.rstrip("/").endswith("/wp-admin/setup-config.php")
        wrong_host = (final_url.host or "").lower() != payload.domain_name
        wrong_scheme = payload.expected_https and final_url.scheme != "https"
        database_error = any(
            marker in body_lower
            for marker in (
                "error al establecer una conexión con la base de datos",
                "error establishing a database connection",
                "error establishing a database connection.",
            )
        )
        ok = http_status == 200 and not setup_config and not database_error
        ok = ok and not wrong_host and not wrong_scheme
        if setup_config:
            detail = "WordPress redirigió a setup-config.php; no detectó el wp-config.php del tenant."
        elif database_error:
            detail = "WordPress mostró el error de conexión con la base de datos."
        elif wrong_host:
            detail = f"El sitio redirigió al host {final_url.host}; se esperaba {payload.domain_name}."
        elif wrong_scheme:
            detail = "El sitio no terminó la redirección en HTTPS."
        else:
            detail = "OK" if ok else f"HTTP {http_status}"
        return {
            "ok": ok,
            "http_status": http_status,
            "detail": detail,
        }
    except Exception as exc:
        return {"ok": False, "http_status": 0, "detail": str(exc)[:200]}


# ---------------------------------------------------------------------------
# ADR-009: Shared Read-Only WordPress Core & Base Plugin Release Endpoints
# ---------------------------------------------------------------------------


@app.get("/wp/releases/status", dependencies=[Depends(verify_bearer_token)])
def get_releases_status() -> dict[str, Any]:
    """Reports the actual on-disk state of shared WordPress channels on VPS 2."""
    releases = get_releases_root()
    channels: dict[str, dict[str, Any]] = {}
    for ch in ("stable", "canary"):
        core_link = releases / "core" / "channels" / ch
        core_ready = core_link.is_dir() and (core_link / "wp-load.php").is_file()
        core_version: str | None = None
        if core_ready:
            try:
                core_version = core_link.resolve(strict=True).name
            except OSError:
                core_version = None
        plugins_ready: dict[str, str] = {}
        plugins_root = releases / "plugins"
        if plugins_root.is_dir():
            for plugin_dir in sorted(plugins_root.iterdir()):
                ch_link = plugin_dir / "channels" / ch
                if ch_link.is_dir():
                    try:
                        plugins_ready[plugin_dir.name] = ch_link.resolve(strict=True).name
                    except OSError:
                        continue
        channels[ch] = {
            "core_ready": core_ready,
            "core_version": core_version,
            "plugins": plugins_ready,
        }
    return {"ok": True, "channels": channels}


@app.post("/wp/releases/core/stage", dependencies=[Depends(verify_bearer_token)])
def stage_core_release(payload: CoreStageRequest) -> dict[str, Any]:
    core_root = get_releases_root() / "core"
    core_root.mkdir(parents=True, exist_ok=True)
    target_dir = core_root / payload.version

    # Core releases are immutable: an already populated version is left intact (idempotent).
    if not (target_dir / "wp-load.php").is_file():
        staging_dir = Path(tempfile.mkdtemp(dir=str(core_root), prefix=f".stage-{payload.version}-"))
        try:
            # Allow WP_RELEASE_SYSTEM_USER (group) to write downloaded files into the staging dir.
            staging_dir.chmod(0o2775)
            run_release_wp_cli(
                staging_dir,
                [
                    "core",
                    "download",
                    f"--version={payload.version}",
                    f"--locale={payload.locale}",
                    "--skip-content",
                    "--force",
                ],
            )
            # Guarantee world-readable permissions so isolated tenant users can read/execute shared core PHP files.
            for path in (staging_dir, *staging_dir.rglob("*")):
                try:
                    path.chmod(0o755 if path.is_dir() else 0o644)
                except PermissionError:
                    pass
            if target_dir.is_dir():
                target_dir.rmdir()  # only succeeds if empty
            os.replace(staging_dir, target_dir)
        finally:
            if staging_dir.exists():
                shutil.rmtree(staging_dir, ignore_errors=True)
    return {"ok": True, "component": "CORE", "version": payload.version, "path": str(target_dir)}


@app.post("/wp/releases/core/promote", dependencies=[Depends(verify_bearer_token)])
def promote_core_release(payload: CorePromoteRequest) -> dict[str, Any]:
    target_dir = get_releases_root() / "core" / payload.version
    if not target_dir.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Core release '{payload.version}' no está preparado en VPS 2.",
        )
    channel_link = get_releases_root() / "core" / "channels" / payload.channel
    _atomic_symlink(Path(os.path.relpath(target_dir, channel_link.parent)), channel_link)
    return {
        "ok": True,
        "component": "CORE",
        "channel": payload.channel,
        "version": payload.version,
    }


@app.post("/wp/releases/plugins/stage", dependencies=[Depends(verify_bearer_token)])
def stage_plugin_release(payload: PluginStageRequest) -> dict[str, Any]:
    target_dir = get_releases_root() / "plugins" / payload.slug / payload.version
    # Releases are immutable: an already populated version is left as it is.
    if not target_dir.is_dir() or not any(target_dir.iterdir()):
        _extract_plugin_zip(
            _download_plugin_zip(payload.slug, payload.version), payload.slug, target_dir
        )
    return {
        "ok": True,
        "component": "PLUGIN",
        "slug": payload.slug,
        "version": payload.version,
        "path": str(target_dir),
    }


@app.post("/wp/releases/plugins/promote", dependencies=[Depends(verify_bearer_token)])
def promote_plugin_release(payload: PluginPromoteRequest) -> dict[str, Any]:
    target_dir = get_releases_root() / "plugins" / payload.slug / payload.version
    if not target_dir.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Plugin release '{payload.slug}@{payload.version}' no está preparado en VPS 2.",
        )
    channel_link = get_releases_root() / "plugins" / payload.slug / "channels" / payload.channel
    _atomic_symlink(Path(os.path.relpath(target_dir, channel_link.parent)), channel_link)
    _update_managed_plugins_manifest(payload.slug, payload.channel, payload.version)
    return {
        "ok": True,
        "component": "PLUGIN",
        "slug": payload.slug,
        "channel": payload.channel,
        "version": payload.version,
    }


@app.post("/wp/tenants/sync", dependencies=[Depends(verify_bearer_token)])
def sync_tenant_release(payload: TenantSyncRequest) -> dict[str, Any]:
    layout = _link_tenant_shared_layout_as_root(
        domain_name=payload.domain_name,
        channel=payload.channel,
        base_plugins=payload.base_plugins,
    )
    for slug in payload.activate_plugins:
        run_wp_cli(
            payload.system_user,
            payload.domain_name,
            ["plugin", "activate", slug],
        )
    if payload.run_db_upgrade:
        run_wp_cli(
            payload.system_user,
            payload.domain_name,
            ["core", "update-db"],
        )
    return {
        "ok": True,
        "domain": payload.domain_name,
        "channel": payload.channel,
        **layout,
    }


@app.post("/wp/tenants/upgrade-db", dependencies=[Depends(verify_bearer_token)])
def upgrade_tenant_db(payload: TenantUpgradeDbRequest) -> dict[str, Any]:
    run_wp_cli(
        payload.system_user,
        payload.domain_name,
        ["core", "update-db"],
    )
    if payload.flush_cache:
        run_wp_cli(
            payload.system_user,
            payload.domain_name,
            ["cache", "flush"],
        )
    return {"ok": True, "domain": payload.domain_name}
