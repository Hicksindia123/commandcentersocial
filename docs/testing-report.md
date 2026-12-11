# Testing Report

## 1. Status Taxonomy
Every test case is reported strictly using one of four statuses after actual execution:
- **PASSED**: Executed after the latest edit and all assertions passed without skipped or relaxed assertions.
- **FAILED**: Executed and failed; details recorded immediately.
- **BLOCKED**: Cannot execute locally due to missing external credentials, permissions, or runtime prerequisite (e.g., Node.js not installed locally, Google Service Account / Amazon LWA `.env` not yet populated).
- **NOT RUN**: Not executed.

## 2. Synthetic Test Fixture Policy
- Development and unit tests use clearly labeled synthetic fixtures (`TEST_SYNTH_*` / in-memory `FakeGoogleSheetsService` and `httpx.MockTransport`).
- Synthetic test fixtures are never written into production Google Sheets tabs.

---

## 3. Final Phase-by-Phase Test Matrix

| Phase | Test Suite / Check | Status | Details |
|---|---|---|---|
| **Phase 1** | `pytest` Foundation (`test_phase1_foundation.py`: settings secret masking, log redaction, 16-tab schema registry, `StorageAdapter` contract, `/health`) | **PASSED** | `5 passed` |
| **Phase 2 (Mock)** | `pytest` Google Sheets Storage Engine (`test_phase2_google_sheets.py`: `batchGet`/`batchUpdate`, chunking, dedup, checkpoints, quota retry, concurrency) | **PASSED** | `8 passed` |
| **Phase 2 (Live)** | Live Google Sheets `bootstrap --verify-rw` against `1IocetGe_cie7BBxQCJTQupRSl67kbTylMYPaHOEJYtI` | **PASSED** | Created all 16 tabs (`created_tabs=16`, `initialized_headers=16`), `Read/Write check verified: True` at `2026-12-11T11:50:59Z` |
| **Phase 3 (Mock)** | `pytest` Amazon LWA & SP-API EU Client (`test_phase3_amazon_auth.py`: LWA caching/expiry, no SigV4, 401 refresh, 403/429 handling, pagination, Ads stub) | **PASSED** | `5 passed` |
| **Phase 3 (Live)** | Live LWA token exchange & EU SP-API probe (`A21TJRUUN4KGV`) | **BLOCKED (Sandbox Token)** | LWA `POST /auth/o2/token` succeeded (`Atza|...`); token returned `200 OK` on `sandbox.sellingpartnerapi-eu.amazon.com` (`BestSellerStore`) and `403` on production `sellingpartnerapi-eu.amazon.com` — awaiting Production Self-Authorization token from Seller Central |
| **Phase 4** | `pytest` Orders & Reports Engine (`test_phase4_orders_reports.py`: IST rollover, GZIP/TSV Reports lifecycle, FATAL recovery, Orders API incremental sync, PII stripping, `DAILY_SALES`) | **PASSED** | `4 passed` |
| **Phase 5** | `pytest` Inventory, Returns, Listings & Settlements (`test_phase5_inventory_returns_listings_settlements.py`) | **PASSED** | `4 passed` |
| **Phase 6** | `pytest` Analytics, Profitability & Security (`test_phase6_analytics_security.py`: 9 IST presets, JWT/bcrypt, RBAC, profitability lineage, Modules 1–8) | **PASSED** | `2 passed` |
| **Phase 7 (Hygiene)** | `pytest` Frontend Security & Structure (`test_phase7_frontend_hygiene.py`: zero secrets/forbidden `VITE_*`, required modules) | **PASSED** | `2 passed` |
| **Phase 7 (Build)** | `tsc -b`, `npm run lint`, `npm run build` | **BLOCKED** | `node` and `npm` not installed locally on `PATH` (configured in GitHub Actions CI) |
| **Phase 8** | `pytest` Automation Centre & Cron Runner (`test_phase8_automation_centre.py`) | **PASSED** | `2 passed` |
| **Phase 9** | `pytest` AI BI & Daily Briefing (`test_phase9_intelligence_briefing.py`: 8 intents, read-only SQL rejection, `.xlsx` & `.pdf` exports) | **PASSED** | `2 passed` |
| **Phase 10 (Backend)** | `pytest` Deployment Readiness & Full Portal E2E Lifecycle (`test_phase10_deployment_readiness.py`: `render.yaml`, GitHub workflows, `.env.example`, historical retention, full API surface) | **PASSED** | `2 passed` (`36 passed` total across all backend suites in `6.46s`) |
| **Phase 10 (Playwright)** | Playwright E2E Browser Suite (`frontend/tests/e2e/command-centre.spec.ts`) | **BLOCKED** | Requires Node.js & Playwright browsers locally (not installed on `PATH`) |
| **Phase 10 (Cloud Deploy)** | Live GitHub Pages & Render Blueprint deployment | **BLOCKED** | Requires GitHub remote push, Render account env vars, and Google Sheets sharing |
