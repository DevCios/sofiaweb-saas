"""Authorized WordPress templates and business categories for GON.PE Wizard.

Only templates in AUTHORIZED_WP_TEMPLATES may be installed via WP-CLI in Phase 4.
"""

AUTHORIZED_WP_TEMPLATES: list[dict[str, str]] = [
    {
        "slug": "astra-negocio",
        "name": "Negocio Moderno (Astra)",
        "description": "Diseño limpio y rápido orientado a pymes, servicios y catálogos corporativos.",
        "wp_theme": "astra",
    },
    {
        "slug": "kadence-corporativo",
        "name": "Corporativo Ejecutivo (Kadence)",
        "description": "Ideal para consultorios, estudios contables, legales y empresas B2B.",
        "wp_theme": "kadence",
    },
    {
        "slug": "generatepress-minimal",
        "name": "Minimalista Ultrarrápido (GeneratePress)",
        "description": "Máximo rendimiento y simplicidad editorial para landing pages y portafolios.",
        "wp_theme": "generatepress",
    },
    {
        "slug": "blocksy-comercio",
        "name": "Comercio y Tienda (Blocksy)",
        "description": "Pensado para restaurantes, ferreterías, tiendas locales y showrooms.",
        "wp_theme": "blocksy",
    },
]

AUTHORIZED_TEMPLATE_SLUGS: set[str] = {t["slug"] for t in AUTHORIZED_WP_TEMPLATES}

BUSINESS_CATEGORIES: list[dict[str, str]] = [
    {"code": "comercio", "label": "Comercio y Retail"},
    {"code": "ferreteria", "label": "Ferretería y Construcción"},
    {"code": "restaurante", "label": "Restaurante y Gastronomía"},
    {"code": "salud", "label": "Salud, Clínica y Consultorio"},
    {"code": "servicios_profesionales", "label": "Servicios Profesionales y Consultoría"},
    {"code": "educacion", "label": "Educación y Capacitación"},
    {"code": "tecnologia", "label": "Tecnología y Software"},
    {"code": "inmobiliaria", "label": "Inmobiliaria y Arquitectura"},
    {"code": "otros", "label": "Otros rubros comerciales"},
]

VALID_CATEGORY_CODES: set[str] = {c["code"] for c in BUSINESS_CATEGORIES}

RESERVED_EMAIL_LOCAL_PARTS: set[str] = {
    "postmaster",
    "hostmaster",
    "abuse",
    "mailer-daemon",
    "root",
    "security",
    "webmaster",
    "nobody",
    "no-reply-system",
}

RESERVED_WP_ADMIN_USERS: set[str] = {
    "root",
    "admin",
    "administrator",
    "superuser",
    "system",
    "gonpe",
    "cyberpanel",
}
