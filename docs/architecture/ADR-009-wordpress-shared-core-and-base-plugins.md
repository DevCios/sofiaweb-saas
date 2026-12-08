# ADR-009: WordPress Multi-Tenant con Core y Plugins Base Compartidos (Read-Only) + Plugins Propios del Cliente

- **Estado:** Aprobado e Implementado
- **Fecha:** 2026-12-01
- **Ámbito:** VPS 2 (`wp-runner`, OpenLiteSpeed, PHP OPcache), VPS 1 (FastAPI, Celery, Panel Administrativo Next.js)

---

## 1. Contexto

El diseño inicial de VPS 2 instalaba una copia completa e independiente de WordPress (`wp core download`) dentro de `/home/<subdominio>/public_html` para cada tenant. Aunque garantiza aislamiento de archivos, genera dos problemas al escalar a decenas o cientos de tenants:

1. **Consumo redundante de recursos:** duplica archivos del Core y plugins base en disco y fragmenta la memoria de **PHP OPcache** (mismo código PHP compilado N veces por rutas distintas).
2. **Mantenimiento operativo costoso:** actualizar WordPress Core o un plugin base requiere descargar y parchear manualmente o sitio por sitio sin control centralizado de versiones ni rollback atómico.

Al mismo tiempo, los clientes **deben poder instalar, actualizar y eliminar sus propios plugins** desde su `wp-admin`, manteniendo aislamiento de base de datos, `uploads` y usuario Linux.

---

## 2. Decisión Arquitectónica

Adoptar una **arquitectura híbrida de código compartido en solo-lectura con datos y plugins propios aislados por tenant**:

### 2.1 Árbol centralizado de releases en VPS 2 (`root:gonpe-shared`, permisos `755`/`644`)

```text
/opt/gonpe/wp-releases/
├── managed-plugins.json                     # Manifiesto de slugs gestionados por GON.PE
├── core/
│   ├── 6.7.2/                               # WordPress Core inmutable (read-only)
│   └── channels/
│       ├── canary -> ../6.7.2               # Canal piloto
│       └── stable -> ../6.7.2               # Canal producción
├── mu-plugins/
│   └── channels/
│       ├── canary/                          # gonpe-guard.php, puente SMTP, hardening
│       └── stable/
└── plugins/
    ├── litespeed-cache/
    │   ├── 6.5.2/
    │   └── channels/
    │       ├── canary -> ../6.5.2
    │       └── stable -> ../6.5.2
    └── wp-mail-smtp/
        ├── 4.2.0/
        └── channels/
            ├── canary -> ../4.2.0
            └── stable -> ../4.2.0
```

### 2.2 Estructura híbrida por tenant (`/home/<subdominio>/public_html`, usuario Linux aislado)

- **Core compartido (read-only):** los archivos de `wp-admin`, `wp-includes` y raíz se materializan dentro de cada tenant como hard links a los archivos inmutables de `.gonpe-shared-releases/core/channels/<canal>/` (con copia automática si el filesystem no admite hard links). Así PHP conserva las rutas del tenant en `__FILE__`/`__DIR__`, mientras el contenido del core comparte inodos.
- **Datos propios (aislados):** `wp-config.php`, base de datos MariaDB exclusiva y `wp-content/uploads/` pertenecen únicamente al usuario Linux del tenant.
- **`wp-content/mu-plugins` (read-only):** enlazado a `.gonpe-shared-releases/mu-plugins/channels/<canal>/`. Incluye `gonpe-guard.php`.
- **`wp-content/plugins/` (híbrido y escribible por el tenant):**
  - Cada **plugin base gestionado** se enlaza como symlink individual read-only hacia `.gonpe-shared-releases/plugins/<slug>/channels/<canal>`.
  - Cualquier **plugin propio del cliente** se instala normalmente como directorio propio dentro de `wp-content/plugins/<slug-cliente>` con permisos del usuario del tenant.

### 2.3 Control en `wp-admin` sin bloquear plugins del cliente (`gonpe-guard.php`)

- **No se activa `DISALLOW_FILE_MODS`**, permitiendo que cada cliente instale/actualice/elimine sus propios plugins.
- Se deshabilitan actualizaciones automáticas de Core (`WP_AUTO_UPDATE_CORE = false`).
- `gonpe-guard.php` oculta y bloquea acciones de actualización y borrado **únicamente para el Core y los plugins base gestionados** (identificados vía `managed-plugins.json` o symlinks hacia el bind mount del tenant), mostrando la etiqueta *"Gestionado por GON.PE"*.

### 2.4 Ciclo de vida independiente y Panel Administrativo

- **Core** y **cada plugin base** se preparan (*stage*) y promueven (*promote*) de forma **totalmente independiente** desde el Panel Administrativo de GON.PE (`/admin` → pestaña *WordPress & Plugins*).
- Flujo recomendado: `stage` versión → `promote` a canal `canary` (sitios piloto) → `wp core update-db` + verificación HTTP `200` → `promote` a canal `stable` → `rollback` instantáneo si se detecta regresión.

---

## 3. Consecuencias y Trade-offs

- **Positivas:**
  - Mayor densidad de tenants por VPS (alto hit-rate de PHP OPcache y reducción drástica de disco).
  - Actualizaciones centralizadas separadas para WordPress Core y cada plugin base desde un solo panel, con auditoría y rollback en segundos.
  - Los clientes conservan libertad para instalar plugins propios sin comprometer archivos compartidos (protegidos por permisos OS `root` read-only).
- **Trade-offs / Cuidados:**
- El helper crea un bind mount de solo lectura en `/home/<tenant>/.gonpe-shared-releases`; al estar bajo `VH_ROOT`, funciona con `restrained 1` sin abrir acceso al árbol global `/opt/gonpe/wp-releases`. El servicio `gonpe-wp-shared-mounts.service` restaura los bind mounts existentes en cada arranque; el aprovisionamiento no escribe `/etc/fstab`. PHP debe permitir lectura bajo `/home/<tenant>/` en `open_basedir`.
  - Los rollouts de Core deben ejecutar `wp core update-db` por tenant tras cambiar el symlink del canal.
