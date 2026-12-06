"""Local-only simulator for VPS 2 provider APIs. Not for production use."""

from typing import Any
from uuid import UUID
import io
import zipfile

from fastapi import FastAPI, Header, HTTPException, Request, Response

app = FastAPI(title="GON.PE Local VPS 2 Simulator", docs_url=None, redoc_url=None)

POWERDNS_KEY = "local-vps2-secret"
MAILU_TOKEN = "local-mailu-dev"
WP_RUNNER_TOKEN = "Bearer local-wp-runner-dev"
zones: dict[str, dict[str, Any]] = {
    "gon.pe.": {
        "name": "gon.pe.",
        "kind": "Native",
        "rrsets": [
            {"name": "gon.pe.", "type": "SOA", "ttl": 300, "records": [{"content": "ns1.gon.pe. hostmaster.gon.pe. 1 10800 3600 604800 300", "disabled": False}]},
            {"name": "gon.pe.", "type": "NS", "ttl": 300, "records": [{"content": "ns1.gon.pe.", "disabled": False}]},
        ],
    }
}
mail_domains: dict[str, dict[str, Any]] = {}
mail_users: dict[str, dict[str, Any]] = {}
static_staged: dict[str, dict[str, Any]] = {}


def require_header(value: str | None, expected: str, label: str) -> None:
    if value != expected:
        raise HTTPException(status_code=401, detail=f"Invalid local {label} token")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "mode": "local-simulator"}


@app.patch("/api/v1/servers/{server_id}/zones/{zone_name:path}")
async def patch_zone(
    server_id: str,
    zone_name: str,
    request: Request,
    x_api_key: str | None = Header(default=None),
) -> Response:
    del server_id
    require_header(x_api_key, POWERDNS_KEY, "PowerDNS")
    zone = zones.setdefault(zone_name, {"name": zone_name, "kind": "Native", "rrsets": []})
    payload = await request.json()
    for rrset in payload.get("rrsets", []):
        key = (rrset["name"].lower(), rrset["type"].upper())
        current = [r for r in zone["rrsets"] if (r["name"].lower(), r["type"].upper()) != key]
        if rrset.get("changetype") != "DELETE":
            current.append({**rrset, "type": key[1]})
        zone["rrsets"] = current
    return Response(status_code=204)


@app.get("/api/v1/servers/{server_id}/zones/{zone_name:path}")
def get_zone(
    server_id: str,
    zone_name: str,
    x_api_key: str | None = Header(default=None),
) -> dict[str, Any]:
    del server_id
    require_header(x_api_key, POWERDNS_KEY, "PowerDNS")
    return zones.setdefault(zone_name, {"name": zone_name, "kind": "Native", "rrsets": []})


@app.post("/api/createWebsite")
async def create_website(request: Request) -> dict[str, Any]:
    body = await request.json()
    return {"createWebSiteStatus": 1, "domainName": body.get("domainName"), "message": "simulated"}


@app.post("/api/submitDBCreation")
async def create_database(request: Request) -> dict[str, Any]:
    body = await request.json()
    return {"createDBStatus": 1, "database": body.get("dbName"), "message": "simulated"}


@app.post("/static/stage/{order_id}")
async def stage_static_site(order_id: str, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    require_header(authorization, WP_RUNNER_TOKEN, "WP Runner")
    UUID(order_id)
    form = await request.form()
    archive = form.get("archive")
    content = await archive.read() if archive else b""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            names = [item.filename for item in zf.infolist() if not item.is_dir()]
            if "index.html" not in names or len(names) > 2000 or sum(zf.getinfo(name).file_size for name in names) > 100 * 1024 * 1024:
                raise HTTPException(status_code=422, detail="ZIP inválido")
            if any(name.startswith("/") or ".." in name.split("/") or name.lower().endswith((".php", ".php3", ".php4", ".php5", ".php7", ".php8", ".phtml", ".cgi", ".fcgi", ".py", ".sh", ".jsp", ".asp", ".aspx", ".shtml")) for name in names):
                raise HTTPException(status_code=422, detail="ZIP no permitido")
    except zipfile.BadZipFile as exc:
        raise HTTPException(status_code=422, detail="ZIP inválido") from exc
    if not content.startswith(b"PK"):
        raise HTTPException(status_code=422, detail="ZIP inválido")
    static_staged[order_id] = {"file_count": len(names), "total_size": sum(zf.getinfo(name).file_size for name in names)}
    return {"order_id": order_id, **static_staged[order_id]}


@app.post("/static/publish")
async def publish_static_site(request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    require_header(authorization, WP_RUNNER_TOKEN, "WP Runner")
    payload = await request.json()
    staged = static_staged.pop(payload["order_id"], None)
    if not staged:
        raise HTTPException(status_code=404, detail="No staged static archive")
    return {"published": True, "domain": payload["domain_name"], "detail": "simulated"}


@app.post("/api/issueSSL")
async def issue_ssl() -> dict[str, int]:
    return {"SSL": 1}


@app.post("/api/submitWebsiteStatus")
async def set_site_status() -> dict[str, int]:
    return {"websiteStatus": 1}


@app.post("/api/v1/domain")
async def create_mail_domain(request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    require_header(authorization, MAILU_TOKEN, "Mailu")
    body = await request.json()
    name = body["name"]
    mail_domains.setdefault(name, {"name": name, "dkim_publickey": None})
    return {"name": name}


@app.post("/api/v1/domain/{domain_name}/dkim")
def generate_dkim(domain_name: str, authorization: str | None = Header(default=None)) -> dict[str, bool]:
    require_header(authorization, MAILU_TOKEN, "Mailu")
    mail_domains.setdefault(domain_name, {"name": domain_name})["dkim_publickey"] = "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEALocalDevelopmentKey"
    return {"ok": True}


@app.get("/api/v1/domain/{domain_name}")
def get_mail_domain(domain_name: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    require_header(authorization, MAILU_TOKEN, "Mailu")
    return mail_domains.setdefault(domain_name, {"name": domain_name, "dkim_publickey": "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEALocalDevelopmentKey"})


@app.post("/api/v1/user")
async def create_mail_user(request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    require_header(authorization, MAILU_TOKEN, "Mailu")
    body = await request.json()
    mail_users[body["email"]] = {**body, "enabled": True}
    return {"email": body["email"]}


@app.get("/api/v1/user/{email:path}")
def get_mail_user(email: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    require_header(authorization, MAILU_TOKEN, "Mailu")
    return mail_users.get(email, {"email": email, "enabled": True})


@app.patch("/api/v1/user/{email:path}")
async def update_mail_user(email: str, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    require_header(authorization, MAILU_TOKEN, "Mailu")
    mail_users.setdefault(email, {"email": email}).update(await request.json())
    return {"email": email, "ok": True}


@app.post("/api/v1/alias")
async def create_mail_alias(request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    require_header(authorization, MAILU_TOKEN, "Mailu")
    return {"ok": True, **(await request.json())}


@app.post("/wp/{operation:path}")
async def wordpress_operation(operation: str, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    require_header(authorization, WP_RUNNER_TOKEN, "WP runner")
    body = await request.json()
    return {"ok": True, "operation": operation, "domain": body.get("domain_name"), "verified": True}
