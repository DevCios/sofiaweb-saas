# Estado de implementación de GON.PE

Última revisión: 5 de diciembre de 2026. Este estado refleja el código del repositorio; no acredita una instalación o validación en servidores reales.

## Implementado en el repositorio

- Aplicación Next.js con páginas públicas, registro e inicio de sesión, checkout, resultado de pago, dashboard de cliente, wizard y panel administrativo.
- Backend FastAPI con autenticación y roles, clientes, planes, reservas de subdominios, pedidos, integración PAY SOFIA, webhook y sincronización periódica.
- Wizard con modalidad de sitio WordPress o sitio estático propio, correo, cifrado de secretos temporales y límites de plan.
- Orquestación Celery por pasos para DNS, CyberPanel, WordPress o publicación estática, Mailu, DKIM, SSL y verificaciones.
- Operaciones administrativas para servicios, auditoría, salud de servidores, backups y reputación DNSBL.
- Releases compartidos de WordPress Core y plugins base con canales canary/stable y rollback.
- Docker Compose de VPS 1, configuraciones de VPS 2, firewall, WireGuard, respaldos y runbooks.

## Corregido en esta revisión

- El ejemplo de entorno de VPS 1 ahora apunta el frontend a la API pública de producción.
- El staging de WordPress Core prepara permisos para que WP-CLI escriba como el usuario de releases.
- El backup de VPS 2 incorpora `/opt/gonpe/wp-releases`, requerido por enlaces compartidos de los tenants.
- El runner reemplaza directorios de Core locales de instalaciones antiguas al migrarlas al layout compartido y los restaura si el enlace falla.
- Las dependencias del frontend fijan PostCSS corregido; `npm audit` reporta cero vulnerabilidades.
- El paso final del aprovisionamiento ya no afirma falsamente que notificó al cliente.
- El registro incorpora Cloudflare Turnstile con validación del token en el backend, verificación de acción/hostname configurable y rechazo seguro si el proveedor no responde.
- La gestión de clientes permite suspender y reactivar cuentas; el acceso se bloquea en inicio, renovación y solicitudes autenticadas.
- El panel de planes permite editar servicios incluidos y características publicadas, conservando las claves de límites usadas por aprovisionamiento.
- El wizard admite ZIPs estáticos validados con `index.html` en raíz; el runner de VPS 2 rechaza rutas inseguras, enlaces simbólicos y archivos ejecutables del servidor, y publica bajo el usuario CyberPanel del tenant.

## Pendiente antes de producción

- Levantar y validar los servicios reales de VPS 1 y VPS 2, WireGuard, DNS autoritativo/secundario, TLS, puertos de correo y credenciales de proveedores.
- Ejecutar y aprobar la suite de backend/frontend y las pruebas end-to-end con proveedores simulados.
- Configurar claves reales de Cloudflare Turnstile para `gon.pe` en producción y reconstruir el frontend; el compose local usa claves ficticias oficiales que siempre permiten el desafío y no protegen contra bots reales.
- Conectar una notificación real al cliente. El paso `finalize_and_notify_customer` activa el servicio, pero actualmente no envía correo ni otra notificación.
- Añadir una prueba real de conectividad SMTP/IMAP. La verificación actual confirma que los buzones existen y están habilitados en Mailu, pero no prueba esos protocolos.
- Probar restauración de backups y documentar recuperación del árbol de releases compartidos.
- Completar validaciones de seguridad y operación para producción, incluyendo credenciales, DNS, entregabilidad y políticas de retención.
- En VPS 2, instalar el publicador con el bootstrap actualizado y validar la propiedad real de `public_html` para el usuario CyberPanel antes de aceptar cargas de clientes.

## Entorno local

El stack local usa `docker-compose.yml` junto con `docker-compose.local.yml` en `infrastructure/vps1`; publica frontend/API en puertos 3000/8000 y evita depender de certificados TLS locales. También inicia `infrastructure/vps2/local-mock`, un simulador de las APIs PowerDNS, CyberPanel, Mailu y WP Runner. Este simulador permite ejercitar el orquestador, pero no instala esos servicios reales ni valida el correo/DNS público. La base está migrada y sembrada con cuatro planes y un admin de desarrollo. Turnstile usa claves de prueba oficiales solo en este compose local.
