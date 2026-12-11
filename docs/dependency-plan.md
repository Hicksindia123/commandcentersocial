# Dependency Plan

All dependencies are chosen for long-term stability, active maintenance, and alignment with the project stack. Unnecessary libraries are excluded.

## 1. Backend Dependencies (`backend/requirements.txt`)

| Package | Purpose | Phase Introduced |
|---|---|---|
| `fastapi` | REST API framework, OpenAPI docs, dependency injection | Phase 1 |
| `uvicorn[standard]` | ASGI production/development server | Phase 1 |
| `pydantic` (>=2.x) | Strict request/response & storage schema validation | Phase 1 |
| `pydantic-settings` | Environment configuration management (`BaseSettings`) | Phase 1 |
| `python-dotenv` | Local `.env` loading in development | Phase 1 |
| `google-api-python-client` | Google Sheets API v4 (`batchGet`, `batchUpdate`, `spreadsheets.create`) | Phase 2 |
| `google-auth` | Service Account OAuth credential handling | Phase 2 |
| `tenacity` | Safe exponential-backoff retry for Google quota & SP-API rate limits | Phase 2 |
| `httpx` | Async/sync HTTP client for Amazon LWA & SP-API calls | Phase 3 |
| `pandas` | Tabular transformations, report parsing, KPI aggregations | Phase 4 |
| `numpy` | Vectorized calculations (velocity, DOI, growth, profitability) | Phase 4 |
| `PyJWT` | Signed JWT tokens for dashboard authentication | Phase 6 |
| `bcrypt` | Secure password hashing | Phase 6 |
| `python-multipart` | OAuth2/form login support if needed | Phase 6 |
| `slowapi` | FastAPI endpoint rate limiting / throttling | Phase 6 |
| `apscheduler` | Backend job scheduling (complementing Render Cron Jobs) | Phase 8 |
| `openpyxl` | Excel (`.xlsx`) export for Daily Management Briefing | Phase 9 |
| `fpdf2` | Pure-Python PDF export for Daily Management Briefing (no heavy system binaries) | Phase 9 |
| `pytest` | Backend unit & integration test runner | Phase 1 |
| `pytest-asyncio` | Async FastAPI / HTTPX test support | Phase 1 |

---

## 2. Frontend Dependencies (`frontend/package.json`)

| Package | Purpose | Phase Introduced |
|---|---|---|
| `react`, `react-dom` | Core UI runtime | Phase 7 |
| `typescript` | Static type checking | Phase 7 |
| `vite`, `@vitejs/plugin-react` | Fast bundler & GitHub Pages base-path builds | Phase 7 |
| `tailwindcss`, `postcss`, `autoprefixer` | Utility-first styling & light/dark themes | Phase 7 |
| `@radix-ui/react-*` + `class-variance-authority`, `clsx`, `tailwind-merge` | Accessible headless primitives for `shadcn/ui` | Phase 7 |
| `lucide-react` | Clean enterprise iconography | Phase 7 |
| `echarts`, `echarts-for-react` | Primary high-density charts (sales, settlements, SKU comparisons) | Phase 7 |
| `recharts` | Compositional sparklines & compact breakdown charts | Phase 7 |
| `@tanstack/react-table` | Interactive sortable/filterable data grids | Phase 7 |
| `@tanstack/react-query` | Server state caching, stale-while-revalidate, cache invalidation | Phase 7 |
| `idb` | Lightweight typed IndexedDB wrapper for browser secondary caching | Phase 7 |
| `react-router-dom` | Client routing with GitHub Pages SPA support | Phase 7 |
| `react-hook-form`, `@hookform/resolvers`, `zod` | Type-safe admin forms (SKU Master, Landed Costs, Auth) | Phase 7 |
| `framer-motion` | Subtle, purposeful transitions | Phase 7 |
| `date-fns` | Consistent IST/calendar date range math & formatting | Phase 7 |
| `eslint`, `@playwright/test` | Linting and end-to-end browser verification | Phase 10 |

> **Environment Note (observed during Phase 1 inspection)**: Python 3.13.1 and `pip 24.3.1` are installed locally. `node` and `npm` are not currently installed on the system `PATH`; Node.js LTS must be available before executing Phase 7+ frontend builds and Playwright tests.
