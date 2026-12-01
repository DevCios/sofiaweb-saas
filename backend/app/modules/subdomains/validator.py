import re

from app.core.config import settings

# RFC 1035 single DNS label: 3 to 63 chars, lowercase alphanumeric + internal hyphens
LABEL_REGEX = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,61}[a-z0-9])?$")

CORE_RESERVED_LABELS: set[str] = {
    "www",
    "mail",
    "webmail",
    "smtp",
    "imap",
    "pop",
    "pop3",
    "ns1",
    "ns2",
    "ns3",
    "dns",
    "api",
    "app",
    "admin",
    "panel",
    "dashboard",
    "portal",
    "pay",
    "pagos",
    "billing",
    "facturacion",
    "checkout",
    "auth",
    "login",
    "sso",
    "ftp",
    "sftp",
    "ssh",
    "vpn",
    "cdn",
    "static",
    "assets",
    "media",
    "status",
    "health",
    "support",
    "soporte",
    "help",
    "ayuda",
    "docs",
    "blog",
    "staging",
    "dev",
    "test",
    "sandbox",
    "demo",
    "root",
    "postmaster",
    "hostmaster",
    "abuse",
    "security",
    "noreply",
    "autoconfig",
    "autodiscover",
    "cpanel",
    "cyberpanel",
    "mailu",
    "gon",
    "gonpe",
    "sofia",
    "sofiaerp",
}

CORE_BLOCKED_SUBSTRINGS: set[str] = {
    "sunat",
    "mercadopago",
    "paypal",
    "phishing",
    "malware",
    "spam",
    "scam",
    "porn",
    "xxx",
    "casino",
    "hack",
    "bcp-",
    "bbva-",
    "interbank",
    "scotiabank",
    "yape-",
    "plin-",
}


def normalize_subdomain_input(raw_value: str) -> str:
    cleaned = raw_value.strip().lower()
    suffix = f".{settings.BASE_DOMAIN}"
    if cleaned.endswith(suffix):
        cleaned = cleaned[: -len(suffix)]
    return cleaned.strip(".")


def validate_subdomain_syntax(raw_value: str) -> tuple[bool, str, str | None]:
    label = normalize_subdomain_input(raw_value)
    if not label:
        return False, label, "Debe ingresar un nombre de subdominio."
    if "." in label:
        return False, label, "Solo se permite un nivel de subdominio bajo gon.pe (sin puntos adicionales)."
    if len(label) < 3:
        return False, label, "El subdominio debe tener al menos 3 caracteres."
    if len(label) > 63:
        return False, label, "El subdominio no puede exceder los 63 caracteres."
    if not LABEL_REGEX.match(label):
        return (
            False,
            label,
            "Use solo letras minúsculas (a-z), números (0-9) y guiones intermedios. No puede iniciar ni terminar con guion.",
        )
    if "--" in label:
        return False, label, "No se permiten guiones consecutivos en el subdominio."
    if label in CORE_RESERVED_LABELS:
        return False, label, "Este subdominio está reservado por el sistema."
    for blocked in CORE_BLOCKED_SUBSTRINGS:
        if blocked in label:
            return False, label, "Este subdominio contiene un término restringido o no permitido."
    return True, label, None


def build_fqdn(label: str) -> str:
    return f"{label}.{settings.BASE_DOMAIN}"
