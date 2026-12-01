#!/usr/bin/env python3
"""Post-deployment validation script for GON.PE (VPS 1 + VPS 2).

Validates:
- HTTPS TLS certificate & days remaining for primary domain and sample client subdomain
- Backend /health endpoint
- SMTP Submission STARTTLS (:587) & IMAPS TLS (:993) on mail.gon.pe
"""

import argparse
from datetime import datetime, timezone
import imaplib
import smtplib
import socket
import ssl
import sys
import urllib.request


def check_https_cert(host: str, port: int = 443) -> tuple[bool, str]:
    ctx = ssl.create_default_context()
    try:
        with socket.create_connection((host, port), timeout=10) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as ssock:
                cert = ssock.getpeercert()
                not_after = datetime.strptime(cert["notAfter"], "%b %d %H:%M:%S %Y %Z").replace(
                    tzinfo=timezone.utc
                )
                days_left = (not_after - datetime.now(timezone.utc)).days
                return days_left > 7, f"TLS válido ({days_left} días restantes)"
    except Exception as exc:
        return False, f"Error TLS: {exc}"


def check_health(base_url: str) -> tuple[bool, str]:
    try:
        with urllib.request.urlopen(f"{base_url.rstrip('/')}/health", timeout=10) as resp:
            return resp.status == 200, f"HTTP {resp.status}"
    except Exception as exc:
        return False, f"Error HTTP: {exc}"


def check_smtp_submission(mail_host: str, port: int = 587) -> tuple[bool, str]:
    try:
        with smtplib.SMTP(mail_host, port, timeout=10) as server:
            server.ehlo("validator.gon.pe")
            code, msg = server.starttls(context=ssl.create_default_context())
            return code == 220, f"STARTTLS OK ({code} {msg.decode(errors='ignore')[:40]})"
    except Exception as exc:
        return False, f"SMTP:{port} error: {exc}"


def check_imaps(mail_host: str, port: int = 993) -> tuple[bool, str]:
    try:
        with imaplib.IMAP4_SSL(mail_host, port, ssl_context=ssl.create_default_context()) as imap:
            return True, f"IMAPS OK ({imap.welcome.decode(errors='ignore')[:40]})"
    except Exception as exc:
        return False, f"IMAPS:{port} error: {exc}"


def main() -> int:
    parser = argparse.ArgumentParser(description="Validador post-despliegue GON.PE")
    parser.add_argument("--platform-host", default="gon.pe")
    parser.add_argument("--mail-host", default="mail.gon.pe")
    parser.add_argument("--sample-subdomain", default=None)
    args = parser.parse_args()

    checks = [
        (f"TLS {args.platform_host}", check_https_cert(args.platform_host)),
        (f"API Health https://{args.platform_host}/health", check_health(f"https://{args.platform_host}")),
        (f"SMTP STARTTLS {args.mail_host}:587", check_smtp_submission(args.mail_host)),
        (f"IMAPS TLS {args.mail_host}:993", check_imaps(args.mail_host)),
    ]
    if args.sample_subdomain:
        checks.append((f"TLS {args.sample_subdomain}", check_https_cert(args.sample_subdomain)))

    all_ok = True
    for label, (ok, detail) in checks:
        tag = "PASS" if ok else "FAIL"
        print(f"[{tag}] {label}: {detail}")
        if not ok:
            all_ok = False
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
