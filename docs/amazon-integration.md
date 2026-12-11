# Amazon SP-API Integration Specification (India Marketplace)

## 1. Endpoint & Marketplace Configuration

- **Region**: Europe (`eu-west-1` routing covers India `IN` marketplace)
- **SP-API Base URL**: `https://sellingpartnerapi-eu.amazon.com`
- **Marketplace ID**: `A21TJRUUN4KGV` (Amazon.in)
- **LWA Token Endpoint**: `https://api.amazon.com/auth/o2/token`

> **Authentication Policy**: Uses **Login with Amazon (LWA) OAuth 2.0** exclusively. Deprecated AWS IAM user keys and AWS Signature V4 signing are **not** used.

---

## 2. LWA Token Lifecycle (Backend Only)

1. Backend reads `AMAZON_LWA_CLIENT_ID`, `AMAZON_LWA_CLIENT_SECRET`, and `AMAZON_LWA_REFRESH_TOKEN` from environment variables.
2. Exchanges `grant_type=refresh_token` via HTTPS `POST` to `https://api.amazon.com/auth/o2/token`.
3. Caches `access_token` in backend memory with `expires_at = now + expires_in - 120s` (2-minute early-refresh safety buffer).
4. Attaches `x-amz-access-token: <access_token>` and `User-Agent: HicksCommandCentre/1.0` to every SP-API request.
5. Token values and client secrets are masked by `SecretRedactionFilter` and never logged or returned to the frontend.

---

## 3. Rate Limiting, Pagination & Checkpoints

- **Rate Limiting**: Respect `x-amzn-RateLimit-Limit` response headers and SP-API per-operation burst/restore quotas using an adaptive token bucket + exponential backoff on HTTP `429` and `503`.
- **Pagination**: Follow `payload.NextToken` / `nextToken` cursor loops until exhausted, persisting checkpoints only after the full page batch (or resumable slice) is committed to Google Sheets.
- **Incremental Windows**: Use `LastUpdatedAfter` / `CreatedAfter` with a 15-minute overlap lookback window and primary-key deduplication so late Amazon updates are captured without duplicating rows.

---

## 4. Supported Data Streams & Report Types

| Domain | SP-API Resource / Report Type | Target Tabs | Notes |
|---|---|---|---|
| **Orders** | Orders API (`GET /orders/v0/orders`, `getOrderItems`) + `GET_FLAT_FILE_ALL_ORDERS_DATA_BY_ORDER_DATE_GENERAL` | `ORDERS`, `ORDER_ITEMS` | PII fields stripped before storage |
| **Sales & Traffic** | `GET_SALES_AND_TRAFFIC_REPORT` (where permitted) + Python aggregation | `DAILY_SALES`, `DAILY_SNAPSHOT` | Distinguishes ordered vs shipped vs refunded |
| **Inventory** | FBA Inventory API (`GET /fba/inventory/v1/summaries`) + `GET_FBA_MYI_UNSUPPRESSED_INVENTORY_DATA` / `GET_FBA_INVENTORY_PLANNING_DATA` | `INVENTORY` | Tracks available, reserved, inbound, ageing |
| **Returns** | `GET_FBA_FULFILLMENT_CUSTOMER_RETURNS_DATA` / MFN Returns report | `RETURNS` | Captures return reason & disposition |
| **Settlements & Refunds** | Finances API (`listFinancialEventGroups`, `listFinancialEvents`) + `GET_V2_SETTLEMENT_REPORT_DATA_FLAT_FILE_V2` | `SETTLEMENTS`, `SETTLEMENT_DETAILS`, `REFUNDS` | Fee, commission, reimbursement, net payout |
| **Listings** | `GET_MERCHANT_LISTINGS_ALL_DATA` + Catalog Items API | `LISTINGS`, `SKU_MASTER` | Unmatched SKUs placed in Exception Queue |
| **Seller Performance** | Account Health / Performance report types (where role permits) | `ALERTS`, `DAILY_SNAPSHOT` | Gracefully records `BLOCKED`/unavailable if role not granted |

---

## 5. Amazon Ads API Separation

- Amazon SP-API does **not** provide Sponsored Products / Sponsored Brands / Sponsored Display campaign metrics.
- Advertising data belongs in an independent future **Amazon Advertising API** connector (`backend/app/integrations/amazon_ads/`) writing to the `ADVERTISING` tab.
- Until connected, Advertising Intelligence displays an explicit "Amazon Ads API Not Connected" state and never fabricates spend, ACOS, ROAS, impressions, or clicks.
