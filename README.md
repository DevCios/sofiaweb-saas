# GON.PE — Plataforma SaaS de Subdominios, Hosting WordPress y Correo Empresarial

Plataforma comercial de autoservicio para contratar subdominios bajo `gon.pe`, hosting WordPress aislado y correo empresarial multi-dominio con aprovisionamiento automatizado.

## Arquitectura (2 VPS)

- **VPS 1 — Application Server (Control Plane):** NGINX, Next.js (TypeScript + Tailwind CSS), FastAPI (Python, SQLAlchemy 2.0, Alembic, Pydantic v2), PostgreSQL 16 (red interna), Redis 7 (red interna) y Celery.
- **VPS 2 — Hosting Server (Data Plane):** CyberPanel + OpenLiteSpeed + MariaDB (WordPress aislados), Mailu Docker (correo multi-dominio) y PowerDNS Authoritative (`gon.pe` + DNS secundario externo).
- **Conectividad:** Túnel privado WireGuard entre VPS 1 y VPS 2. Ninguna API de infraestructura se expone al navegador.

Consulta el blueprint completo de Fase 0 en [docs/architecture/phase0-blueprint.md](docs/architecture/phase0-blueprint.md) y la guía de despliegue en producción (2 VPS) en [deploy/RUNBOOK_PRODUCCION.md](deploy/RUNBOOK_PRODUCCION.md).

El estado real de implementación y las brechas conocidas están en [docs/STATUS_IMPLEMENTACION.md](docs/STATUS_IMPLEMENTACION.md). El blueprint documenta la propuesta original y no representa por sí solo el avance actual.

## Estructura del Repositorio

```text
sofiaweb-saas/
├── frontend/          # Next.js + TypeScript + Tailwind CSS
├── backend/           # FastAPI + SQLAlchemy 2.0 + Alembic + Celery + pytest
├── infrastructure/    # Docker Compose VPS 1, NGINX, configs VPS 2, backups, monitoring
├── deploy/            # Runbooks de despliegue seguro
├── docs/              # Blueprint de arquitectura, ADRs y documentación técnica
└── scripts/           # Utilidades de desarrollo y seed
```

## Inicio Rápido (Desarrollo Local — Fase 1)

### Backend
```bash
cd backend
python -m venv .venv
.venv\Scripts\activate      # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
python -m app.db.seed
uvicorn app.main:app --reload --port 8000
```

### Frontend
```bash
cd frontend
npm install
npm run dev
```

### Pruebas Automatizadas (Backend)
```bash
cd backend
pytest -v
```
