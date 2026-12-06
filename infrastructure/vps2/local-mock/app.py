"""Local-only simulator for VPS 2 provider APIs. Not for production use."""

from typing import Any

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
