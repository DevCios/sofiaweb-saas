# GON.PE — Fase 0: Auditoría Inicial y Blueprint de Arquitectura

> **Nota de vigencia:** Este archivo conserva el blueprint y la auditoría originales. Las referencias a un repositorio vacío y a “Fase 0 actual” describen el estado de aquella auditoría, no el código presente. Para el avance actualizado, consultar [STATUS_IMPLEMENTACION.md](../STATUS_IMPLEMENTACION.md).

> [!IMPORTANT]
> **Estado de la Fase 0:** Documento de arquitectura listo para revisión y aprobación. **No se ha modificado ningún archivo del repositorio ni se ha escrito código de producción**, cumpliendo estrictamente con las reglas de Fase 0.

---

## 1. Estado Actual del Repositorio y Entorno

| Dimensión | Hallazgo Verificado | Implicación Técnica |
| :--- | :--- | :--- |
| **Ruta del workspace** | `c:\Users\Dev\Documents\Devcios\sofiaweb-saas` | Directorio completamente vacío (`0` archivos, sin `.git`). |
| **Control de versiones** | Sin repositorio Git inicializado | En Fase 1 se inicializará Git con `.gitignore`, convención de ramas y hooks básicos. |
| **Código / Dependencias** | Proyecto 100% *greenfield* (sin deuda técnica heredada) | Permite implementar directamente la arquitectura modular limpia sin migraciones legacy. |
| **Toolchain local (Windows)** | Python `3.10.0`, Node.js `v24.15.0`, npm `11.12.1`, Git `2.54.0` | Backend y Frontend pueden desarrollarse y testearse localmente; **Docker no está disponible en el PATH local** (se proveerán `Dockerfile` y `docker-compose.yml` listos para VPS Linux y pruebas con servicios locales/SQLite o PostgreSQL/Redis en contenedor cuando Docker esté habilitado). |
| **Nomenclatura raíz** | Workspace `sofiaweb-saas` vs producto `gon.pe` | Se propone colocar `frontend/`, `backend/`, `infrastructure/`, `deploy/`, `docs/`, `scripts/` directamente en la raíz del repositorio para evitar un anidamiento redundante `sofiaweb-saas/gonpe/`. |

---

## 2. Arquitectura Propuesta: Dos VPS (Control Plane vs. Data Plane)

La arquitectura separa estrictamente el **plano comercial y de orquestación (VPS 1)** del **plano de ejecución multi-tenant de clientes (VPS 2)**, comunicados exclusivamente por un canal privado cifrado (**WireGuard**). Ningún cliente ni navegador interactúa jamás con CyberPanel, Mailu, PowerDNS ni SSH de VPS 2.

### 2.1 VPS 1 — GON.PE Application Server (Control Plane)
* **NGINX (Edge / Reverse Proxy):** Terminación TLS (Let's Encrypt), cabeceras de seguridad (HSTS, CSP, X-Frame-Options), rate limiting por IP y ruta, compresión y enrutamiento hacia Next.js (`/`) y FastAPI (`/api/v1/`).
* **Frontend (Next.js + TypeScript + Tailwind CSS):** Sitio público de planes/buscador de subdominios, flujo de compra, wizard de configuración post-pago, panel del cliente y panel administrativo.
* **Backend API (Python + FastAPI + SQLAlchemy 2.0 + Alembic + Pydantic v2):** Única autoridad de negocio, autenticación/autorización RBAC, validación anti-IDOR, máquina de estados, clientes de integración y auditoría.
* **Workers Asíncronos (Celery Worker + Celery Beat):** Aprovisionamiento idempotente de servicios, expiración de reservas de subdominios, verificación periódica controlada de órdenes `PENDING_PAYMENT` en PAY SOFIA, monitoreo de salud/listas negras y backups.
* **Datos y Cola (PostgreSQL 16 + Redis 7):** Aislados en red Docker interna (`internal: true`), sin publicación de puertos al host ni a Internet.

### 2.2 VPS 2 — GON.PE Hosting Server (Data Plane)
* **Web Hosting (CyberPanel + OpenLiteSpeed + MariaDB):** Sitios WordPress independientes por cliente (usuario Linux, directorio `/home/<subdominio>/public_html`, virtual host y base de datos MariaDB dedicados).
* **Correo Empresarial (Mailu en Docker):** Instancia centralizada multi-dominio (Postfix, Dovecot, Rspamd, Front/NGINX, Admin REST API).
* **DNS Autoritativo (PowerDNS Authoritative + backend SQL propio):** Zona primaria `gon.pe` gestionada explícitamente vía REST API, con transferencia **AXFR + TSIG** hacia un **DNS secundario externo** (sin punto único de fallo).
* **Agente/Wrapper de Ejecución Controlada (`gonpe-vps2-agent` o SSH Restricted Forced-Command):** Permite a VPS 1 invocar únicamente operaciones declarativas de WP-CLI / verificación de salud con parámetros validados, **sin exposición de shell arbitrario**.

> [!WARNING]
> **Dos conflictos críticos de infraestructura en VPS 2 resueltos desde el diseño:**
> 1. **Colisión de puertos `80`/`443` entre OpenLiteSpeed y Mailu Front:** OpenLiteSpeed será el único propietario de `0.0.0.0:80` y `0.0.0.0:443` en la IP pública de VPS 2. Mailu Front expondrá webmail/HTTP en loopback (`127.0.0.1:8080/8443`) detrás de un reverse proxy de OpenLiteSpeed para `mail.gon.pe`, mientras que Mailu Front será el propietario exclusivo de los puertos de correo (`25`, `465`, `587`, `993`). La API administrativa de Mailu (`/api`) escuchará únicamente en la interfaz WireGuard (`10.50.0.2`).
> 2. **Colisión de stack de correo de CyberPanel vs. Mailu:** Al instalar CyberPanel en VPS 2 se **deshabilitarán/excluirán** los servicios nativos de correo de CyberPanel (Postfix/Dovecot/RainLoop) para impedir conflictos con Mailu, y se aislará la configuración de PowerDNS para que GON.PE sea la fuente única de verdad de los registros de `gon.pe`.

### 2.3 Red, Seguridad y Direccionamiento IP
* **Túnel privado:** WireGuard entre VPS 1 (`10.50.0.1/24`) y VPS 2 (`10.50.0.2/24`) sobre UDP `51820` con claves rotables.
* **Firewall (UFW / nftables):**
  * **VPS 1 público:** solo `80/tcp`, `443/tcp`, `51820/udp` y SSH administrativo restringido por IP/llave.
  * **VPS 2 público:** `80/tcp`, `443/tcp` (OpenLiteSpeed), `25/tcp`, `465/tcp`, `587/tcp`, `993/tcp` (Mailu), `53/tcp+udp` (PowerDNS), `51820/udp` (WireGuard).
  * **VPS 2 solo vía WireGuard (`10.50.0.1`):** CyberPanel API (`8090/tcp`), Mailu Admin API (`8444/tcp`), PowerDNS API (`8081/tcp`), SSH/Agent de aprovisionamiento WP-CLI.
* **IP única en MVP + evolución a 2da IP de correo:**
  * MVP: 1 IPv4 pública en VPS 2 (`IP_VPS2_MAIN`) compartida por OpenLiteSpeed y Mailu. `PTR/rDNS` apuntando a `mail.gon.pe`, `A mail.gon.pe -> IP_VPS2_MAIN`.
  * Evolución sin rediseño: el modelo de datos incluye `servers` y perfiles de salida (`web_ip`, `mail_ip`, `outbound_mail_ip`), permitiendo incorporar una segunda IPv4 dedicada en VPS 2 (enlazando Postfix vía `smtp_bind_address` / transport maps por reputación/tier) o migrar Mailu a un VPS 3 dedicado cambiando únicamente el registro de servidor y plantillas DNS.
* **Checklist obligatorio pre-despliegue VPS 2:** Verificar puerto `25` entrante y saliente sin bloqueo del proveedor, capacidad de configurar `PTR/rDNS`, puertos `465/587/993`, reputación limpia de la IP en Spamhaus/Barracuda/SORBS/AbuseIPDB, políticas de envío del proveedor y configuración del DNS secundario externo (ej. BuddyNS / Hurricane Electric / Cloudflare Secondary DNS / nodo DNS secundario independiente).

---

## 3. Diagrama de Componentes

```mermaid
flowchart TD
    User["Cliente / Admin (Navegador)"]

    subgraph VPS1["VPS 1 — GON.PE Application Server (Control Plane)"]
        Nginx1["NGINX Reverse Proxy (TLS + Rate Limit)"]
        NextJS["Frontend Next.js (Público, Panel Cliente, Admin)"]
        FastAPI["Backend FastAPI (API REST + RBAC + Reglas de Negocio)"]
        CeleryW["Celery Workers (Aprovisionamiento + Verificación)"]
        CeleryB["Celery Beat (Expiración Reservas + Polling Pagos + Monitoreo)"]
        PG[("PostgreSQL 16 (Red Interna)")]
        Redis[("Redis 7 (Broker + Locks + Rate Limit)")]

        Nginx1 --> NextJS
        Nginx1 --> FastAPI
        NextJS --> FastAPI
        FastAPI --> PG
        FastAPI --> Redis
        Redis --> CeleryW
        CeleryB --> Redis
        CeleryW --> PG
    end

    subgraph EXT["Servicios Externos"]
        PaySofia["PAY SOFIA API (https://pay.sofiaerp.com)"]
        SecDNS["DNS Secundario Externo (AXFR + TSIG)"]
        MailMon["Monitoreo Reputación (Postmaster / SNDS / DNSBL)"]
    end

    subgraph VPS2["VPS 2 — GON.PE Hosting Server (Data Plane)"]
        CyberPanel["CyberPanel API + OpenLiteSpeed"]
        MariaDB[("MariaDB (BDs aisladas por cliente)")]
        WPCLI["Wrapper WP-CLI (Instalaciones WP aisladas)"]
        Mailu["Mailu Docker (Postfix, Dovecot, Rspamd, Admin API)"]
        PDNS["PowerDNS Authoritative (Zona gon.pe)"]

        CyberPanel --> MariaDB
        WPCLI --> MariaDB
    end

    User -->|"HTTPS 443"| Nginx1
    FastAPI -->|"HTTPS + Bearer spk_... + Idempotency-Key"| PaySofia
    CeleryW -->|"HTTPS Verificación de Orden"| PaySofia
    User -.->|"Redirect a checkout_url"| PaySofia

    CeleryW -->|"WireGuard: CyberPanel API :8090"| CyberPanel
    CeleryW -->|"WireGuard: SSH Forced-Command / Agent"| WPCLI
    CeleryW -->|"WireGuard: Mailu REST API v1"| Mailu
    CeleryW -->|"WireGuard: PowerDNS API :8081"| PDNS
    FastAPI -->|"WireGuard: Operaciones síncronas buzón/estado"| Mailu

    PDNS -->|"AXFR / NOTIFY + TSIG"| SecDNS
    CeleryB -.->|"Chequeo DNSBL / Salud"| MailMon
```

---

## 4. Diagrama de Despliegue y Red

```mermaid
flowchart LR
    Internet(("Internet"))
    PaySofia["PAY SOFIA\npay.sofiaerp.com\n(IP Allowlist VPS1)"]
    SecDNS["DNS Secundario Externo\nns2.gon.pe"]

    subgraph VPS1_NET["VPS 1 (IP Pública 1 — Control Plane)"]
        FW1["UFW: 80, 443, 51820/udp"]
        Dock1["Docker Compose\nNGINX -> Next.js + FastAPI\nCelery Worker + Beat\nPG16 + Redis7 (internal)"]
        WG1["WireGuard wg0\n10.50.0.1/24"]
        FW1 --> Dock1
        Dock1 --- WG1
    end

    subgraph VPS2_NET["VPS 2 (IP Pública 2 — Data Plane)"]
        FW2["UFW Público: 80, 443, 53, 25, 465, 587, 993, 51820/udp\nUFW wg0: 8090, 8081, 8444, SSH-WP"]
        WG2["WireGuard wg0\n10.50.0.2/24"]
        WebStack["OpenLiteSpeed (80/443)\n+ CyberPanel + MariaDB\n+ WordPress Aislados"]
        MailStack["Mailu Docker\nSMTP/IMAP (25/465/587/993)\nWebmail (127.0.0.1:8080)\nAPI (10.50.0.2:8444)"]
        DNSStack["PowerDNS Authoritative\nns1.gon.pe (53)\nAPI (10.50.0.2:8081)"]

        FW2 --> WebStack
        FW2 --> MailStack
        FW2 --> DNSStack
        WebStack -->|"Reverse Proxy mail.gon.pe"| MailStack
        WG2 --> WebStack
        WG2 --> MailStack
        WG2 --> DNSStack
    end

    Internet -->|"HTTPS gon.pe / app.gon.pe"| FW1
    Internet -->|"HTTPS *.gon.pe / SMTP / IMAP / DNS"| FW2
    VPS1_NET -->|"HTTPS Saliente (IP fija VPS1)"| PaySofia
    WG1 <==>|"Túnel Cifrado WireGuard"| WG2
    DNSStack -->|"AXFR + TSIG"| SecDNS
```

---

## 5. Flujo Comercial, Aprovisionamiento y Ciclo de Vida

```mermaid
sequenceDiagram
    actor C as Cliente
    participant UI as Frontend Next.js
    participant API as Backend FastAPI
    participant PS as PAY SOFIA API
    participant CEL as Celery Worker
    participant V2 as VPS 2 (PDNS/CyberPanel/WP/Mailu)

    C->>UI: 1. Selecciona Plan y busca "minegocio.gon.pe"
    UI->>API: POST /api/v1/subdomains/check & /reserve
    API-->>UI: Reserva temporal válida (TTL ej. 30 min, locked)

    C->>UI: 2. Registro / Login y confirmación de pedido
    UI->>API: POST /api/v1/orders (status=PENDING_PAYMENT)
    API->>PS: POST /v1/payment-orders (Idempotency-Key)
    PS-->>API: 201 PaymentOrderOut (id, checkout_url, expires_at)
    API-->>UI: checkout_url
    C->>PS: 3. Paga en checkout de PAY SOFIA
    PS-->>C: Redirige a https://gon.pe/payment/result?order=...

    Note over UI,API: La redirección NO confirma el pago
    UI->>API: GET /api/v1/orders/{id}/payment-status
    API->>PS: GET /v1/payment-orders/{pay_order_id}
    PS-->>API: 200 PaymentOrderOut (status + transactions)
    API->>API: Verifica id, ref, org, currency=PEN, amount y status confirmado
    API-->>UI: Pedido=PAID -> Habilita Wizard (status=CONFIGURING)

    C->>UI: 4. Completa Wizard (WordPress + Buzones de correo) y confirma
    UI->>API: POST /api/v1/orders/{id}/confirm-configuration
    API->>API: Valida cuotas/límites del plan, cifra credenciales temporales, encola Job
    API->>CEL: Encola provisioning_job (status=PROVISIONING)

    CEL->>V2: 5a. PowerDNS: crea A, MX, SPF, DMARC
    CEL->>V2: 5b. CyberPanel: crea sitio, BD y usuario aislado
    CEL->>V2: 5c. WP-CLI: instala y configura WordPress + tema + SMTP
    CEL->>V2: 5d. Mailu: crea dominio, buzones, alias y obtiene DKIM
    CEL->>V2: 5e. PowerDNS: publica TXT DKIM
    CEL->>V2: 5f. SSL: emite/valida certificado HTTPS
    CEL->>V2: 5g. Verificación real (DNS + HTTP 200 WP + SMTP/IMAP)
    CEL->>API: Marca servicios=ACTIVE, pedido=ACTIVE y notifica al cliente
```

### 5.1 Máquinas de Estado Independientes (Separación Financiera, Comercial y Técnica)

| Entidad | Estados Permitidos | Transiciones Válidas Clave | Regla de Oro |
| :--- | :--- | :--- | :--- |
| **Order (`orders`)** | `DRAFT`, `PENDING_PAYMENT`, `PAID`, `CONFIGURING`, `PROVISIONING`, `ACTIVE`, `PROVISIONING_FAILED`, `CANCELLED`, `REFUNDED` | `DRAFT -> PENDING_PAYMENT -> PAID -> CONFIGURING -> PROVISIONING -> ACTIVE \| PROVISIONING_FAILED`; `PENDING_PAYMENT -> CANCELLED`; `PAID\|ACTIVE -> REFUNDED` | Nunca pasa a `CONFIGURING` o `PROVISIONING` sin verificación real de `PAID` en PAY SOFIA. Un reembolso NO borra automáticamente los datos del cliente. |
| **Payment (`payments`)** | Mapeo directo al estado real retornado por PAY SOFIA (`provider_status` crudo + estado normalizado interno confirmado tras revisar catálogo de PAY SOFIA) | Solo actualizado mediante respuesta verificada de `GET/POST /v1/payment-orders/...` | Nunca asumir equivalencia 1:1 entre `PaymentOrderOut.status` y `TransactionOut.status`. Ambos se almacenan por separado. |
| **Subscription (`subscriptions`)** | `PENDING`, `ACTIVE`, `PAST_DUE`, `SUSPENDED`, `CANCELLED`, `EXPIRED` | `PENDING -> ACTIVE -> PAST_DUE -> SUSPENDED -> CANCELLED/EXPIRED` (y `SUSPENDED -> ACTIVE` al regularizar) | Controla vigencia y política de gracia/suspensión/retención de datos. |
| **Hosting / Email Service** | `PENDING`, `PROVISIONING`, `ACTIVE`, `SUSPENDED`, `FAILED`, `TERMINATED` | `PENDING -> PROVISIONING -> ACTIVE \| FAILED`; `ACTIVE <-> SUSPENDED -> TERMINATED` | Hosting y Correo tienen ciclos de vida independientes aunque provengan del mismo pedido. Solo pasan a `ACTIVE` tras superar healthchecks reales. |
| **Provisioning Job** | `QUEUED`, `RUNNING`, `RETRYING`, `COMPLETED`, `FAILED`, `CANCELLED` | `QUEUED -> RUNNING -> COMPLETED \| RETRYING -> RUNNING \| FAILED` | Cada paso (`provisioning_job_steps`) guarda estado e idempotencia para reanudar exactamente donde falló sin duplicar recursos. |

---

## 6. Modelo de Datos Inicial (PostgreSQL 16 + SQLAlchemy 2.0 + Alembic)

### 6.1 Diagrama Entidad-Relación (ER)

```mermaid
erDiagram
    users ||--o| customers : "tiene perfil"
    customers ||--o{ orders : "realiza"
    customers ||--o{ subscriptions : "mantiene"
    customers ||--o{ subdomains : "posee"
    customers ||--o{ subdomain_reservations : "reserva"
    customers ||--o{ hosting_services : "contrata"
    customers ||--o{ email_services : "contrata"

    plans ||--o{ plan_features : "incluye"
    plans ||--o{ order_items : "referenciado en"
    plans ||--o{ subscriptions : "rige"

    orders ||--|{ order_items : "contiene"
    orders ||--o{ payments : "origina"
    orders ||--o| wizard_configurations : "guarda borrador"
    orders ||--o{ provisioning_jobs : "dispara"

    payments ||--o{ payment_transactions : "registra"

    subdomains ||--o| hosting_services : "apunta a"
    subdomains ||--o| email_services : "asocia"
    subdomains ||--o{ dns_records : "publica"

    email_services ||--|| email_domains : "administra"
    email_domains ||--o{ mailboxes : "contiene"
    email_domains ||--o{ email_aliases : "define"

    dns_zones ||--o{ dns_records : "agrupa"
    servers ||--o{ hosting_services : "aloja"
    servers ||--o{ email_services : "aloja"
    servers ||--o{ backups : "respalda"

    provisioning_jobs ||--|{ provisioning_job_steps : "ejecuta pasos"
    users ||--o{ audit_logs : "genera"
```

### 6.2 Catálogo de Tablas y Restricciones Clave

Todas las tablas usan `UUID` como clave primaria, `created_at` / `updated_at` con zona horaria (`TIMESTAMPTZ`), y eliminación lógica (`deleted_at`) en entidades de negocio críticas.

| # | Tabla | Propósito y Restricciones Clave |
| :--- | :--- | :--- |
| 1 | `users` | Credenciales (`email UNIQUE`, `password_hash` Argon2id), `role` (`SUPER_ADMIN`, `ADMIN`, `SUPPORT`, `CUSTOMER`), `is_active`, `mfa_enabled`, `last_login_at`. |
| 2 | `customers` | Perfil comercial del cliente (`user_id UNIQUE FK`), `customer_ref` (`CUS-... UNIQUE`), razón social/nombre, documento (DNI/RUC opcional), teléfono, dirección, `status`. |
| 3 | `plans` | Catálogo administrable (`code UNIQUE`, `name`, `plan_type`: `HOSTING`, `EMAIL`, `BUNDLE`, `price_pen NUMERIC(12,2)`, `billing_cycle`, `is_active`, `sort_order`). |
| 4 | `plan_features` | Recursos cuantificables por plan (`plan_id FK`, `feature_key`, `value_int`/`value_str`/`value_bool`): `max_disk_mb`, `max_mailboxes`, `quota_per_mailbox_mb`, `total_mail_quota_mb`, `max_aliases`, `hourly_send_limit`, `daily_send_limit`, `wp_allowed`. (`UNIQUE(plan_id, feature_key)`). |
| 5 | `orders` | Pedido comercial (`order_ref UNIQUE`, `customer_id FK`, `subdomain_id FK`, `status`, `currency='PEN'`, `subtotal_amount`, `total_amount`, `expires_at`, `paid_at`). |
| 6 | `order_items` | Detalle de ítems del pedido (`order_id FK`, `plan_id FK`, `service_type`, `quantity`, `unit_price`, `total_price`, `plan_snapshot JSONB` para inmutabilidad histórica). |
| 7 | `payments` | Órdenes de pago en PAY SOFIA (`order_id FK`, `pay_sofia_order_id UNIQUE`, `idempotency_key UNIQUE`, `consumer_order_ref`, `organization_ref`, `product_code`, `provider_status`, `internal_status`, `currency`, `amount`, `amount_refunded`, `checkout_url`, `expires_at`, `raw_last_response JSONB`, `last_synced_at`). |
| 8 | `payment_transactions` | Transacciones individuales de `TransactionOut` (`payment_id FK`, `pay_sofia_tx_id UNIQUE`, `provider_payment_id`, `status`, `status_detail`, `amount`, `amount_refunded`, `fee_amount`, `net_amount`, `payment_method`, `approved_at`). |
| 9 | `subscriptions` | Vigencia y renovaciones (`customer_id FK`, `plan_id FK`, `order_id FK`, `subdomain_id FK`, `status`, `current_period_start`, `current_period_end`, `grace_until`, `suspended_at`, `auto_renew`). |
| 10 | `subdomains` | Registro maestro de subdominios (`label UNIQUE` en minúsculas RFC 1035, `fqdn UNIQUE` ej. `minegocio.gon.pe`, `customer_id FK`, `status`: `RESERVED`, `ACTIVE`, `SUSPENDED`, `RELEASED`, `deleted_at`). |
| 11 | `subdomain_reservations` | Reservas temporales pre-pago (`label`, `session_token`/`customer_id`, `order_id FK`, `status`: `ACTIVE`, `CONVERTED`, `EXPIRED`, `RELEASED`, `expires_at`). Índice parcial único `WHERE status = 'ACTIVE'` para impedir doble reserva concurrente. |
| 12 | `reserved_subdomains` *(apoyo)* | Lista administrable de nombres reservados/bloqueados (`www`, `mail`, `admin`, `api`, `ns1`, `ns2`, `pay`, `panel`, `ftp`, `smtp`, `imap`, palabras prohibidas/ofensivas/phishing). |
| 13 | `wizard_configurations` *(apoyo)* | Persistencia del Wizard paso a paso (`order_id UNIQUE FK`, `customer_id FK`, `wp_config JSONB`, `email_config_encrypted` / metadatos sin contraseñas en claro, `current_step`, `confirmed_at`). Permite retomar si el cliente abandona el wizard. |
| 14 | `servers` | Inventario de infraestructura (`code UNIQUE`, `role`: `APP`, `HOSTING`, `MAIL`, `DNS`, `public_ipv4`, `mail_outbound_ipv4`, `wg_ipv4`, `hostname`, `capacity_meta JSONB`, `health_status`, `last_heartbeat_at`). |
| 15 | `hosting_services` | Servicio web/WordPress por cliente (`customer_id FK`, `subscription_id FK`, `subdomain_id FK`, `server_id FK`, `status`, `cyberpanel_user`, `cyberpanel_package`, `db_name`, `db_user`, `wp_admin_user`, `wp_site_title`, `wp_theme`, `ssl_status`, `ssl_expires_at`, `disk_used_mb`, `disk_quota_mb`). |
| 16 | `email_services` | Servicio de correo contratado (`customer_id FK`, `subscription_id FK`, `subdomain_id FK`, `server_id FK`, `status`, `max_mailboxes`, `total_quota_mb`, `hourly_send_limit`, `daily_send_limit`, `reputation_status`). |
| 17 | `email_domains` | Dominio en Mailu (`email_service_id UNIQUE FK`, `domain_name UNIQUE`, `mailu_synced`, `dkim_selector`, `dkim_public_key`, `spf_verified`, `dkim_verified`, `dmarc_verified`). |
| 18 | `mailboxes` | Buzones individuales (`email_domain_id FK`, `local_part`, `email_address UNIQUE`, `quota_mb`, `used_mb`, `status`: `PENDING`, `ACTIVE`, `SUSPENDED`, `DELETED`, `mailu_synced_at`). |
| 19 | `email_aliases` | Alias de correo (`email_domain_id FK`, `source_email UNIQUE`, `destination_emails JSONB`, `status`). |
| 20 | `dns_zones` | Zonas gestionadas (`zone_name UNIQUE` ej. `gon.pe.`, `server_id FK`, `serial`, `secondary_synced_at`). |
| 21 | `dns_records` | Registros explícitos gestionados (`zone_id FK`, `subdomain_id FK`, `name`, `record_type`: `A`, `MX`, `TXT`, `CNAME`, `ttl`, `content`, `managed_by_service`, `sync_status`). |
| 22 | `provisioning_jobs` | Orquestador de aprovisionamiento (`order_id FK`, `customer_id FK`, `job_type`, `status`, `idempotency_key UNIQUE`, `celery_task_id`, `attempts`, `max_attempts`, `started_at`, `finished_at`, `error_summary`). |
| 23 | `provisioning_job_steps` *(apoyo)* | Granularidad idempotente por paso (`job_id FK`, `step_order`, `step_name`, `status`, `attempts`, `input_ref`, `output_meta JSONB`, `error_detail`, `started_at`, `finished_at`). |
| 24 | `backups` | Registro de respaldos (`server_id FK`, `target_type`: `PLATFORM_DB`, `WP_SITE`, `MAILU`, `target_id`, `storage_path`, `size_bytes`, `checksum_sha256`, `status`, `retention_until`). |
| 25 | `audit_logs` | Bitácora inmutable de seguridad y negocio (`actor_user_id FK`, `actor_role`, `actor_ip`, `action`, `resource_type`, `resource_id`, `before_state JSONB`, `after_state JSONB`, `correlation_id`, `created_at`). |

> [!NOTE]
> **Manejo seguro de credenciales temporales del Wizard:** Las contraseñas de buzones o administrador WordPress ingresadas en el wizard nunca se almacenan en texto plano ni en logs. Si deben persistirse temporalmente mientras el usuario termina el wizard o mientras corre Celery, se cifran en reposo con cifrado autenticado (Fernet/AES-256-GCM con llave dedicada en VPS 1) y se purgan inmediatamente tras confirmar la creación en Mailu/WordPress.

---

## 7. Integración Técnica con PAY SOFIA (OpenAPI 3.1.0 Verificado en Vivo)

Durante la Fase 0 se consultó directamente `https://pay.sofiaerp.com/openapi.json` (HTTP `200`, `OpenAPI 3.1.0 — SOFIA PAY v0.1.0`). Toda la integración se diseñará **exclusivamente sobre el contrato real verificado**, sin inventar campos ni endpoints.

### 7.1 Endpoints Verificados en OpenAPI 3.1.0

| Método | Ruta | Cabecera Idempotencia | Request Schema | Response Schema | Uso en GON.PE |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `POST` | `/v1/payment-orders` | `Idempotency-Key` | `PaymentOrderCreate` | `201 PaymentOrderOut` | Crear orden de pago al confirmar pedido `PENDING_PAYMENT`. |
| `GET` | `/v1/payment-orders/{order_id}` | N/A | N/A | `200 PaymentOrderOut` | **Fuente única de verdad** para verificar estado y transacciones. |
| `POST` | `/v1/payment-orders/{order_id}/attempts` | `Idempotency-Key` (nueva por reintento) | Vacío | `201 PaymentOrderOut` | Reintento de pago manteniendo el mismo pedido GON.PE. |
| `POST` | `/v1/payment-orders/{order_id}/cancel` | N/A | Vacío | `200 PaymentOrderOut` | Cancelar orden pendiente respetando transiciones de PAY SOFIA. |
| `POST` | `/v1/payment-orders/{order_id}/refunds` | `Idempotency-Key` | `RefundCreate` | `201 RefundOut` | Reembolso solo por `ADMIN`/`SUPER_ADMIN` (requiere scope `refunds:write`). |
| `GET` | `/health` | N/A | N/A | `200 JSON` | Chequeo de disponibilidad de PAY SOFIA desde monitoreo. |
| `POST` | `/webhooks/mercadopago` | — | — | — | **Interno de PAY SOFIA. NO usar desde GON.PE.** |
| `GET` | `/retorno/{order_id}` | — | — | — | **Interno de PAY SOFIA. NO usar como confirmación.** |

### 7.2 Hallazgos Críticos Detectados en el OpenAPI Real

> [!CAUTION]
> **Discrepancias y validaciones obligatorias detectadas contra `https://pay.sofiaerp.com/openapi.json` (v0.1.0):**
> 1. **Ausencia de `GET /v1/reconciliation` en el OpenAPI v0.1.0 actual:** Aunque figura en el resumen documental, **no está publicado en el `openapi.json` en vivo**. En Fase 2 dejaremos el módulo preparado pero deshabilitado mediante feature flag hasta confirmar con el equipo de PAY SOFIA la ruta/versión y contrato real.
> 2. **Validación estricta `additionalProperties: false`:** Tanto `PaymentOrderCreate` como `RefundCreate` rechazan (`422`) cualquier campo adicional. Los esquemas Pydantic v2 de GON.PE usarán `ConfigDict(extra="forbid")`.
> 3. **Formatos exactos obligatorios:** `currency` es constante `"PEN"`, `amount` exige regex `^[0-9]{1,10}\.[0-9]{2}$` (string decimal de 2 decimales), `return_url` máximo 500 caracteres, `expires_in_minutes` entre `15` y `4320` (default `1440`), `RefundCreate.reason` de `3` a `200` caracteres (`amount` opcional = reembolso del saldo).
> 4. **Sin `enum` publicado para `status`:** En `PaymentOrderOut`, `TransactionOut` y `RefundOut`, el campo `status` es un `string` abierto en el OpenAPI. **No inventaremos estados**: se requiere confirmar la tabla exacta de estados posibles de PAY SOFIA antes de codificar el mapeo definitivo en Fase 2.
> 5. **Sin webhooks salientes documentados:** El OpenAPI no expone suscripción ni firma de webhooks salientes hacia consumidores. GON.PE implementará **verificación síncrona al retorno del cliente + tarea Celery Beat de verificación controlada con backoff exponencial** (ej. 30s -> 1m -> 2m -> 5m -> 15m hasta `expires_at`, con límite de concurrencia y sin polling agresivo).

### 7.3 Reglas de Seguridad y Verificación Financiera
* **Autenticación:** `Authorization: Bearer spk_...` almacenado únicamente en variables/secretos de VPS 1 + IP fija de salida de VPS 1 autorizada en PAY SOFIA.
* **Regla de verificación en `GET /v1/payment-orders/{order_id}`:** Antes de marcar un pedido como `PAID`, GON.PE verificará estrictamente:
  1. `response.id == payment.pay_sofia_order_id`
  2. `response.consumer_order_ref == order.order_ref`
  3. `response.organization_ref == settings.PAY_SOFIA_ORG_REF`
  4. `response.currency == "PEN"`
  5. `Decimal(response.amount) == order.total_amount`
  6. `response.status` corresponde al estado pagado/aprobado oficial de PAY SOFIA y se registran todas las `transactions` (`TransactionOut`) en `payment_transactions`.
* **Módulo:** `backend/app/integrations/pay_sofia/` con `client.py`, `orders.py`, `attempts.py`, `refunds.py`, `schemas.py`, `exceptions.py`, `config.py`. Sanitización automática de logs (nunca loguear `Authorization` ni PII sensible).

---

## 8. Integraciones de Infraestructura (VPS 2)

Todas las integraciones hacia VPS 2 se comunican **exclusivamente sobre el túnel WireGuard (`10.50.0.1 -> 10.50.0.2`)**, con timeouts estrictos, reintentos controlados, idempotencia y mocks completos para desarrollo y CI/CD.

### 8.1 CyberPanel (`backend/app/integrations/cyberpanel/`)
* **Mecanismo:** API REST oficial en `https://10.50.0.2:8090/api/*` (habilitada solo para usuario admin técnico y bloqueada en firewall público) complementada por CLI controlada `cyberpanel` para operaciones no cubiertas uniformemente por HTTP según la versión exacta instalada en VPS 2.
* **Operaciones:** Crear usuario/paquete aislado, crear sitio web (`createWebsite`), crear BD y usuario MariaDB dedicados, emitir/renovar SSL (`acme.sh` / OpenLiteSpeed reload), suspender/reactivar sitio/usuario (`suspendUser` / estado vhost), eliminar sitio solo bajo flujo administrativo de terminación tras periodo de retención, consultar uso de disco/estado.
* **Idempotencia:** Antes de crear, consultar existencia; si el recurso ya existe con el mismo dueño y parámetros, tratar como exitoso y registrar estado real.

### 8.2 WordPress vía WP-CLI (`backend/app/integrations/wordpress/`)
* **Mecanismo:** Ejecución remota **sin shell arbitrario** (invocación por lista de argumentos `argv` en un wrapper/servicio restringido en VPS 2 o SSH con `ForceCommand` y validación estricta de regex en cada parámetro). Nunca interpolar texto libre del usuario en comandos de shell.
* **Secuencia idempotente:**
  1. Verificar que el document root `/home/<fqdn>/public_html` pertenece al usuario del sitio y ejecutar `wp` bajo el usuario Linux no-root del cliente (`--allow-root` prohibido).
  2. `wp core download --locale=es_PE` (o desde caché local segura en VPS 2 para velocidad).
  3. `wp config create` con la BD/usuario exclusivos creados en MariaDB.
  4. `wp core install --url=https://<fqdn> --title=... --admin_user=... --admin_password=... --admin_email=...`
  5. Ajustes base: zona horaria `America/Lima`, idioma español, estructura de permalinks `/%postname%/`, limpieza de plugins/temas inseguros por defecto.
  6. Instalación de tema seleccionado **solo desde un catálogo/allowlist interno autorizado por GON.PE**.
  7. Configuración de SMTP autenticado contra `mail.gon.pe:587` (STARTTLS) usando una cuenta/credencial controlada del subdominio.
  8. Healthcheck real: petición HTTPS a `https://<fqdn>/` verificando HTTP `200` y respuesta válida de WordPress + verificación TLS.

### 8.3 Mailu (`backend/app/integrations/mailu/`)
* **Mecanismo:** API REST oficial v1 de Mailu (`https://10.50.0.2:8444/api/v1/`), autenticada con `Authorization: <MAILU_API_TOKEN>` (almacenado solo en VPS 1; jamás expuesto al frontend ni a clientes).
* **Arquitectura multi-dominio:**
  * `HOSTNAMES=mail.gon.pe` (identidad del servidor SMTP/IMAP/Webmail y certificado TLS).
  * `DOMAIN=gon.pe` (dominio técnico del sistema: `postmaster@gon.pe`, bounces).
  * Cada cliente obtiene su dominio propio vía API (`/api/v1/domain`, ej. `minegocio.gon.pe`) con límites explícitos (`max_users`, `max_aliases`, `max_quota_bytes` — nunca dejar `-1` ilimitado).
* **Operaciones:** Crear/consultar/actualizar/eliminar dominios, crear/suspender/reactivar/cambiar contraseña/cuota de buzones (`/api/v1/user`), crear/gestionar alias (`/api/v1/alias`), consultar consumo (`quota_bytes_used`) y extraer la clave pública DKIM del dominio para publicarla en PowerDNS.
* **Autorización multi-tenant:** Dado que `API_TOKEN` de Mailu es global, FastAPI valida en **cada operación** que el `email_domain_id` / `mailbox_id` pertenece al `customer_id` autenticado (defensa total contra IDOR).
* **Seguridad y Reputación de Correo:**
  * Límites estrictos por buzón y dominio (mensajes/hora y mensajes/día) aplicados vía política de Rspamd / Mailu ratelimit.
  * SPF (`v=spf1 mx ip4:<IP_VPS2_MAIN> -all` o `~all` en transición), DKIM 2048-bit publicado en PowerDNS, DMARC (`v=DMARC1; p=quarantine; rua=mailto:dmarc@gon.pe`), PTR/rDNS (`mail.gon.pe`), TLS obligatorio en submission (`587`/`465`) e IMAP (`993`).
  * Detección de rebotes/destinatarios inexistentes y suspensión automática de buzones con comportamiento anómalo + monitoreo programado de listas negras (DNSBL), Google Postmaster Tools y Microsoft SNDS.

### 8.4 PowerDNS Authoritative (`backend/app/integrations/powerdns/`)
* **Mecanismo:** PowerDNS HTTP API v1 (`http://10.50.0.2:8081/api/v1/servers/localhost/zones/gon.pe.`) autenticada con `X-API-Key`.
* **Gestión explícita (prohibido usar wildcards `*.gon.pe`):** Para un subdominio `minegocio.gon.pe.` se crean explícitamente los RRsets mediante `PATCH` con `changetype: "REPLACE"`:
  * Si incluye Hosting: `A` `minegocio.gon.pe.` -> `IP_VPS2_MAIN` (y opcional `A`/`CNAME` `www.minegocio.gon.pe.`).
  * Si incluye Correo:
    * `MX` `minegocio.gon.pe.` -> `10 mail.gon.pe.`
    * `TXT` `minegocio.gon.pe.` -> `"v=spf1 mx -all"` (ajustado a política de IP/MX definida)
    * `TXT` `dkim._domainkey.minegocio.gon.pe.` -> llave DKIM real obtenida de Mailu (segmentada correctamente si supera 255 bytes)
    * `TXT` `_dmarc.minegocio.gon.pe.` -> `"v=DMARC1; p=quarantine; rua=mailto:dmarc@gon.pe; adkim=r; aspf=r"`
* **Redundancia DNS:** `ns1.gon.pe` (PowerDNS en VPS 2) actúa como primario (`MASTER`) y notifica (`NOTIFY`) + transfiere zona vía `AXFR` autenticado con `TSIG` a un servidor **DNS secundario externo** (`ns2.gon.pe` en proveedor independiente).

---

## 9. Estructura del Proyecto Propuesta

Se adopta la arquitectura solicitada directamente en la raíz del repositorio (`sofiaweb-saas/`), evitando anidamientos redundantes:

```text
sofiaweb-saas/
├── frontend/                        # Next.js (App Router) + TypeScript + Tailwind CSS
│   ├── src/
│   │   ├── app/
│   │   │   ├── (public)/            # Landing, planes, buscador de subdominios, checkout
│   │   │   ├── (auth)/              # Login, registro, recuperación
│   │   │   ├── (client)/            # Panel cliente: servicios, web, correo, pedidos, wizard
│   │   │   └── (admin)/             # Panel admin: clientes, planes, pagos, reembolsos, VPS, jobs
│   │   ├── components/              # UI reutilizable SaaS
│   │   ├── lib/                     # Cliente HTTP tipado (solo habla con FastAPI), auth, utils
│   │   └── types/                   # Contratos TypeScript
│   └── Dockerfile
├── backend/                         # Python + FastAPI + SQLAlchemy 2.0 + Alembic + Celery
│   ├── app/
│   │   ├── api/                     # Routers v1 (public, client, admin, health) + dependencias RBAC
│   │   ├── core/                    # Config Pydantic, security (JWT/Argon2/Fernet), logging, rate-limit
│   │   ├── db/                      # Engine async, SessionLocal, Base declarativa
│   │   ├── models/                  # Modelos SQLAlchemy 2.0
│   │   ├── schemas/                 # DTOs Pydantic v2
│   │   ├── repositories/            # Acceso a datos con scoping por customer_id
│   │   ├── services/                # Orquestadores cross-módulo
│   │   ├── modules/
│   │   │   ├── auth/
│   │   │   ├── customers/
│   │   │   ├── plans/
│   │   │   ├── orders/
│   │   │   ├── payments/
│   │   │   ├── subscriptions/
│   │   │   ├── subdomains/
│   │   │   ├── wizard/
│   │   │   ├── hosting/
│   │   │   ├── wordpress/
│   │   │   ├── email/
│   │   │   ├── dns/
│   │   │   ├── provisioning/
│   │   │   ├── servers/
│   │   │   └── audit/
│   │   └── integrations/
│   │       ├── pay_sofia/           # client.py, orders.py, attempts.py, refunds.py, schemas.py, exceptions.py, config.py
│   │       ├── cyberpanel/          # client.py, sites.py, databases.py, ssl.py, schemas.py
│   │       ├── wordpress/           # runner.py, installer.py, templates.py, smtp.py
│   │       ├── mailu/               # client.py, domains.py, mailboxes.py, aliases.py, dkim.py, schemas.py
│   │       └── powerdns/            # client.py, records.py, verifier.py, schemas.py
│   ├── workers/                     # Celery app, tasks de aprovisionamiento, beat schedules
│   ├── migrations/                  # Alembic env.py + versiones
│   ├── tests/                       # Unitarias, integración (mocks), seguridad/IDOR
│   └── Dockerfile
├── infrastructure/
│   ├── vps1/                        # docker-compose.yml, .env.example, wireguard/, ufw/
│   ├── vps2/                        # mailu/ (docker-compose + mailu.env.example), powerdns/, wp-wrapper/, wireguard/, ufw/
│   ├── nginx/                       # Configuraciones NGINX VPS 1 (TLS, CSP, rate-limit)
│   ├── backups/                     # Scripts cifrados de respaldo y retención
│   └── monitoring/                  # Healthchecks, alertas CPU/RAM/Disco, chequeo DNSBL
├── deploy/                          # Runbooks y playbooks de despliegue seguro
├── docs/                            # ADRs, diagramas, runbooks operativos, OpenAPI snapshot
├── scripts/                         # Utilidades dev (seed de planes, subdominios reservados, lint)
└── README.md
```

---

## 10. Architecture Decision Records (ADRs)

| ID | Decisión | Contexto y Justificación | Consecuencias / Trade-offs |
| :--- | :--- | :--- | :--- |
| **ADR-001** | **Comunicación VPS 1 <-> VPS 2 exclusivamente sobre WireGuard** | Exponer APIs administrativas de CyberPanel (`8090`), Mailu (`/api`) o PowerDNS (`8081`) en Internet es un riesgo crítico incluso con firewall por IP. | Cifrado extremo a extremo en capa de red, baja latencia y cero exposición pública de paneles internos. Requiere gestionar llaves WireGuard en ambos VPS. |
| **ADR-002** | **OpenLiteSpeed dueño de `80/443`; Mailu dueño de `25/465/587/993`; correo nativo de CyberPanel deshabilitado** | Instalar CyberPanel y Mailu en el mismo VPS produce colisiones inmediatas de puertos HTTP/HTTPS y SMTP/IMAP si no se define propiedad exclusiva. | Elimina conflictos de puertos, conserva rendimiento de OpenLiteSpeed para WordPress y mantiene Mailu como único sistema de correo multi-dominio. |
| **ADR-003** | **Confirmación de pago 100% server-to-server contra PAY SOFIA (`GET /v1/payment-orders/{id}`) + Celery polling con backoff** | La redirección del navegador es manipulable y el OpenAPI v0.1.0 de PAY SOFIA no expone webhooks salientes. | Cero falsos positivos financieros; desacopla el aprovisionamiento del navegador del cliente. Latencia de confirmación automática acotada (segundos al volver, pocos minutos si el cliente cierra la pestaña). |
| **ADR-004** | **Máquinas de estado independientes (Pedido, Pago, Suscripción, Hosting, Correo, Aprovisionamiento)** | Un pago aprobado no equivale a WordPress instalado, y un reembolso o fallo técnico no debe borrar datos del cliente. | Evita estados corruptos, permite reintentar aprovisionamiento sin cobrar dos veces y habilita políticas de suspensión y retención seguras. |
| **ADR-005** | **Aprovisionamiento como saga idempotente con pasos persistidos (`provisioning_jobs` + `provisioning_job_steps`)** | Aprovisionar DNS + CyberPanel + MariaDB + WP-CLI + Mailu + DKIM + SSL implica 7+ pasos remotos susceptibles a fallos parciales de red. | Reanudar desde el paso fallido sin duplicar sitios ni buzones; auditoría completa de cada paso; servicios marcados `ACTIVE` únicamente tras verificación real. |
| **ADR-006** | **Gestión DNS explícita por subdominio en PowerDNS + DNS secundario externo vía AXFR/TSIG** | Los wildcards (`*.gon.pe`) impiden control fino de correo (MX/SPF/DKIM/DMARC por cliente) y exponen subdominios inexistentes. Un solo VPS DNS es punto único de fallo. | Control exacto por servicio contratado y alta disponibilidad de resolución DNS incluso durante mantenimientos de VPS 2. |
| **ADR-007** | **Ejecución de WP-CLI sin shell arbitrario (wrapper validado + usuario no-root del sitio)** | Ejecutar comandos de sistema con entradas del cliente (título, nombre de negocio) crea riesgo severo de Command Injection y escalada de privilegios. | Argumentos pasados como `argv` tipados, catálogo allowlist de temas/plugins y aislamiento por usuario Linux. |
| **ADR-008** | **Diseño IP-agnostico preparado para segunda IP de correo / nodo Mailu dedicado** | El MVP usa una sola IP pública en VPS 2, pero el crecimiento o segmentación de reputación requerirá aislar tráfico de correo en otra IP o servidor. | La tabla `servers` y las plantillas SPF/MX desacoplan la lógica de negocio de una IP fija, evitando refactorizaciones al escalar. |
| **ADR-009** | **WordPress Core y Plugins Base compartidos (read-only) + plugins propios del cliente** | Copiar WordPress completo por cada tenant duplica disco/OPcache y dificulta actualizar core y plugins base en bloque. Ver [ADR-009](ADR-009-wordpress-shared-core-and-base-plugins.md). | Alto ahorro de RAM/OPcache/disco, actualizaciones separadas de Core y plugins base con canales `canary`/`stable` y rollback desde el panel admin, manteniendo `wp-content/plugins/` escribible para plugins propios del cliente. |

---

## 11. Matriz de Riesgos Técnicos, Operativos y de Seguridad

| # | Riesgo | Probabilidad | Impacto | Mitigación Concreta |
| :--- | :--- | :---: | :---: | :--- |
| **R1** | **Bloqueo del puerto 25 o IP con mala reputación en VPS 2** | Alta | Crítico | Validación previa a compra/despliegue del VPS (puerto 25, PTR/rDNS, DNSBL). Preparación de relay/segunda IP como plan de contingencia. |
| **R2** | **Abuso de correo / spam por un cliente compromete la IP compartida** | Alta | Crítico | Cuotas estrictas por buzón, límites de envío hora/día en Rspamd/Mailu, bloqueo de cuentas comprometidas, SPF+DKIM+DMARC estrictos, monitoreo DNSBL y suspensión automática ante picos de rebotes. |
| **R3** | **Colisión de puertos/servicios entre CyberPanel y Mailu en VPS 2** | Media | Alto | Deshabilitar correo nativo de CyberPanel; OpenLiteSpeed en `80/443` haciendo proxy a Mailu Webmail (`127.0.0.1:8080`); Mailu en `25/465/587/993`. |
| **R4** | **Divergencia con PAY SOFIA (estados no enumerados en OpenAPI / falta de `/v1/reconciliation`)** | Media | Alto | Solicitar catálogo oficial de estados y confirmación de `/v1/reconciliation` antes de Fase 2; pruebas con sandbox/mocks; almacenar `provider_status` crudo + payload JSON para auditoría. |
| **R5** | **Doble reserva de subdominio o race condition al pagar** | Media | Medio | Índice parcial `UNIQUE` en PostgreSQL (`subdomain_reservations WHERE status='ACTIVE'`), locks distribuidos en Redis y verificación atómica `SELECT ... FOR UPDATE` al confirmar pago. |
| **R6** | **IDOR / acceso cruzado entre clientes (especialmente hacia Mailu con token global)** | Baja | Crítico | Verificación obligatoria de propiedad `resource.customer_id == current_customer.id` en capa de servicio/repositorio; nunca confiar en IDs del frontend; pruebas automatizadas negativas de IDOR en CI. |
| **R7** | **Inyección de comandos en WP-CLI o manipulación de archivos WordPress** | Baja | Crítico | Cero `shell=True`, argumentos estrictamente validados, catálogo cerrado de temas/plugins, ejecución como usuario aislado del sitio, `open_basedir` habilitado. |
| **R8** | **Fallo parcial a mitad del aprovisionamiento** | Media | Medio | Máquina de pasos idempotente en `provisioning_job_steps`, reintentos Celery con backoff, alertas en panel admin y botón de reintento seguro sin duplicar cobros ni recursos. |
| **R9** | **Exposición accidental de credenciales (PAY SOFIA `spk_...`, Mailu token, CyberPanel, PowerDNS)** | Baja | Crítico | Secretos solo en `.env`/vault del VPS 1 (excluidos de Git), redacción automática de cabeceras y passwords en logs, cifrado en reposo de credenciales temporales del wizard. |
| **R10** | **Caída de DNS por depender de un solo VPS** | Media | Alto | DNS secundario externo con `AXFR + TSIG` desde el lanzamiento de producción. |

---

## 12. Plan de Implementación por Fases (Entregables Verificables)

| Fase | Alcance Principal | Entregables Verificables y Pruebas |
| :--- | :--- | :--- |
| **Fase 0** *(Actual)* | Auditoría, arquitectura, contratos, ADRs, riesgos y plan. | Este blueprint aprobado por el cliente/producto. Cero código de producción modificado. |
| **Fase 1 — Núcleo Comercial** | Inicialización Git, esqueleto FastAPI + Next.js, PostgreSQL + Alembic (modelo completo), Auth JWT + Argon2id + RBAC, Clientes, Planes administrables, Buscador/Validador/Reserva temporal de subdominios con expiración, Pedidos `PENDING_PAYMENT`, Panel básico cliente/admin. | Migraciones Alembic limpias, seed de planes y subdominios reservados, tests unitarios/integración (incluyendo anti-IDOR y concurrencia de reservas), UI funcional de selección de plan + subdominio + registro. |
| **Fase 2 — Integración PAY SOFIA** | Módulo `integrations/pay_sofia/`, creación de órdenes con `Idempotency-Key`, redirección a `checkout_url`, página `/payment/result`, verificación real `GET /v1/payment-orders/{id}`, reintentos (`/attempts`), cancelación (`/cancel`), reembolsos admin (`/refunds`), Celery Beat de sincronización controlada de pagos pendientes. | Suite de pruebas con mocks basados en el OpenAPI 3.1.0 real (cero cobros reales), validación de importes/moneda/organización, pruebas de idempotencia y protección RBAC en reembolsos. |
| **Fase 3 — Wizard de Configuración** | Flujo post-pago (habilitado únicamente si pedido = `PAID`), configuración WordPress (datos del negocio, tema allowlist, contacto), configuración de correo (buzones, alias, cuotas validadas contra `plan_features`), persistencia cifrada y reanudación de wizard incompleto, pantalla de resumen y confirmación. | Tests de validación de cuotas/límites, cifrado y purga de secretos temporales, tests E2E del wizard con abandono y reanudación. |
| **Fase 4 — Aprovisionamiento Automático** | Integraciones `powerdns`, `cyberpanel`, `wordpress` (WP-CLI wrapper) y `mailu`; orquestador Celery idempotente por pasos (`provisioning_job_steps`), extracción y publicación de DKIM, emisión SSL, verificadores reales (DNS, HTTP WP, SMTP/IMAP), notificación al cliente y vista de estado en panel cliente/admin. | Pruebas completas de la saga con mocks/simuladores de VPS 2 (éxito completo, fallo en paso intermedio y recuperación idempotente sin duplicados). |
| **Fase 5 — Seguridad, Reputación y Operación** | Rate limiting NGINX/FastAPI, límites de envío de correo y detección de abuso/rebotes, suspensión/reactivación manual y por mora con política de retención, auditoría completa, backups cifrados automatizados, monitoreo de VPS 1/VPS 2 (CPU, RAM, disco, DNSBL) y alertas en panel admin. | Tests de seguridad (IDOR, rate-limit, RBAC, sanitización de logs), scripts de backup/restore verificados, panel administrativo operativo completo. |
| **Fase 6 — Despliegue en Producción (2 VPS)** | Provisioning y hardening de VPS 1 y VPS 2 (previa autorización explícita), túnel WireGuard, DNS secundario externo, validación real puerto 25 / PTR / SPF / DKIM / DMARC / SSL / HTTPS / SMTP / IMAP, pruebas de humo en staging/producción y runbooks operativos. | Checklist de salida a producción 100% verificado, pruebas de entregabilidad de correo y documentación operativa final. |

---

## 13. Puntos de Confirmación Antes de Iniciar la Fase 1

Para avanzar con total precisión hacia la **Fase 1**, por favor confirma o ajusta los siguientes puntos:

1. **Aprobación de arquitectura y estructura raíz:** ¿Aprobamos esta arquitectura de 2 VPS (con WireGuard, OpenLiteSpeed en 80/443 y Mailu en 25/465/587/993) y crear la estructura (`frontend/`, `backend/`, `infrastructure/`, etc.) directamente en la raíz de `sofiaweb-saas/`?
2. **Catálogo de estados y `/v1/reconciliation` en PAY SOFIA:** ¿Dispones de la tabla exacta de valores `status` que retorna PAY SOFIA en `PaymentOrderOut` y `TransactionOut` (ej. `PENDING`, `PAID`, `APPROVED`, `EXPIRED`, `CANCELLED`, `REFUNDED`), y confirmar si `/v1/reconciliation` existe en otra versión o queda pendiente? *(Si aún no la tienes a mano, podemos arrancar Fase 1 y confirmarla antes de Fase 2).*
3. **Planes comerciales iniciales (seed):** ¿Deseas que carguemos en Fase 1 un catálogo inicial de ejemplo (ej. *Plan Correo*, *Plan Web WordPress*, *Plan Negocio Full* en `PEN`) totalmente editable desde el panel admin, o prefieres proporcionarnos los nombres, precios y cuotas exactas desde ahora?
4. **TTL de reserva temporal de subdominio:** Proponemos **30 minutos** para reserva pre-pago (extensible automáticamente mientras una orden `PENDING_PAYMENT` esté vigente y liberada al expirar/cancelarse). ¿Te parece adecuado?
