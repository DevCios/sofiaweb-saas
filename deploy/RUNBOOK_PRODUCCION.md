# GON.PE — Runbook de Despliegue y Operación en Producción (2 VPS)

> **Regla operativa:** Ningún paso destructivo ni cambio en servidores reales debe ejecutarse sin ventana autorizada y respaldo previo verificado.

---

## 1. Pre-flight obligatorio en VPS 2 (ANTES de instalar servicios)

Ejecutar en VPS 2 (Ubuntu 22.04/24.04 LTS limpio):

```bash
chmod +x scripts/preflight_vps2.sh
./scripts/preflight_vps2.sh
```

Verificar antes de continuar:
1. Puerto `25` saliente y entrante **abiertos** por el proveedor.
2. **PTR / rDNS** de la IP pública de VPS 2 configurado hacia `mail.gon.pe`.
3. IP **limpia** en Spamhaus, Barracuda, SpamCop y SORBS.
4. Proveedor de **DNS secundario externo** listo (`ns2.gon.pe` vía AXFR + TSIG).

---

## 2. Canal Privado WireGuard (VPS 1 <-> VPS 2)

1. Generar claves en ambos VPS: `wg genkey | tee private.key | wg pubkey > public.key` y `wg genpsk > psk.key`.
2. Copiar y completar:
   - VPS 1: `infrastructure/vps1/wireguard/wg0.conf.example` -> `/etc/wireguard/wg0.conf` (`10.50.0.1/24`)
   - VPS 2: `infrastructure/vps2/wireguard/wg0.conf.example` -> `/etc/wireguard/wg0.conf` (`10.50.0.2/24`)
3. Activar en ambos nodos:
   ```bash
   chmod 600 /etc/wireguard/wg0.conf
   systemctl enable --now wg-quick@wg0
   ping -c 3 10.50.0.2   # desde VPS 1
   ```
4. Aplicar reglas de firewall:
   - VPS 1: `ADMIN_SSH_CIDR=<tu_ip>/32 bash infrastructure/vps1/ufw_vps1.sh`
   - VPS 2: `ADMIN_SSH_CIDR=<tu_ip>/32 SECONDARY_DNS_IP=<ip_ns2> bash infrastructure/vps2/ufw_vps2.sh`

---

## 3. Despliegue de VPS 2 (Data Plane)

1. **CyberPanel + OpenLiteSpeed + MariaDB:**
   - Instalar CyberPanel **deshabilitando/deteniendo Postfix, Dovecot y RainLoop nativos** (`systemctl disable --now postfix dovecot`) para evitar colisiones con Mailu en `25/465/587/993`.
   - Habilitar API en CyberPanel solo para el usuario admin técnico (el puerto `8090` queda bloqueado públicamente y accesible solo por `wg0` desde `10.50.0.1`).
   - Configurar reverse proxy en OpenLiteSpeed para `https://mail.gon.pe` hacia `http://127.0.0.1:8080` (webmail Mailu) y sincronizar el certificado TLS a `/mailu/certs/`.
2. **PowerDNS Authoritative (`gon.pe.`):**
   - Aplicar `infrastructure/vps2/powerdns/pdns.conf.example` -> `/etc/powerdns/pdns.conf`.
   - Crear zona `gon.pe.` con registros base (`SOA`, `NS ns1.gon.pe.`, `NS ns2.gon.pe.`, `A gon.pe. -> IP_VPS1`, `A mail.gon.pe. -> IP_VPS2`).
   - Configurar `AXFR + TSIG` con el proveedor de DNS secundario externo y verificar transferencia.
3. **Mailu Docker Multi-dominio:**
   - Copiar `infrastructure/vps2/mailu/mailu.env.example` -> `/mailu/mailu.env` y completar `SECRET_KEY` y `API_TOKEN`.
   - Levantar con `VPS2_PUBLIC_IPV4=<IP_VPS2> docker compose -f infrastructure/vps2/mailu/docker-compose.yml up -d`.
   - Confirmar que `/api/v1` responde solo en `http://10.50.0.2:8444/api/v1/` (nunca en la IP pública).
4. **WP-CLI Runner seguro y WordPress Compartido (ADR-009):**
   - Instalar `infrastructure/vps2/wp-runner/` en `/opt/gonpe-wp-runner` y crear su entorno virtual Python (`python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`).
   - Ejecutar el bootstrap de releases compartidos y el publicador estático restringido:
     ```bash
     chmod +x /opt/gonpe-wp-runner/setup_shared_releases.sh
     bash /opt/gonpe-wp-runner/setup_shared_releases.sh
     ```
   - Configurar `/etc/gonpe/wp-runner.env` con `WP_RUNNER_API_TOKEN` (y opcionalmente `WP_RELEASES_BASE_DIR=/opt/gonpe/wp-releases`, `WP_RELEASE_SYSTEM_USER=gonpe_rel`).
   - En OpenLiteSpeed / PHP, asegurar que `open_basedir` permita lectura sobre `/opt/gonpe/wp-releases`.
   - Instalar e iniciar `gonpe-wp-runner.service` escuchando únicamente en `10.50.0.2:8450`.
   - El bootstrap prepara `/opt/gonpe/static-staging` y `/usr/local/bin/gonpe-static-publish`. El wizard acepta ZIP de hasta 25 MB con `index.html` en la raíz, solo archivos estáticos (HTML/CSS/JS/recursos), hasta 100 MB expandido; no permite PHP, scripts de servidor, archivos ocultos ni enlaces simbólicos.
   - Antes de habilitar clientes, confirma que el `public_html` creado por CyberPanel queda propiedad del usuario del sitio. El publicador comprueba esa propiedad y reemplaza el docroot de forma atómica.

---

## 4. Despliegue de VPS 1 (Control Plane)

1. Copiar `infrastructure/vps1/.env.example` -> `infrastructure/vps1/.env` y definir secretos fuertes (`POSTGRES_PASSWORD`, `REDIS_PASSWORD`, `JWT_SECRET_KEY`, `WIZARD_ENCRYPTION_KEY`, credenciales de VPS 2 sobre `10.50.0.2`, `PAY_SOFIA_API_TOKEN`, `PAY_SOFIA_WEBHOOK_SECRET`).
2. Emitir certificado TLS inicial para `gon.pe` y `www.gon.pe` con Certbot (`/etc/letsencrypt/live/gon.pe/`).
3. Levantar stack completo:
   ```bash
   cd infrastructure/vps1
   docker compose up -d --build
   docker exec gonpe_backend alembic upgrade head
   docker exec -e SEED_ADMIN_EMAIL=admin@gon.pe -e SEED_ADMIN_PASSWORD='<CLAVE_FUERTE>' gonpe_backend python -m app.db.seed
   docker exec gonpe_backend pytest -v
   ```
4. Verificar que PostgreSQL (`5432`) y Redis (`6379`) **no tienen puertos publicados** (`ss -tulnp`).
5. Ingresar al Panel Administrativo (`https://gon.pe/admin` → **WordPress & Plugins**) y ejecutar el primer **Preparar + Promover** de WordPress Core y los plugins base en `stable` antes de aprovisionar clientes.

---

## 5. Alta Oficial de GON.PE en PAY SOFIA (`pay-01 --code gonpe`)

Entregar al equipo de PAY SOFIA (fuera de repositorios públicos):
- **IP pública fija de VPS 1** (para lista blanca de `/v1/*`).
- **Dominio HTTPS de `return_url`:** `https://gon.pe/payment/result`
- **URL HTTPS de webhooks (`X-Sofia-Signature`):** `https://gon.pe/api/v1/webhooks/pay-sofia`
- **Permisos requeridos:** `orders:write` + `refunds:write` (restringido en GON.PE solo a roles `ADMIN` / `SUPER_ADMIN`).
- Guardar `spk_...` y `events_secret` recibidos por canal seguro exclusivamente en `infrastructure/vps1/.env`.

---

## 6. Validación Post-Despliegue y Reputación de Correo

1. Ejecutar validador automatizado:
   ```bash
   python3 scripts/validate_production.py --platform-host gon.pe --mail-host mail.gon.pe
   ```
2. Registrar `gon.pe` en **Google Postmaster Tools** y la IP de VPS 2 en **Microsoft SNDS**.
3. Programar cron de backups cifrados y telemetría:
   - VPS 1: `0 3 * * * /opt/gonpe/infrastructure/backups/backup_vps1.sh`
   - VPS 2: `30 3 * * * /opt/gonpe/infrastructure/backups/backup_vps2.sh`
   - Ambos VPS: `*/5 * * * * /opt/gonpe/infrastructure/monitoring/heartbeat_agent.sh`

---

## 7. Escalado a Segunda IP Dedicada de Correo (Sin Reconstruir)

1. Asignar IPv4 secundaria en VPS 2 (`IP_VPS2_MAIL_2`) y configurar su `PTR/rDNS` hacia `mail2.gon.pe`.
2. Configurar en `/mailu/overrides/postfix/postfix.cf`: `smtp_bind_address = <IP_VPS2_MAIL_2>`.
3. Actualizar `mail_outbound_ipv4` del servidor `VPS2_HOSTING` vía heartbeat/admin API y actualizar la plantilla SPF (`ip4:<IP_VPS2_MAIL_2>`) en PowerDNS.

---

## 8. Restauración ante Desastres (DRP)

```bash
# Descifrar y restaurar PostgreSQL en VPS 1:
openssl enc -d -aes-256-cbc -pbkdf2 -iter 100000 -pass env:BACKUP_PASSPHRASE \
  -in gonpe_pg_<TS>.sql.gz.enc | gunzip | docker exec -i gonpe_postgres psql -U gonpe -d gonpe
```
