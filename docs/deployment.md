# Deployment Architecture & Go-Live Guide

## 1. Hosting Topology

| Component | Platform | Configuration File |
|---|---|---|
| **Frontend SPA** | GitHub Pages | [`.github/workflows/deploy-frontend.yml`](../.github/workflows/deploy-frontend.yml) |
| **Backend API + Cron Jobs** | Render Web Service & Render Cron Jobs | [`render.yaml`](../render.yaml) |
| **Primary Data Store** | Google Sheets API v4 | `HICKS – AMAZON COMMAND CENTRE DATABASE` |

---

## 2. Step-by-Step Go-Live Checklist

### A. Google Sheets Provisioning
1. Follow [`docs/google-sheets-setup.md`](google-sheets-setup.md) to create the GCP Service Account, enable Google Sheets API, create `HICKS – AMAZON COMMAND CENTRE DATABASE`, and share it (Editor) with the Service Account email.
2. Minify the Service Account JSON to one line for `GOOGLE_SERVICE_ACCOUNT_JSON`.
3. Once configured, initialize all 16 tabs and verify read/write access:
   ```powershell
   backend\.venv\Scripts\python.exe -m app.integrations.google_sheets.bootstrap --verify-rw
   ```

### B. Render Backend & Cron Deployment (`render.yaml`)
1. Push repository to GitHub (verify `git status` never stages `.env` or `Amazon Seller SP API Keys.txt`).
2. In Render Dashboard, create a **Blueprint** from the repository (`render.yaml`).
3. Create the Render Environment Group `hicks-shared-secrets` (and Web Service env vars) with:
   - `AMAZON_LWA_CLIENT_ID`, `AMAZON_LWA_CLIENT_SECRET`, `AMAZON_LWA_REFRESH_TOKEN`
   - `AMAZON_SP_API_ENDPOINT=https://sellingpartnerapi-eu.amazon.com`
   - `AMAZON_MARKETPLACE_ID=A21TJRUUN4KGV`
   - `GOOGLE_SERVICE_ACCOUNT_JSON`, `GOOGLE_SPREADSHEET_ID`
   - `APP_SECRET_KEY` (generated via `python -c "import secrets; print(secrets.token_urlsafe(48))"`)
   - `FRONTEND_ORIGIN` (e.g. `https://<github-user-or-org>.github.io`)
   - `ADMIN_EMAIL`, `ADMIN_PASSWORD_HASH` (bcrypt hash via `python -c "from app.core.security import hash_password; print(hash_password('...'))"`)
   - `VIEWER_EMAIL`, `VIEWER_PASSWORD_HASH` (optional read-only management account)
4. Confirm Render `/health` returns HTTP `200` and `/api/v1/system/connectivity?probe_amazon=true` shows `connected`.

### C. GitHub Pages Frontend Deployment
1. In GitHub Repository **Settings → Pages**, set **Source** to **GitHub Actions**.
2. In GitHub Repository **Settings → Secrets and variables → Actions → Variables**, add:
   - `VITE_API_BASE_URL` = `https://<your-render-service>.onrender.com`
3. Trigger or push to `main`; `.github/workflows/deploy-frontend.yml` executes `tsc -b`, `npm run lint`, `npm run build`, verifies zero secrets in `dist/`, and publishes to GitHub Pages.
