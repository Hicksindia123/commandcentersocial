# HICKS Amazon 360° Intelligence & Management Command Centre — System Architecture

## 1. Executive Summary

The **HICKS Amazon 360° Intelligence & Management Command Centre** is an enterprise management portal built for **HICKS Thermometers India Ltd.** to automate Amazon Seller Central India (`A21TJRUUN4KGV`) data ingestion, persist structured business records in **Google Sheets**, compute analytics in Python/FastAPI, and present a responsive, management-grade React interface.

### Non-Negotiable Architecture Constraints
1. **No external/paid database servers**: No Supabase, Firebase, MongoDB, Neon, RDS, or managed SQL servers.
2. **Primary persistent store**: One central Google Spreadsheet (`HICKS – AMAZON COMMAND CENTRE DATABASE`) accessed exclusively by the backend via the Google Sheets API v4 (`batchGet` / `batchUpdate`).
3. **Browser-side secondary cache**: Browser `IndexedDB` + `TanStack Query` for low-latency UI responsiveness and stale-while-revalidate caching — never treated as authoritative storage.
4. **Backend-only external integrations & secrets**: All Amazon SP-API credentials (LWA) and Google Service Account credentials reside strictly on the FastAPI backend (Render environment variables). The React frontend communicates only with the authenticated FastAPI backend.
5. **Read-only Amazon marketplace posture**: No automated price changes, listing mutations, ad campaign edits, or automated purchase orders.

---

## 2. High-Level System Topology

```mermaid
flowchart LR
    subgraph Browser["Client Browser (GitHub Pages SPA)"]
        UI["React + TypeScript + Tailwind + shadcn/ui"]
        TQ["TanStack Query (In-Memory Sync)"]
        IDB["IndexedDB (Secondary Cache + Freshness Metadata)"]
        UI <--> TQ <--> IDB
    end

    subgraph Backend["FastAPI Backend (Render Web Service)"]
        API["REST API + Auth (JWT/RBAC) + Rate Limiter"]
        SVC["Domain Services & Analytics Engine (Pandas/NumPy)"]
        INT["Amazon SP-API LWA & Reports Engine"]
        ADP["StorageAdapter Interface"]
        GS["GoogleSheetsStorageAdapter (batchGet/batchUpdate)"]
        API --> SVC --> ADP --> GS
        INT --> ADP
    end

    subgraph Cron["Render Cron Jobs"]
        JOB["Scheduled Sync Runners (Orders, Inventory, Returns, Settlements, Snapshots)"]
    end

    subgraph External["External Services"]
        SPAPI["Amazon SP-API EU (sellingpartnerapi-eu.amazon.com)"]
        SHEETS["Google Sheets API v4 (HICKS – AMAZON COMMAND CENTRE DATABASE)"]
    end

    TQ -->|"HTTPS + Bearer JWT (CORS Restricted)"| API
    JOB -->|"LWA OAuth + Reports API"| SPAPI
    INT -->|"LWA OAuth + Pagination + Throttling"| SPAPI
    GS -->|"Service Account Batch I/O"| SHEETS
```

---

## 3. Architectural Layers

### 3.1 Presentation Layer (`frontend/`)
- **Framework**: React + TypeScript + Vite (deployed as a static SPA on GitHub Pages with SPA fallback routing).
- **UI System**: Tailwind CSS + Radix UI primitives + shadcn/ui components + Lucide icons + Framer Motion transitions.
- **Data Visualization**: Apache ECharts (time-series, stacked breakdowns, multi-axis trends) and Recharts (lightweight comparative widgets), plus TanStack Table for sortable, filterable SKU/order/settlement grids.
- **Client State & Caching**:
  - `TanStack Query` handles API request deduplication, cache invalidation on manual sync/mutation, and background refresh.
  - `IndexedDB` stores serialized dashboard summaries and table snapshots with explicit `cached_at`, `ttl_seconds`, and `sync_version` metadata so data freshness is always visible.
  - Only `VITE_API_BASE_URL` (public backend URL) and non-sensitive build flags may appear in `VITE_*` variables.

### 3.2 Backend API & Processing Layer (`backend/app/`)
- **`core/`**: Pydantic `Settings` (strictly backend-only env loading), structured logging with automatic secret redaction, JWT auth, RBAC (`admin`, `manager`, `viewer`), CORS enforcement, and request rate limiting.
- **`integrations/amazon/`**:
  - LWA OAuth 2.0 token manager (refresh-token exchange, in-memory backend caching with early-expiry buffer).
  - Rate-limit-aware HTTP client respecting `x-amzn-RateLimit-Limit` headers and exponential backoff on `429`/`5xx`.
  - Reports API processing engine (request -> poll -> document fetch -> decrypt/decompress -> validate -> raw + normalized transform -> checkpoint update).
  - Separate stub/interface for future **Amazon Ads API** (distinct from SP-API; no fabricated metrics).
- **`storage/`**:
  - Abstract `StorageAdapter` interface (`get_records`, `get_record_by_id`, `insert_records`, `update_records`, `upsert_records`, `get_sync_checkpoint`, `update_sync_checkpoint`, `get_analytics_data`).
  - Concrete `GoogleSheetsStorageAdapter` implementing in-process sheet header mapping, deduplication by primary key, batch chunking, optimistic concurrency/lock guards, and exponential retry on Google quota (`429`) errors.
  - Clean abstraction boundary so a future `PostgresStorageAdapter` can replace Google Sheets without touching `services/`, `analytics/`, or `api/`.
- **`analytics/` & `intelligence/`**:
  - Pure Python/Pandas/NumPy calculation modules for Ordered Sales vs Shipped Sales vs Refunds vs Net Settlements, SKU profitability (distinguishing actuals vs manual landed cost assumptions vs estimates), inventory velocity & Days of Inventory (DOI), return risk scoring, and daily executive briefings (with PDF & Excel export).
  - Read-only AI Business Intelligence service that retrieves verified backend analytics aggregates first, surfaces reporting period and data gaps, and never runs arbitrary queries or writes data.
- **`jobs/`**:
  - Idempotent, checkpointed sync runners executable both via Render Cron Jobs (CLI/worker invocation) and manual admin retry triggers in the Automation Centre.

---

## 4. Key Data Flow Patterns

1. **Incremental Sync Pipeline**:
   - Runner reads checkpoint from `CONFIG` (`checkpoint:<stream>`) via `StorageAdapter.get_sync_checkpoint()`.
   - Queries Amazon SP-API starting from `last_checkpoint - safety_lookback_window` (e.g., 15 minutes for orders) to catch late status updates.
   - Deduplicates and upserts rows in batches using stable unique keys (`amazon_order_id`, `order_item_id`, `sku`, `settlement_id`, etc.) without overwriting historical records indiscriminately.
   - Records execution metrics (`records_read`, `records_inserted`, `records_updated`, `status`, `error_summary`) in `SYNC_LOGS` and advances checkpoint only upon verified batch write success.
2. **Analytical Calculation Separation**:
   - Raw data tabs (`ORDERS`, `ORDER_ITEMS`, `RETURNS`, `REFUNDS`, `SETTLEMENTS`, `SETTLEMENT_DETAILS`, `INVENTORY`, `LISTINGS`) store clean records plus optional `raw_json` where nested source attributes matter.
   - Spreadsheet tabs avoid volatile spreadsheet formulas (`VLOOKUP`, `QUERY`, `SUMIFS` across thousands of rows). All KPI aggregations are computed in Python and persisted into `DAILY_SALES`, `DAILY_SNAPSHOT`, and `ALERTS` or served via FastAPI endpoints.
3. **SKU Master & Multi-Marketplace Readiness**:
   - `SKU_MASTER` maps `internal_hicks_sku` (canonical HICKS identifier) to channel-specific identifiers (`amazon_seller_sku`, `asin`, and extensible `channel_mappings_json` / `marketplace_channel` for future Flipkart and Zepto connectors).
   - Automatic fuzzy-name merging is explicitly prohibited; unmatched channel SKUs enter an admin Exception Queue (`SKU_MASTER` rows with `mapping_status = UNMAPPED`).
