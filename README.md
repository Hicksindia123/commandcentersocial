# HICKS Amazon 360° Intelligence & Management Command Centre

Production-oriented Amazon Seller Central India (`A21TJRUUN4KGV`) Intelligence & Management Portal for **HICKS Thermometers India Ltd.**

## Architecture Highlights
- **Frontend**: React, TypeScript, Vite, Tailwind CSS, shadcn/ui, Radix UI, Apache ECharts, Recharts, TanStack Table, TanStack Query, IndexedDB secondary cache (hosted on GitHub Pages).
- **Backend**: Python, FastAPI, Pydantic, Pandas, NumPy, Amazon SP-API LWA OAuth 2.0 & Reports Engine (hosted on Render + Render Cron Jobs).
- **Primary Data Store**: Google Sheets API v4 (`HICKS – AMAZON COMMAND CENTRE DATABASE` — 16 explicit schema tabs). No external SQL/NoSQL database servers (no Supabase, Firebase, MongoDB, or Neon).
- **Security**: Backend-only credentials (no `VITE_*` secrets, no committed `.env` or service-account JSONs), restricted CORS, JWT + RBAC, automatic credential redaction in logs.

## Documentation
- [Architecture](docs/architecture.md)
- [Google Sheets Database Schema (16 Tabs)](docs/database-schema.md)
- [Google Sheets Setup Guide](docs/google-sheets-setup.md)
- [Amazon SP-API Integration](docs/amazon-integration.md)
- [Security & Governance Plan](docs/security-plan.md)
- [Dependency Plan](docs/dependency-plan.md)
- [10-Phase Implementation Roadmap](docs/implementation-roadmap.md)
- [Deployment Guide](docs/deployment.md)
- [Testing Report](docs/testing-report.md)
- [Project Status](PROJECT_STATUS.md)

## Quick Backend Verification (Phase 1)
```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\uvicorn.exe app.main:app --reload
```
