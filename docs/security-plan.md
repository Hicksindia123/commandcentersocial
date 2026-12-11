# Security & Governance Plan

## 1. Core Security Principles

1. **Zero Frontend Secrets**:
   - Amazon LWA credentials (`AMAZON_LWA_CLIENT_ID`, `AMAZON_LWA_CLIENT_SECRET`, `AMAZON_LWA_REFRESH_TOKEN`), Google Service Account JSON (`GOOGLE_SERVICE_ACCOUNT_JSON`), `GOOGLE_SPREADSHEET_ID`, and `APP_SECRET_KEY` exist **only** on the backend.
   - No secret or credential may ever use the `VITE_` prefix.
   - CI/build verification checks fail if forbidden credential identifiers appear in `frontend/dist/`.

2. **Repository Hygiene**:
   - `.gitignore` explicitly excludes `.env`, `.env.*` (except `.env.example`), `*Keys*.txt`, `Amazon Seller SP API Keys.txt`, `*service-account*.json`, `*credentials*.json`, and `*.pem`/`*.key`.
   - Google Service Account credentials are supplied via the Render environment variable `GOOGLE_SERVICE_ACCOUNT_JSON`, never committed to GitHub.

3. **Current Amazon SP-API LWA Auth Only**:
   - Uses Login with Amazon (LWA) OAuth 2.0 refresh-token exchange (`https://api.amazon.com/auth/o2/token`) and `x-amz-access-token` request headers.
   - Does **not** implement deprecated AWS IAM / AWS Signature V4 signing.

4. **Least-Privilege Access**:
   - Google Service Account is granted **Editor** permission **only** on the single `HICKS – AMAZON COMMAND CENTRE DATABASE` spreadsheet (not domain-wide delegation or broad Google Drive access).
   - Amazon SP-API app permissions remain read-only for Seller Central reporting/orders/inventory/finances; no write scopes for modifying prices, listings, or campaigns.

---

## 2. Dashboard Authentication & RBAC

- **Authentication**:
  - Backend-issued signed JWT access tokens (`HS256` with `APP_SECRET_KEY`, configurable expiry `ACCESS_TOKEN_EXPIRE_MINUTES`).
  - Passwords hashed with `bcrypt` (`passlib` / `bcrypt`).
- **Roles**:
  - `admin`: Full portal read access + SKU Master mapping edits, Landed Cost / Profitability assumptions, Automation Centre manual sync triggers/retries, Alert status changes.
  - `management` / `viewer`: Full read access to dashboards, analytics, exports, and AI read-only BI assistant; cannot modify SKU costs, config thresholds, or trigger destructive/admin overrides.
- **AI BI Guardrails**:
  - Read-only analytical retrieval only; strict Pydantic intent/parameter validation; zero unrestricted query execution or write capability.

---

## 3. Transport, Validation, Throttling & Audit Logging

- **Restricted CORS**:
  - `FRONTEND_ORIGIN` explicitly restricts allowed origins (e.g., `https://<github-org>.github.io` in production, `http://localhost:5173` in development). No wildcard `*` with credentials.
- **Input Validation**:
  - All API payloads validated via strict Pydantic v2 models (`extra="forbid"` on admin mutation payloads).
- **Rate Limiting**:
  - FastAPI request throttling (`slowapi` or middleware token bucket) protecting auth endpoints (`/api/v1/auth/login`) and sync triggers from abuse.
- **Audit Logging**:
  - Admin edits (cost changes, SKU mappings, config updates, manual syncs) write an immutable entry to `SYNC_LOGS` with `triggered_by`, timestamp, and summary.
- **Credential Redaction in Logs**:
  - Custom Python `logging.Filter` (`SecretRedactionFilter`) masks LWA tokens, client secrets, refresh tokens, `private_key` blocks, Bearer JWTs, and `x-amz-access-token` headers before any log line is emitted.
- **PII Minimization**:
  - Buyer names, street addresses, phone numbers, and emails are never persisted into Google Sheets; only aggregate city/state geography is stored when needed.
