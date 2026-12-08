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

### 2.1 DNS autoritativo de staging en ambos VPS (sin delegar el dominio)

Este flujo prepara `ns1.gon.pe` en VPS 2 y `ns2.gon.pe` como secundario en VPS 1. No cambia nameservers ni glue en AQPhost. La zona solo será visible públicamente cuando se complete esa delegación.

1. En VPS 2, aplicar zona y permitir consultas DNS públicas:
   ```bash
   sudo bash /home/deployer/stage_primary_zone.sh
   sudo ufw allow 53/tcp
   sudo ufw allow 53/udp
   ```
   El script publica para staging los A de `gon.pe`, `www`, `ns1`, `ns2`, `mail`, MX, SPF de prueba y DMARC en monitoreo. El correo público sigue pendiente de DNS delegado, TLS y desbloqueo del puerto 25 por Linode.
2. Desde PowerShell, copiar `infrastructure/vps1/powerdns/install_secondary.sh` a VPS 1 y ejecutarlo con sudo. Instala PowerDNS con backend SQLite, configura zona secundaria y abre TCP/UDP 53:
   ```powershell
   scp infrastructure/vps1/powerdns/install_secondary.sh deployer@172.234.207.92:/home/deployer/
   ssh -t deployer@172.234.207.92 "sudo bash /home/deployer/install_secondary.sh"
   ```
3. Validar antes de modificar nameservers/glue en el registrador:
   ```bash
   dig @172.233.217.253 gon.pe SOA +norecurse
   dig @172.234.207.92 gon.pe SOA +norecurse
   dig @172.234.207.92 gon.pe NS +norecurse
   ```
   Ambos SOA deben indicar `ns1.gon.pe.` y seriales iguales. La zona debe listar `ns1.gon.pe`/`ns2.gon.pe`; verificarla con `pdnsutil zone check gon.pe` en VPS 2 (PowerDNS 5.x) y `pdnsutil check-zone gon.pe` en VPS 1 (PowerDNS 4.8).
4. Solo después de validar ambos servidores, registrar en AQPhost los nameservers `ns1.gon.pe` (`172.233.217.253`) y `ns2.gon.pe` (`172.234.207.92`) y sus glue/hosts, y cambiar la delegación. Aún no se debe hacer ese paso para las pruebas actuales.

El AXFR de esta etapa restringe por IP pública de VPS 1 y viaja entre los dos VPS. Antes de producción, añadir TSIG, comprobar AXFR/NOTIFY desde fuera de la red y preferir un secundario DNS de otro proveedor para evitar un punto de fallo compartido.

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
   - Para staging sin compra de dominio, copiar `infrastructure/vps2/mailu/mailu.env.example` a `/mailu/mailu.env`, generar secretos nuevos y dejar `DOMAIN=prueba.test`, `HOSTNAMES=mail.prueba.test`.
   - Copiar también `infrastructure/vps2/mailu/docker-compose.yml` a `/mailu/docker-compose.yml`; crear los directorios persistentes bajo `/mailu/`.
   - Generar un certificado autofirmado de pruebas para `mail.prueba.test` en `/mailu/certs/cert.pem` y `/mailu/certs/key.pem`. No usarlo para correo público.
   - Para el primer arranque de staging, copia `docker-compose.yml`, `mailu.env.example` y `stage.sh` al home de `deployer` en VPS2 y ejecuta `sudo bash stage.sh`. El script genera secretos locales si aún están en placeholder, crea un certificado autofirmado y levanta el compose sin abrir puertos de correo al público.
   - Mailu 2024.06 requiere un resolver DNSSEC; el compose incluye Unbound en `192.168.203.254`.
   - En pruebas, usar `MAIL_BIND_ADDRESS=127.0.0.1`. Docker publica puertos fuera del recorrido de UFW, por lo que solo cambiar a la IP pública cuando se quiera exponer SMTP/IMAP y el proveedor/DNS estén listos.
   - Levantar con `docker compose --env-file /mailu/mailu.env -f /mailu/docker-compose.yml up -d`.
   - Confirmar que `/api/v1` responde solo en `http://10.50.0.2:8444/api/v1/` (nunca en la IP pública).
   - Para producción, `MAIL_BIND_ADDRESS` debe ser la IPv4 pública de VPS 2 solo después de confirmar que Linode habilitó SMTP entrante/saliente. Mantener 25/465/587/993 publicados por Docker; UFW por sí solo no los filtra.
   - El registro `A mail.gon.pe` debe apuntar a VPS 2 y el `PTR` de esa misma IPv4 debe resolver a `mail.gon.pe`. El certificado web de `mail.gon.pe` debe incluir ese hostname.
   - No publicar el panel/API de Mailu en 443. OpenLiteSpeed debe ser el único proceso web que escucha públicamente en 80/443. El script `infrastructure/vps2/mailu/configure_ols_proxy.sh` crea el vhost separado `mail.gon.pe`, bloquea `/admin` y `/api` en el host público, pasa HTTPS al backend local `127.0.0.1:8080`, conserva una copia de reversión bajo `/root/` y deshabilita el overlay anterior que publicaba 443 desde Docker. La [guía oficial de OpenLiteSpeed](https://docs.openlitespeed.org/config/reverseproxy/) describe la aplicación externa y el contexto proxy.
   - El script `infrastructure/vps2/mailu/setup_cert_renewal.sh` instala Certbot con webroot en OpenLiteSpeed, obtiene el certificado de `mail.gon.pe`, lo sincroniza a `/mailu/certs/` y configura un deploy hook más `certbot.timer` para renovarlo. Verificar `systemctl is-active certbot.timer` y `openssl x509 -in /mailu/certs/cert.pem -noout -checkhost mail.gon.pe -enddate`.
4. **WP-CLI Runner seguro y WordPress Compartido (ADR-009):**
   - Copiar `infrastructure/vps2/wp-runner/` a `/home/deployer/gonpe-wp-runner/` y ejecutar `sudo bash /home/deployer/gonpe-wp-runner/install_runner.sh`. El instalador verifica WP-CLI por SHA-512, configura el entorno virtual, prepara el árbol de releases y crea un token aleatorio root-only si todavía no existe.
   - Ejecutar el bootstrap de releases compartidos y el publicador estático restringido:
     ```bash
     chmod +x /opt/gonpe-wp-runner/setup_shared_releases.sh
     bash /opt/gonpe-wp-runner/setup_shared_releases.sh
     ```
   - Configurar `/etc/gonpe/wp-runner.env` con `WP_RUNNER_API_TOKEN` (y opcionalmente `WP_RELEASES_BASE_DIR=/opt/gonpe/wp-releases`, `WP_RELEASE_SYSTEM_USER=gonpe_rel`).
   - El helper monta las releases como solo lectura en `/home/<tenant>/.gonpe-shared-releases` para respetar `restrained 1`. El servicio `gonpe-wp-shared-mounts.service`, instalado por el bootstrap, restaura esos montajes al arrancar y evita modificar `/etc/fstab` durante cada aprovisionamiento. Verificar que `open_basedir` permita lectura bajo `/home/<tenant>/`.
   - Instalar e iniciar `gonpe-wp-runner.service` escuchando únicamente en `10.50.0.2:8450`.
   - Antes de habilitar pedidos, verificar en VPS 2 que `systemctl is-active gonpe-wp-runner` responda `active`, que `ss -lntp` muestre `10.50.0.2:8450` (no `0.0.0.0:8450`) y que `curl http://10.50.0.2:8450/health` responda `{"status":"ok","service":"gonpe-wp-runner"}` desde VPS 1.
   - Sincronizar el valor de `WP_RUNNER_API_TOKEN` entre `/etc/gonpe/wp-runner.env` en VPS 2 y el entorno privado del backend de producción en VPS 1. No usar el runner real desde el overlay de staging, que está conectado al simulador `vps2-local`.
   - Instalar WP-CLI en `/usr/local/bin/wp` y comprobar `sudo -u gonpe-runner sudo -n -u <usuario-de-sitio> /usr/local/bin/wp --info` antes de preparar Core/Plugins desde el panel. El runner no crea el servicio por sí solo: si `/opt/gonpe-wp-runner` o la unidad systemd no existen, WordPress aún no está aprovisionable.
   - Para dejar listas las versiones estables iniciales en VPS 2, copiar y ejecutar `infrastructure/vps2/wp-runner/prepare_stable_releases.sh`. Prepara WordPress 7.1.5 en `es_MX` (paquete español disponible para esa versión) y los plugins base; solo actualiza los alias `stable`, sin tocar sitios de clientes existentes. Se conserva la zona horaria `America/Lima`. Revisar disponibilidad de `es_PE` al actualizar Core.
   - El bootstrap prepara `/opt/gonpe/static-staging` y `/usr/local/bin/gonpe-static-publish`. El wizard acepta ZIP de hasta 25 MB con `index.html` en la raíz, solo archivos estáticos (HTML/CSS/JS/recursos), hasta 100 MB expandido; no permite PHP, scripts de servidor, archivos ocultos ni enlaces simbólicos.
   - Antes de habilitar clientes, confirma que el `public_html` creado por CyberPanel queda propiedad del usuario del sitio. El publicador comprueba esa propiedad y reemplaza el docroot de forma atómica.

---

## 4. Despliegue de VPS 1 (Control Plane)

Para despliegues posteriores al primer checkout, usar `infrastructure/vps1/deploy_from_git.sh` desde VPS 1. El checkout debe ser limpio y autenticarse con una Deploy Key de GitHub con permisos de solo lectura. El `.env` de producción permanece fuera del control de versiones; el nombre del proyecto Compose se fija en `vps1` para conservar contenedores y volúmenes.

Bootstrap único en VPS 1:

```bash
sudo apt-get update && sudo apt-get install -y git
mkdir -p ~/.ssh && chmod 700 ~/.ssh
ssh-keygen -t ed25519 -N '' -f ~/.ssh/gonpe_github_deploy -C gonpe-vps1-readonly
cat ~/.ssh/gonpe_github_deploy.pub
```

Agrega la clave pública en GitHub → `DevCios/sofiaweb-saas` → **Settings → Deploy keys → Add deploy key**, sin habilitar escritura. Luego configura SSH y clona:

```bash
cat >> ~/.ssh/config <<'EOF'
Host github-gonpe
  HostName github.com
  User git
  IdentityFile ~/.ssh/gonpe_github_deploy
  IdentitiesOnly yes
EOF
chmod 600 ~/.ssh/config
git clone git@github-gonpe:DevCios/sofiaweb-saas.git /home/deployer/gonpe-git
cp /home/deployer/gonpe-production/infrastructure/vps1/.env /home/deployer/gonpe-git/infrastructure/vps1/.env
chmod 600 /home/deployer/gonpe-git/infrastructure/vps1/.env
```

Después de que el dueño publique un commit en `main`, desplegar en VPS 1 con:

```bash
bash /home/deployer/gonpe-git/infrastructure/vps1/deploy_from_git.sh
```

1. Copiar `infrastructure/vps1/.env.example` -> `infrastructure/vps1/.env` y definir secretos fuertes (`POSTGRES_PASSWORD`, `REDIS_PASSWORD`, `JWT_SECRET_KEY`, `WIZARD_ENCRYPTION_KEY`, credenciales de VPS 2 sobre `10.50.0.2`, `LINODE_API_TOKEN`, `PAY_SOFIA_API_TOKEN`, `PAY_SOFIA_WEBHOOK_SECRET`). Para la zona delegada a Linode, mantener `DNS_PROVIDER=linode`; el token debe tener permisos DNS de lectura/escritura únicamente y cubrir la zona `gon.pe` (ID `3803922`). El token no debe pegarse en chats ni guardarse en el repositorio.
   - Define `CORS_ORIGINS` con `https://gon.pe` y `https://www.gon.pe` para admitir ambos orígenes durante la redirección canónica.
   - La zona pública debe conservar `A gon.pe` y `A www` hacia VPS 1 (`172.234.207.92`), `A mail` hacia VPS 2 (`172.233.217.253`) y `MX gon.pe` con prioridad 10 a `mail.gon.pe`. El aprovisionador crea para cada cliente `A <cliente>` hacia VPS 2 y los registros MX/SPF/DMARC/DKIM bajo `<cliente>.gon.pe`.
2. Emitir certificado TLS inicial para `gon.pe` y `www.gon.pe` con Certbot (`/etc/letsencrypt/live/gon.pe/`).
   - En producción, `www.gon.pe` redirige con HTTP 301 a `https://gon.pe` conservando ruta y parámetros. Mantén ambos nombres en DNS y en el certificado TLS.
3. Levantar stack completo:
   ```bash
   cd infrastructure/vps1
   docker compose up -d --build
   docker exec gonpe_backend alembic upgrade head
   docker exec -e SEED_ADMIN_EMAIL=admin@gon.pe -e SEED_ADMIN_PASSWORD='<CLAVE_FUERTE>' gonpe_backend python -m app.db.seed
   docker exec gonpe_backend pytest -v
   ```
   La migración de marca crea los ajustes globales de esta instalación. El logo subido desde **Admin → Marca y apariencia** se conserva en el volumen Docker `branding_data`; no se debe eliminar al actualizar el stack y debe incluirse en los respaldos cifrados del VPS.
4. Verificar que PostgreSQL (`5432`) y Redis (`6379`) **no tienen puertos publicados** (`ss -tulnp`).
5. Ingresar al Panel Administrativo (`https://gon.pe/admin` → **WordPress & Plugins**) y ejecutar el primer **Preparar + Promover** de WordPress Core y los plugins base en `stable` antes de aprovisionar clientes.
6. En el asistente de cada pedido, el primer buzón propuesto es `info@<cliente>.gon.pe`; el usuario puede editarlo o añadir buzones dentro del límite del plan. Mailu y sus registros DNS se crean durante el aprovisionamiento posterior a la confirmación del pago.

### 4.1 Staging del panel en VPS 1 (sin DNS público ni pagos reales)

Para probar mientras la delegación de `gon.pe` sigue pendiente, usar `docker-compose.staging.yml`. Este overlay publica frontend y API solo en `127.0.0.1`, usa las claves oficiales de prueba de Turnstile y el simulador local de VPS 2. No crea sitios reales ni procesa pagos.

```bash
# En /home/deployer/gonpe-staging, después de extraer el código:
bash infrastructure/vps1/bootstrap_staging_env.sh
sudo bash infrastructure/vps1/install_docker_staging.sh
```

El instalador usa los paquetes Ubuntu `docker.io` y `docker-compose-v2`, construye las imágenes secuencialmente, levanta la base, Redis, API, frontend y simulador, y aplica las migraciones. El VPS1 actual tiene 1 GiB de RAM; el build puede tardar o quedarse sin memoria. No publiques 3000/8000 en UFW ni abras los puertos al público.

Para entrar al área administrativa de staging, crear una clave única con `sudo bash infrastructure/vps1/seed_staging_admin.sh`. Recuperarla directamente en PowerShell con `ssh -t deployer@172.234.207.92 "sudo cat /root/gonpe-staging-admin-password"`; no compartirla por el chat. La cuenta es `admin@gon.pe` y solo existe en la base aislada de staging.

Desde el equipo de administración, abrir un túnel:

```powershell
ssh -N -L 3000:127.0.0.1:3000 -L 8000:127.0.0.1:8000 deployer@172.234.207.92
```

Probar `http://localhost:3000`. Para detener staging sin borrar sus datos, desde el VPS ejecutar `sudo docker compose --project-name gonpe-staging --env-file infrastructure/vps1/.env -f infrastructure/vps1/docker-compose.yml -f infrastructure/vps1/docker-compose.staging.yml down` (no añadir `-v`).

### 4.2 Publicar temporalmente el staging en `https://gon.pe`

Mantén los nameservers actuales de AQPhost; no delegues la zona a PowerDNS todavía. En la administración DNS de AQPhost, crea o actualiza únicamente estos registros (elimina antes un CNAME conflictivo para `www` y cualquier AAAA de estos nombres):

| Tipo | Nombre | Valor | TTL |
| --- | --- | --- | --- |
| A | `@` | `172.234.207.92` | 300 |
| A | `www` | `172.234.207.92` | 300 |

No cambies MX ni los nameservers. Asegura además que el firewall de Linode y UFW permitan TCP 80/443 al VPS 1. Cuando ambos nombres resuelvan solo a esa IP y no tengan AAAA, copia `infrastructure/vps1/issue_staging_certificate.sh` al VPS 1 y ejecútalo con `sudo bash`; el script valida DNS antes de solicitar el certificado, pide un correo de renovación en la terminal y configura la renovación automática.

Luego copia `docker-compose.staging-public.yml`, `deploy_staging_public.sh` y `infrastructure/nginx/gonpe.staging.tls.conf` al árbol de staging y ejecuta `sudo bash infrastructure/vps1/deploy_staging_public.sh`. Esto publica el frontend de staging por 80/443, mantiene backend/DB/Redis aislados, apunta la API del navegador a `https://gon.pe/api/v1` y no activa pagos ni despliegues reales. El staging público debe retirarse antes de abrir ventas.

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
3. Programar cron de backups cifrados y telemetría. Antes de instalar el agente, configura dos secretos independientes (`HEARTBEAT_TOKEN_VPS1` y `HEARTBEAT_TOKEN_VPS2`) en `infrastructure/vps1/.env` y recrea el backend en VPS 1. Copia el script a `/opt/gonpe/infrastructure/monitoring/heartbeat_agent.sh` en ambos VPS. Crea `/etc/gonpe/heartbeat.env` con permisos `600` y valores específicos por nodo: `SERVER_CODE`, `GONPE_API_URL=https://gon.pe/api/v1`, `GONPE_PUBLIC_IPV4` y el `GONPE_HEARTBEAT_TOKEN` correspondiente. En VPS 2, agrega `GONPE_MAIL_OUTBOUND_IPV4=172.233.217.253` solo si esa es la IP real de salida SMTP. El agente usa el endpoint dedicado de heartbeat y no un JWT de administrador. Ejecuta una vez manualmente y confirma `HEALTHY` en el panel antes de programar el cron.

   Cron de backups cifrados y telemetría:
   - VPS 1: `0 3 * * * /opt/gonpe/infrastructure/backups/backup_vps1.sh`
   - VPS 2: `30 3 * * * /opt/gonpe/infrastructure/backups/backup_vps2.sh`
   - Ambos VPS (root, cargando antes las variables root-only de `/etc/gonpe/heartbeat.env`): `*/5 * * * * set -a; . /etc/gonpe/heartbeat.env; set +a; /opt/gonpe/infrastructure/monitoring/heartbeat_agent.sh`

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
