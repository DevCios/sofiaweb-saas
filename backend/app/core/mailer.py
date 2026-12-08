import asyncio
from email.message import EmailMessage
import logging
import smtplib

from app.core.config import settings

logger = logging.getLogger(__name__)


def _send_email_sync(
    *,
    to_email: str,
    subject: str,
    text_body: str,
    html_body: str | None = None,
) -> bool:
    host = settings.SMTP_HOST.strip()
    if not host:
        return False

    msg = EmailMessage()
    msg["From"] = f"{settings.SMTP_FROM_NAME} <{settings.SMTP_FROM_EMAIL}>"
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(text_body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    with smtplib.SMTP(host, settings.SMTP_PORT, timeout=15) as smtp:
        if settings.SMTP_USE_TLS:
            smtp.starttls()
        if settings.SMTP_USER.strip() and settings.SMTP_PASSWORD:
            smtp.login(settings.SMTP_USER.strip(), settings.SMTP_PASSWORD)
        smtp.send_message(msg)
    return True


async def send_email(
    *,
    to_email: str,
    subject: str,
    text_body: str,
    html_body: str | None = None,
) -> bool:
    """Sends a transactional email via configured SMTP without blocking the event loop."""
    if not settings.SMTP_HOST.strip():
        return False
    try:
        return await asyncio.to_thread(
            _send_email_sync,
            to_email=to_email,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
        )
    except Exception:
        logger.exception("Error enviando correo transaccional a %s", to_email)
        return False


async def send_password_reset_email(*, to_email: str, full_name: str, reset_url: str) -> bool:
    subject = f"{settings.APP_NAME} — Restablecer tu contraseña"
    text_body = (
        f"Hola {full_name},\n\n"
        f"Recibimos una solicitud para restablecer la contraseña de tu cuenta en {settings.APP_NAME}.\n"
        f"Haz clic en el siguiente enlace (válido por {settings.PASSWORD_RESET_EXPIRE_MINUTES} minutos):\n\n"
        f"{reset_url}\n\n"
        "Si no solicitaste este cambio, puedes ignorar este mensaje con total seguridad.\n"
    )
    html_body = (
        f"<p>Hola <strong>{full_name}</strong>,</p>"
        f"<p>Recibimos una solicitud para restablecer la contraseña de tu cuenta en <strong>{settings.APP_NAME}</strong>.</p>"
        f'<p><a href="{reset_url}" style="display:inline-block;padding:10px 18px;background:#4f46e5;color:#ffffff;text-decoration:none;border-radius:8px;font-weight:600;">Restablecer contraseña</a></p>'
        f"<p style='font-size:12px;color:#64748b;'>Este enlace caduca en {settings.PASSWORD_RESET_EXPIRE_MINUTES} minutos y es de un solo uso. Si no solicitaste este cambio, ignora este correo.</p>"
    )
    return await send_email(
        to_email=to_email,
        subject=subject,
        text_body=text_body,
        html_body=html_body,
    )


async def send_provisioning_completed_email(
    *,
    to_email: str,
    full_name: str,
    subdomain_fqdn: str,
    includes_hosting: bool,
    site_mode: str = "WORDPRESS",
    wp_admin_user: str | None = None,
    mailboxes: list[str] | None = None,
) -> bool:
    panel_url = f"{settings.PUBLIC_APP_URL.rstrip('/')}/dashboard"
    subject = f"¡Tu servicio {subdomain_fqdn} ya está activo! — {settings.APP_NAME}"
    lines = [
        f"Hola {full_name},",
        "",
        f"Tu servicio para {subdomain_fqdn} terminó de instalarse y ya se encuentra ACTIVO con certificado SSL HTTPS.",
        "",
    ]
    if includes_hosting:
        lines.append(f"- Sitio web: https://{subdomain_fqdn}")
        if site_mode != "STATIC":
            lines.append(f"- Panel WordPress: https://{subdomain_fqdn}/wp-admin")
            if wp_admin_user:
                lines.append(f"- Usuario WordPress: {wp_admin_user}")
    if mailboxes:
        lines.append("- Webmail corporativo: https://mail.gon.pe/webmail")
        lines.append(f"- Buzones activos: {', '.join(mailboxes)}")
        lines.append("- IMAP: mail.gon.pe (puerto 993 SSL) | SMTP: mail.gon.pe (puerto 587 STARTTLS)")
    lines.extend(["", f"Gestiona tus servicios en cualquier momento desde: {panel_url}", ""])
    text_body = "\n".join(lines)

    html_items: list[str] = []
    if includes_hosting:
        html_items.append(f'<li><strong>Sitio web:</strong> <a href="https://{subdomain_fqdn}">https://{subdomain_fqdn}</a></li>')
        if site_mode != "STATIC":
            html_items.append(
                f'<li><strong>Panel WordPress:</strong> <a href="https://{subdomain_fqdn}/wp-admin">https://{subdomain_fqdn}/wp-admin</a>'
                + (f" (usuario: <code>{wp_admin_user}</code>)" if wp_admin_user else "")
                + "</li>"
            )
    if mailboxes:
        html_items.append('<li><strong>Webmail:</strong> <a href="https://mail.gon.pe/webmail">https://mail.gon.pe/webmail</a></li>')
        html_items.append(f"<li><strong>Buzones:</strong> {', '.join(mailboxes)}</li>")
        html_items.append("<li><strong>IMAP / SMTP:</strong> <code>mail.gon.pe</code> (IMAP 993 SSL · SMTP 587 STARTTLS)</li>")

    html_body = (
        f"<p>Hola <strong>{full_name}</strong>,</p>"
        f"<p>Tu servicio <strong>{subdomain_fqdn}</strong> ya está instalado y activo con HTTPS.</p>"
        f"<ul>{''.join(html_items)}</ul>"
        f'<p><a href="{panel_url}" style="display:inline-block;padding:10px 18px;background:#4f46e5;color:#ffffff;text-decoration:none;border-radius:8px;font-weight:600;">Ir a mi panel GON.PE</a></p>'
    )
    return await send_email(
        to_email=to_email,
        subject=subject,
        text_body=text_body,
        html_body=html_body,
    )
