# Google Sheets Database Schema (`HICKS – AMAZON COMMAND CENTRE DATABASE`)

## 1. Global Storage Conventions

- **Spreadsheet Title**: `HICKS – AMAZON COMMAND CENTRE DATABASE`
- **Row 1 Convention**: Row 1 of every tab is strictly the **header row** matching the exact snake_case `column_name` identifiers below. Data begins at Row 2.
- **No Inline Formulas on Large Tabs**: Analytical calculations run in Python (`Pandas`/`NumPy`), not Google Sheets cell formulas, to prevent recalculation stalls and quota spikes.
- **Timestamp Format**: ISO-8601 UTC strings (`YYYY-MM-DDTHH:MM:SSZ`) for timestamps; `YYYY-MM-DD` for calendar dates.
- **Currency & Numeric Types**: Monetary values stored as decimal strings/numbers in `INR` (unless `currency` column specifies otherwise); percentages stored as decimals or explicitly named `*_pct` (`0–100`).
- **Standard Audit Columns**: Every operational tab includes `source_updated_at` (when Amazon/source last modified the record) and `last_updated_at` (when the backend last wrote/updated the row in Google Sheets).
- **JSON Policy**: `raw_json` / `*_json` columns are used only where genuinely nested or variable source payloads exist, never as a substitute for typed core columns.

---

## 2. Tab Schemas (16 Tabs)

### Tab 1: `SKU_MASTER`
Central HICKS product master supporting Amazon Seller Central and future Flipkart / Zepto mappings.
- **Primary Unique Key**: `master_record_id` (and unique constraint on `(channel, channel_sku)`).

| # | Column Name | Type | Nullable | Description |
|---|---|---|---|---|
| 1 | `master_record_id` | string (UUID/key) | No | Stable unique row ID (`SKU_<channel>_<channel_sku>`) |
| 2 | `internal_hicks_sku` | string | Yes | Canonical HICKS ERP/internal SKU (blank until mapped if in exception queue) |
| 3 | `channel` | string | No | Marketplace channel (`AMAZON_IN`, future `FLIPKART`, `ZEPTO`) |
| 4 | `channel_sku` | string | No | Amazon Seller SKU (MSKU) or external channel SKU |
| 5 | `asin` | string | Yes | Amazon Standard Identification Number |
| 6 | `product_name` | string | No | Canonical HICKS product title |
| 7 | `category` | string | Yes | Product category (e.g., Digital Thermometers, BP Monitors) |
| 8 | `brand` | string | Yes | Brand name (e.g., HICKS) |
| 9 | `landed_cost_inr` | float | Yes | Admin-entered landed unit cost in INR (manual assumption) |
| 10 | `packaging_cost_inr` | float | Yes | Admin-entered packaging/prep cost per unit |
| 11 | `other_unit_cost_inr` | float | Yes | Admin-entered other attributable unit cost |
| 12 | `cost_source` | string | No | `MANUAL_ADMIN` or `UNSET` |
| 13 | `product_status` | string | No | `ACTIVE`, `INACTIVE`, `DISCONTINUED` |
| 14 | `mapping_status` | string | No | `MAPPED`, `UNMAPPED` (Exception Queue) |
| 15 | `channel_mappings_json` | JSON string | Yes | Extensible map for future Flipkart/Zepto identifiers |
| 16 | `source_updated_at` | ISO timestamp | Yes | Timestamp of source listing/admin edit |
| 17 | `last_updated_at` | ISO timestamp | No | Backend write timestamp |

---

### Tab 2: `ORDERS`
Order header records from Amazon SP-API Orders API (`getOrders`) and/or Order Reports.
- **Primary Unique Key**: `amazon_order_id`

| # | Column Name | Type | Nullable | Description |
|---|---|---|---|---|
| 1 | `amazon_order_id` | string | No | Amazon Order ID (e.g. `408-1234567-1234567`) |
| 2 | `marketplace_id` | string | No | `A21TJRUUN4KGV` |
| 3 | `purchase_date_utc` | ISO timestamp | No | Order purchase timestamp (UTC) |
| 4 | `purchase_date_ist` | date (`YYYY-MM-DD`) | No | Order date in IST (`Asia/Kolkata`) for India reporting |
| 5 | `last_update_date_utc` | ISO timestamp | No | Amazon `LastUpdateDate` |
| 6 | `order_status` | string | No | `Pending`, `Unshipped`, `PartiallyShipped`, `Shipped`, `Canceled`, `Unfulfillable` |
| 7 | `fulfilment_channel` | string | No | `AFN` (FBA) or `MFN` (Merchant Fulfilled / Easy Ship) |
| 8 | `sales_channel` | string | Yes | e.g., `Amazon.in` |
| 9 | `order_total_amount` | float | Yes | Order gross total |
| 10 | `currency` | string | No | `INR` |
| 11 | `number_of_items_shipped` | int | No | Shipped item count |
| 12 | `number_of_items_unshipped` | int | No | Unshipped item count |
| 13 | `is_prime` | boolean | Yes | Prime order indicator |
| 14 | `is_business_order` | boolean | Yes | Amazon Business (B2B) order flag |
| 15 | `ship_state` | string | Yes | Buyer delivery state (non-PII aggregate geography) |
| 16 | `ship_city` | string | Yes | Buyer delivery city |
| 17 | `cancellation_reason` | string | Yes | Cancellation info where available |
| 18 | `raw_json` | JSON string | Yes | Sanitized order payload (PII fields stripped) |
| 19 | `source_updated_at` | ISO timestamp | No | Amazon `LastUpdateDate` |
| 20 | `last_updated_at` | ISO timestamp | No | Backend write timestamp |

---

### Tab 3: `ORDER_ITEMS`
Order line-item records from `getOrderItems` or Order Reports.
- **Primary Unique Key**: `order_item_uid` (`<amazon_order_id>__<order_item_id>`)

| # | Column Name | Type | Nullable | Description |
|---|---|---|---|---|
| 1 | `order_item_uid` | string | No | Stable composite ID (`amazon_order_id + "__" + order_item_id`) |
| 2 | `amazon_order_id` | string | No | Foreign key to `ORDERS.amazon_order_id` |
| 3 | `order_item_id` | string | No | Amazon line item ID |
| 4 | `purchase_date_ist` | date (`YYYY-MM-DD`) | No | Denormalized IST order date for fast filtering |
| 5 | `order_status` | string | No | Parent order status |
| 6 | `seller_sku` | string | No | Amazon Seller SKU |
| 7 | `asin` | string | No | Amazon ASIN |
| 8 | `internal_hicks_sku` | string | Yes | Resolved from `SKU_MASTER` (if mapped) |
| 9 | `product_title` | string | Yes | Line-item title |
| 10 | `quantity_ordered` | int | No | Ordered quantity |
| 11 | `quantity_shipped` | int | No | Shipped quantity |
| 12 | `item_price_amount` | float | No | Extended line item gross price (INR) |
| 13 | `item_tax_amount` | float | No | Item tax amount |
| 14 | `shipping_price_amount` | float | No | Shipping charge |
| 15 | `promotion_discount_amount` | float | No | Promotional discount |
| 16 | `currency` | string | No | `INR` |
| 17 | `raw_json` | JSON string | Yes | Sanitized SP-API item JSON |
| 18 | `source_updated_at` | ISO timestamp | No | Parent order/report update timestamp |
| 19 | `last_updated_at` | ISO timestamp | No | Backend write timestamp |

---

### Tab 4: `DAILY_SALES`
Clean daily aggregated analytical table (per IST date + SKU), computed by Python from `ORDERS` + `ORDER_ITEMS` + `REFUNDS` + Sales & Traffic reports.
- **Primary Unique Key**: `daily_sales_uid` (`<date_ist>__<seller_sku>`)

| # | Column Name | Type | Nullable | Description |
|---|---|---|---|---|
| 1 | `daily_sales_uid` | string | No | `<date_ist>__<seller_sku>` |
| 2 | `date_ist` | date (`YYYY-MM-DD`) | No | Business date (IST) |
| 3 | `seller_sku` | string | No | Amazon Seller SKU (or `__ALL__` for store-level traffic rollups) |
| 4 | `asin` | string | Yes | ASIN |
| 5 | `internal_hicks_sku` | string | Yes | Canonical HICKS SKU |
| 6 | `category` | string | Yes | Product category |
| 7 | `ordered_units` | int | No | Total units ordered (excl. invalid duplicates) |
| 8 | `shipped_units` | int | No | Total units shipped |
| 9 | `cancelled_units` | int | No | Cancelled units |
| 10 | `order_count` | int | No | Distinct order count |
| 11 | `ordered_product_sales_inr` | float | No | Gross ordered sales |
| 12 | `shipped_product_sales_inr` | float | No | Shipped sales |
| 13 | `discount_amount_inr` | float | No | Total promotional discounts |
| 14 | `refund_units` | int | No | Units refunded on date |
| 15 | `refund_amount_inr` | float | No | Refund amount on date |
| 16 | `asp_inr` | float | No | Average Selling Price (`ordered_product_sales_inr / ordered_units`) |
| 17 | `sessions` | int | Yes | Traffic sessions (when Sales & Traffic report available) |
| 18 | `page_views` | int | Yes | Page views (when available) |
| 19 | `unit_session_pct` | float | Yes | Conversion rate % (when available) |
| 20 | `data_source` | string | No | `ORDERS_AGG`, `SP_API_TRAFFIC_REPORT`, `MERGED` |
| 21 | `source_updated_at` | ISO timestamp | No | Latest underlying source timestamp |
| 22 | `last_updated_at` | ISO timestamp | No | Backend write timestamp |

---

### Tab 5: `INVENTORY`
Current and snapshot inventory status per SKU/warehouse channel (FBA & MFN).
- **Primary Unique Key**: `inventory_uid` (`<seller_sku>__<fulfilment_channel>`)

| # | Column Name | Type | Nullable | Description |
|---|---|---|---|---|
| 1 | `inventory_uid` | string | No | `<seller_sku>__<fulfilment_channel>` |
| 2 | `seller_sku` | string | No | Amazon Seller SKU |
| 3 | `fnsku` | string | Yes | Amazon Fulfilment Network SKU |
| 4 | `asin` | string | Yes | ASIN |
| 5 | `internal_hicks_sku` | string | Yes | Canonical HICKS SKU |
| 6 | `fulfilment_channel` | string | No | `AFN` or `MFN` |
| 7 | `available_qty` | int | No | Fulfillable / available units |
| 8 | `reserved_qty` | int | No | Reserved units (customer orders, FC transfer, processing) |
| 9 | `inbound_working_qty` | int | No | Inbound working shipment qty |
| 10 | `inbound_shipped_qty` | int | No | Inbound shipped qty |
| 11 | `inbound_receiving_qty` | int | No | Inbound receiving qty |
| 12 | `unfulfillable_qty` | int | No | Damaged/defective/unfulfillable units |
| 13 | `age_0_90_days_qty` | int | Yes | Inventory aged 0–90 days (if ageing report available) |
| 14 | `age_91_180_days_qty` | int | Yes | Inventory aged 91–180 days |
| 15 | `age_181_270_days_qty` | int | Yes | Inventory aged 181–270 days |
| 16 | `age_271_365_days_qty` | int | Yes | Inventory aged 271–365 days |
| 17 | `age_365_plus_days_qty` | int | Yes | Inventory aged 365+ days |
| 18 | `avg_daily_sales_30d` | float | No | Trailing 30-day average daily units sold |
| 19 | `estimated_doi_days` | float | Yes | Estimated Days of Inventory (`available_qty / avg_daily_sales_30d`) |
| 20 | `stockout_risk_level` | string | No | `CRITICAL`, `HIGH`, `MODERATE`, `HEALTHY`, `NO_SALES` |
| 21 | `raw_json` | JSON string | Yes | Raw inventory summary payload |
| 22 | `source_updated_at` | ISO timestamp | No | Amazon inventory snapshot timestamp |
| 23 | `last_updated_at` | ISO timestamp | No | Backend write timestamp |

---

### Tab 6: `RETURNS`
Customer return events from Amazon FBA/MFN Return Reports.
- **Primary Unique Key**: `return_uid`

| # | Column Name | Type | Nullable | Description |
|---|---|---|---|---|
| 1 | `return_uid` | string | No | Deterministic hash/key (`<amazon_order_id>__<seller_sku>__<return_date_utc>__<lpn_or_seq>`) |
| 2 | `amazon_order_id` | string | No | Amazon Order ID |
| 3 | `return_date_utc` | ISO timestamp | No | Return recorded timestamp |
| 4 | `return_date_ist` | date (`YYYY-MM-DD`) | No | Return date (IST) |
| 5 | `seller_sku` | string | No | Seller SKU |
| 6 | `asin` | string | Yes | ASIN |
| 7 | `internal_hicks_sku` | string | Yes | Canonical HICKS SKU |
| 8 | `quantity` | int | No | Returned quantity |
| 9 | `return_reason` | string | Yes | Standardized Amazon return reason |
| 10 | `detailed_disposition` | string | Yes | `SELLABLE`, `DAMAGED`, `CUSTOMER_DAMAGED`, `DEFECTIVE`, etc. |
| 11 | `return_status` | string | Yes | Unit returned status / carrier status |
| 12 | `fulfilment_channel` | string | Yes | `AFN` / `MFN` |
| 13 | `customer_comments` | string | Yes | Anonymized return comment if provided in report |
| 14 | `raw_json` | JSON string | Yes | Raw report row |
| 15 | `source_updated_at` | ISO timestamp | No | Report generation/event timestamp |
| 16 | `last_updated_at` | ISO timestamp | No | Backend write timestamp |

---

### Tab 7: `REFUNDS`
Financial refund transactions linked to orders and settlements.
- **Primary Unique Key**: `refund_uid`

| # | Column Name | Type | Nullable | Description |
|---|---|---|---|---|
| 1 | `refund_uid` | string | No | `<settlement_id_or_fin_event>__<amazon_order_id>__<seller_sku>__<posted_date_utc>` |
| 2 | `amazon_order_id` | string | No | Amazon Order ID |
| 3 | `settlement_id` | string | Yes | Linked Settlement ID (if settled) |
| 4 | `posted_date_utc` | ISO timestamp | No | Financial event posted timestamp |
| 5 | `posted_date_ist` | date (`YYYY-MM-DD`) | No | Financial event date (IST) |
| 6 | `seller_sku` | string | Yes | Seller SKU |
| 7 | `asin` | string | Yes | ASIN |
| 8 | `refund_quantity` | int | No | Refunded units |
| 9 | `principal_refund_inr` | float | No | Product price refunded (positive magnitude or signed — explicitly negative in ledger, stored as positive `refund_amount_inr` + signed breakdown) |
| 10 | `tax_refund_inr` | float | No | Tax refunded |
| 11 | `commission_refund_inr` | float | No | Referral fee refunded by Amazon |
| 12 | `refund_admin_fee_inr` | float | No | Amazon refund administration fee |
| 13 | `net_refund_impact_inr` | float | No | Net seller cashflow impact of refund |
| 14 | `currency` | string | No | `INR` |
| 15 | `raw_json` | JSON string | Yes | Raw financial event JSON |
| 16 | `source_updated_at` | ISO timestamp | No | Financial event timestamp |
| 17 | `last_updated_at` | ISO timestamp | No | Backend write timestamp |

---

### Tab 8: `SETTLEMENTS`
Settlement statement headers from SP-API Settlements / Financial Event Groups.
- **Primary Unique Key**: `settlement_id`

| # | Column Name | Type | Nullable | Description |
|---|---|---|---|---|
| 1 | `settlement_id` | string | No | Amazon Settlement ID / Financial Event Group ID |
| 2 | `settlement_start_date_utc` | ISO timestamp | No | Settlement period start |
| 3 | `settlement_end_date_utc` | ISO timestamp | No | Settlement period end |
| 4 | `deposit_date_utc` | ISO timestamp | Yes | Bank deposit date |
| 5 | `processing_status` | string | No | `OPEN`, `CLOSED` |
| 6 | `gross_sales_amount_inr` | float | No | Gross order charges settled |
| 7 | `total_refunds_inr` | float | No | Total refunds deducted |
| 8 | `total_commission_inr` | float | No | Total referral/marketplace commission |
| 9 | `total_fulfilment_fees_inr` | float | No | Total FBA/Easy Ship fees |
| 10 | `total_other_fees_inr` | float | No | Storage, closing, service fees |
| 11 | `total_reimbursements_inr` | float | No | Reimbursements credited |
| 12 | `total_adjustments_inr` | float | No | Reserve / miscellaneous adjustments |
| 13 | `net_settlement_amount_inr` | float | No | Net payout amount |
| 14 | `currency` | string | No | `INR` |
| 15 | `reconciliation_status` | string | No | `MATCHED`, `VARIANCE_FOUND`, `PENDING` |
| 16 | `raw_json` | JSON string | Yes | Raw settlement summary |
| 17 | `source_updated_at` | ISO timestamp | No | Amazon settlement report timestamp |
| 18 | `last_updated_at` | ISO timestamp | No | Backend write timestamp |

---

### Tab 9: `SETTLEMENT_DETAILS`
Transaction-level settlement lines for reconciliation and fee breakdown.
- **Primary Unique Key**: `settlement_line_uid`

| # | Column Name | Type | Nullable | Description |
|---|---|---|---|---|
| 1 | `settlement_line_uid` | string | No | Deterministic line key (`<settlement_id>__<row_hash_or_seq>`) |
| 2 | `settlement_id` | string | No | Foreign key to `SETTLEMENTS.settlement_id` |
| 3 | `transaction_type` | string | No | `Order`, `Refund`, `ServiceFee`, `Adjustment`, `Reimbursement` |
| 4 | `amazon_order_id` | string | Yes | Linked Order ID |
| 5 | `order_item_code` | string | Yes | Order item code |
| 6 | `seller_sku` | string | Yes | Seller SKU |
| 7 | `posted_date_utc` | ISO timestamp | No | Transaction posted timestamp |
| 8 | `posted_date_ist` | date (`YYYY-MM-DD`) | No | Transaction posted date (IST) |
| 9 | `amount_type` | string | No | `ItemPrice`, `ItemFees`, `Promotion`, `Other` |
| 10 | `amount_description` | string | No | `Principal`, `Commission`, `FBAPerUnitFulfillmentFee`, `FixedClosingFee`, etc. |
| 11 | `amount_inr` | float | No | Signed transaction line amount |
| 12 | `quantity_purchased` | int | Yes | Quantity associated with line |
| 13 | `currency` | string | No | `INR` |
| 14 | `raw_json` | JSON string | Yes | Raw settlement row |
| 15 | `source_updated_at` | ISO timestamp | No | Report timestamp |
| 16 | `last_updated_at` | ISO timestamp | No | Backend write timestamp |

---

### Tab 10: `LISTINGS`
Active and inactive Amazon Seller Central catalog listings.
- **Primary Unique Key**: `seller_sku`

| # | Column Name | Type | Nullable | Description |
|---|---|---|---|---|
| 1 | `seller_sku` | string | No | Amazon Seller SKU |
| 2 | `asin` | string | Yes | ASIN |
| 3 | `product_title` | string | No | Listing title |
| 4 | `listing_status` | string | No | `ACTIVE`, `INACTIVE`, `INCOMPLETE`, `SUPPRESSED` |
| 5 | `brand` | string | Yes | Brand |
| 6 | `category` | string | Yes | Product type / browse category |
| 7 | `fulfilment_channel` | string | Yes | `AFN`, `MFN`, `BOTH` |
| 8 | `listed_price_inr` | float | Yes | Current listed price (read-only) |
| 9 | `open_date` | date (`YYYY-MM-DD`) | Yes | Listing creation date |
| 10 | `item_condition` | string | Yes | `New`, etc. |
| 11 | `attributes_json` | JSON string | Yes | Catalog attributes (dimensions, HSN, browse node) |
| 12 | `source_updated_at` | ISO timestamp | No | Report/Catalog API update time |
| 13 | `last_updated_at` | ISO timestamp | No | Backend write timestamp |

---

### Tab 11: `ADVERTISING`
Prepared schema for future independent Amazon Ads API integration (no fabricated SP-API ad data).
- **Primary Unique Key**: `ad_record_uid` (`<date_ist>__<campaign_id>__<ad_group_id>__<advertised_sku>`)

| # | Column Name | Type | Nullable | Description |
|---|---|---|---|---|
| 1 | `ad_record_uid` | string | No | Composite unique key |
| 2 | `date_ist` | date (`YYYY-MM-DD`) | No | Reporting date (IST) |
| 3 | `profile_id` | string | No | Amazon Ads Profile ID |
| 4 | `campaign_id` | string | No | Campaign ID |
| 5 | `campaign_name` | string | No | Campaign Name |
| 6 | `campaign_type` | string | No | `SPONSORED_PRODUCTS`, `SPONSORED_BRANDS`, `SPONSORED_DISPLAY` |
| 7 | `ad_group_id` | string | Yes | Ad Group ID |
| 8 | `advertised_sku` | string | Yes | Advertised Seller SKU |
| 9 | `asin` | string | Yes | Advertised ASIN |
| 10 | `impressions` | int | No | Ad impressions |
| 11 | `clicks` | int | No | Ad clicks |
| 12 | `spend_inr` | float | No | Ad spend (INR) |
| 13 | `attributed_sales_14d_inr` | float | No | 14-day attributed sales |
| 14 | `attributed_orders_14d` | int | No | 14-day attributed orders |
| 15 | `cpc_inr` | float | Yes | Cost per click |
| 16 | `ctr_pct` | float | Yes | Click-through rate % |
| 17 | `acos_pct` | float | Yes | Advertising Cost of Sales % |
| 18 | `roas` | float | Yes | Return on Ad Spend |
| 19 | `source_updated_at` | ISO timestamp | No | Ads API report timestamp |
| 20 | `last_updated_at` | ISO timestamp | No | Backend write timestamp |

---

### Tab 12: `SYNC_LOGS`
Immutable audit & execution log for sync jobs, manual triggers, and security/admin actions.
- **Primary Unique Key**: `sync_log_id`

| # | Column Name | Type | Nullable | Description |
|---|---|---|---|---|
| 1 | `sync_log_id` | string (UUID) | No | Unique log entry ID |
| 2 | `job_name` | string | No | e.g. `orders_sync`, `inventory_sync`, `settlements_sync`, `admin_sku_edit` |
| 3 | `trigger_source` | string | No | `CRON`, `MANUAL_API`, `STARTUP` |
| 4 | `triggered_by` | string | No | `system` or authenticated user email |
| 5 | `started_at_utc` | ISO timestamp | No | Execution start time |
| 6 | `finished_at_utc` | ISO timestamp | Yes | Execution end time |
| 7 | `status` | string | No | `RUNNING`, `SUCCESS`, `PARTIAL`, `FAILED`, `BLOCKED` |
| 8 | `records_fetched` | int | No | Source records fetched |
| 9 | `records_inserted` | int | No | New rows inserted |
| 10 | `records_updated` | int | No | Existing rows updated |
| 11 | `checkpoint_before` | string | Yes | Checkpoint value before run |
| 12 | `checkpoint_after` | string | Yes | Checkpoint value after run |
| 13 | `error_code` | string | Yes | Sanitized error code (no credentials) |
| 14 | `error_message` | string | Yes | Sanitized error summary |
| 15 | `source_updated_at` | ISO timestamp | No | Event timestamp |
| 16 | `last_updated_at` | ISO timestamp | No | Backend write timestamp |

---

### Tab 13: `REPORT_JOBS`
Amazon SP-API Reports lifecycle state machine for idempotent report recovery.
- **Primary Unique Key**: `report_job_uid` (`<report_type>__<report_id_or_pending_uuid>`)

| # | Column Name | Type | Nullable | Description |
|---|---|---|---|---|
| 1 | `report_job_uid` | string | No | Unique report job key |
| 2 | `report_type` | string | No | SP-API report type (e.g. `GET_MERCHANT_LISTINGS_ALL_DATA`) |
| 3 | `amazon_report_id` | string | Yes | SP-API `reportId` |
| 4 | `report_document_id` | string | Yes | SP-API `reportDocumentId` |
| 5 | `data_start_time_utc` | ISO timestamp | Yes | Requested window start |
| 6 | `data_end_time_utc` | ISO timestamp | Yes | Requested window end |
| 7 | `amazon_processing_status` | string | No | `IN_QUEUE`, `IN_PROGRESS`, `DONE`, `CANCELLED`, `FATAL` |
| 8 | `local_pipeline_status` | string | No | `REQUESTED`, `DOWNLOADED`, `PARSED`, `WRITTEN`, `FAILED` |
| 9 | `retry_count` | int | No | Retry counter |
| 10 | `rows_parsed` | int | No | Parsed record count |
| 11 | `rows_written` | int | No | Persisted record count |
| 12 | `error_message` | string | Yes | Sanitized error info |
| 13 | `source_updated_at` | ISO timestamp | No | Amazon report status update time |
| 14 | `last_updated_at` | ISO timestamp | No | Backend write timestamp |

---

### Tab 14: `ALERTS`
Actionable management alerts generated by analytics & anomaly engines.
- **Primary Unique Key**: `alert_id`

| # | Column Name | Type | Nullable | Description |
|---|---|---|---|---|
| 1 | `alert_id` | string | No | Deterministic key (`<alert_type>__<entity_key>__<date_ist>`) |
| 2 | `alert_type` | string | No | `STOCKOUT_RISK`, `HIGH_RETURN_RATE`, `SALES_DECLINE`, `SETTLEMENT_VARIANCE`, `UNMAPPED_SKU`, `SYNC_FAILURE` |
| 3 | `severity` | string | No | `CRITICAL`, `HIGH`, `MEDIUM`, `INFO` |
| 4 | `entity_type` | string | No | `SKU`, `ORDER`, `SETTLEMENT`, `JOB`, `SYSTEM` |
| 5 | `entity_id` | string | No | SKU, Settlement ID, Job name, etc. |
| 6 | `title` | string | No | Concise alert headline |
| 7 | `description` | string | No | Evidence-backed description with real figures |
| 8 | `status` | string | No | `OPEN`, `ACKNOWLEDGED`, `RESOLVED` |
| 9 | `metric_value` | string | Yes | Observed metric value |
| 10 | `threshold_value` | string | Yes | Triggered threshold |
| 11 | `source_updated_at` | ISO timestamp | No | Detection timestamp |
| 12 | `last_updated_at` | ISO timestamp | No | Backend write timestamp |

---

### Tab 15: `DAILY_SNAPSHOT`
Once-daily store-wide management snapshot for fast historical KPI curves & executive briefings.
- **Primary Unique Key**: `snapshot_date_ist`

| # | Column Name | Type | Nullable | Description |
|---|---|---|---|---|
| 1 | `snapshot_date_ist` | date (`YYYY-MM-DD`) | No | Snapshot business date (IST) |
| 2 | `ordered_sales_inr` | float | No | Day ordered sales |
| 3 | `shipped_sales_inr` | float | No | Day shipped sales |
| 4 | `units_ordered` | int | No | Day ordered units |
| 5 | `order_count` | int | No | Day distinct orders |
| 6 | `aov_inr` | float | No | Average order value |
| 7 | `returns_units` | int | No | Day returned units |
| 8 | `refunds_inr` | float | No | Day refund value |
| 9 | `return_rate_pct` | float | No | Trailing/day return rate % |
| 10 | `net_settlement_inr` | float | No | Settled net payout posted on date |
| 11 | `estimated_contribution_inr` | float | Yes | Estimated contribution profit (only where landed costs exist) |
| 12 | `ad_spend_inr` | float | Yes | Null/blank until Amazon Ads API is connected |
| 13 | `active_sku_count` | int | No | Active SKUs count |
| 14 | `low_stock_sku_count` | int | No | SKUs in `CRITICAL` or `HIGH` stockout risk |
| 15 | `summary_json` | JSON string | Yes | Top winners/losers & data completeness flags |
| 16 | `source_updated_at` | ISO timestamp | No | Snapshot computation timestamp |
| 17 | `last_updated_at` | ISO timestamp | No | Backend write timestamp |

---

### Tab 16: `CONFIG`
Key-value configuration store for sync checkpoints, profitability assumptions, alert thresholds, and system metadata.
- **Primary Unique Key**: `config_key`

| # | Column Name | Type | Nullable | Description |
|---|---|---|---|---|
| 1 | `config_key` | string | No | Unique key (e.g., `checkpoint:orders`, `threshold:high_return_pct`, `assumption:default_gst_pct`) |
| 2 | `config_group` | string | No | `CHECKPOINT`, `PROFITABILITY`, `ALERT_THRESHOLD`, `SYSTEM` |
| 3 | `config_value` | string | No | Scalar string or JSON value |
| 4 | `value_type` | string | No | `STRING`, `INT`, `FLOAT`, `BOOL`, `JSON`, `TIMESTAMP` |
| 5 | `description` | string | Yes | Human-readable purpose |
| 6 | `updated_by` | string | No | `system` or admin email |
| 7 | `source_updated_at` | ISO timestamp | No | Logical change timestamp |
| 8 | `last_updated_at` | ISO timestamp | No | Backend write timestamp |
