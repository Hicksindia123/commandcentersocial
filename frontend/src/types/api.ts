export type DatePreset =
  | "today"
  | "yesterday"
  | "last_7_days"
  | "last_30_days"
  | "mtd"
  | "previous_month"
  | "qtd"
  | "ytd"
  | "custom";

export interface DateFilterState {
  preset: DatePreset;
  startDate?: string;
  endDate?: string;
}

export interface AuthUser {
  email: string;
  role: "admin" | "viewer";
}

export interface LoginResponse {
  access_token: string;
  token_type: string;
  expires_in_minutes: number;
  user: AuthUser;
}

export interface OverviewResponse {
  window: {
    preset: string;
    start_date: string;
    end_date: string;
    prev_start_date: string;
    prev_end_date: string;
  };
  kpis: {
    total_ordered_sales_inr: number;
    sales_growth_pct: number | null;
    units_ordered: number;
    units_growth_pct: number | null;
    order_count: number;
    aov_inr: number;
    total_returns: number;
    return_rate_pct: number;
    net_settlement_inr: number;
    estimated_contribution_profit_inr: number | null;
    estimated_contribution_is_estimated: boolean;
    advertising_spend_inr: number | null;
    ads_connected: boolean;
  };
  trends: Array<{
    date_ist: string;
    ordered_sales_inr: number;
    units_ordered: number;
    order_count: number;
  }>;
  best_performing_products: ProductScoreItem[];
  poor_performing_products: ProductScoreItem[];
  freshness: {
    last_successful_sync_utc: string | null;
    by_job: Record<string, string>;
    recent_failures_count: number;
  };
}

export interface SalesBreakdownRow {
  seller_sku?: string;
  asin?: string;
  category?: string;
  ordered_sales_inr: number;
  units_ordered: number;
  order_count: number;
  asp_inr: number;
  revenue_share_pct: number;
  growth_pct?: number | null;
}

export interface SalesIntelligenceResponse {
  window: { preset: string; start_date: string; end_date: string };
  granularity: "daily" | "weekly" | "monthly" | "yearly";
  total_ordered_sales_inr: number;
  series: Array<{
    period: string;
    ordered_sales_inr: number;
    units_ordered: number;
    order_count: number;
    asp_inr: number;
  }>;
  by_sku: SalesBreakdownRow[];
  by_asin: SalesBreakdownRow[];
  by_category: SalesBreakdownRow[];
}

export interface ProductScoreItem {
  seller_sku: string;
  internal_hicks_sku: string | null;
  product_name: string;
  asin: string | null;
  units_sold: number;
  ordered_sales_inr: number;
  asp_inr: number;
  returns: number;
  return_rate_pct: number;
  available_inventory: number;
  estimated_contribution_inr: number | null;
  sales_growth_pct: number | null;
  performance_score: number;
  classifications: string[];
}

export interface ProductsResponse {
  window: { preset: string; start_date: string; end_date: string };
  items: ProductScoreItem[];
}

export interface ProfitabilityItem {
  seller_sku: string;
  internal_hicks_sku: string | null;
  product_name: string;
  asin: string | null;
  ordered_units: number;
  refund_units: number;
  net_units: number;
  sales_revenue_inr: number;
  discounts_inr: number;
  refunds_inr: number;
  net_revenue_inr: number;
  marketplace_fees_inr: number;
  fulfilment_charges_inr: number;
  advertising_cost_inr: number;
  landed_unit_cost_inr: number | null;
  product_cost_inr: number | null;
  other_attributable_costs_inr: number;
  estimated_contribution_inr: number | null;
  estimated_margin_pct: number | null;
  is_estimated: boolean;
  estimation_status: string;
  data_lineage: {
    revenue_and_refunds: string;
    fees_source: string;
    cogs_source: string;
    ad_cost_source: string;
  };
}

export interface ProfitabilityResponse {
  window: { preset: string; start_date: string; end_date: string };
  summary: {
    sales_revenue_inr: number;
    discounts_inr: number;
    refunds_inr: number;
    net_revenue_inr: number;
    product_cost_inr: number;
    marketplace_fees_inr: number;
    fulfilment_charges_inr: number;
    advertising_cost_inr: number;
    other_attributable_costs_inr: number;
    estimated_contribution_inr: number | null;
    estimated_margin_pct: number | null;
    cost_coverage_pct: number;
    skus_with_landed_cost: number;
    skus_missing_landed_cost: number;
    is_estimated: boolean;
    disclaimer: string;
  };
  assumptions_applied: {
    fallback_marketplace_fee_pct: number;
    fallback_fulfilment_per_unit_inr: number;
    target_inventory_cover_days: number;
  };
  items: ProfitabilityItem[];
}

export interface InventoryItem {
  inventory_uid: string;
  seller_sku: string;
  internal_hicks_sku: string | null;
  asin: string | null;
  fulfilment_channel: string;
  available_qty: number;
  reserved_qty: number;
  inbound_qty: number;
  avg_daily_sales_30d: number;
  estimated_doi_days: number | null;
  stockout_risk_level: string;
  suggested_replenishment_qty: number;
  replenishment_note: string;
}

export interface InventoryResponse {
  target_cover_days: number;
  summary: {
    total_skus: number;
    total_available_units: number;
    total_reserved_units: number;
    total_inbound_units: number;
    stockout_risk_count: number;
    slow_moving_count: number;
  };
  items: InventoryItem[];
  stockout_alerts: InventoryItem[];
  slow_moving_products: InventoryItem[];
}

export interface ReturnsResponse {
  window: { preset: string; start_date: string; end_date: string };
  summary: {
    total_return_qty: number;
    overall_return_rate_pct: number;
    total_refund_value_inr: number;
    high_risk_sku_count: number;
  };
  by_reason: Array<{ reason: string; quantity: number }>;
  by_sku: Array<{
    seller_sku: string;
    return_qty: number;
    ordered_units: number;
    return_rate_pct: number | null;
    refund_value_inr: number;
    high_risk: boolean;
  }>;
  high_risk_products: Array<{
    seller_sku: string;
    return_qty: number;
    ordered_units: number;
    return_rate_pct: number | null;
    refund_value_inr: number;
    high_risk: boolean;
  }>;
  monthly_analysis: Array<{
    month: string;
    return_qty: number;
    refund_value_inr: number;
  }>;
}

export interface SettlementsResponse {
  window: { preset: string; start_date: string; end_date: string };
  comparison: {
    window_order_sales_inr: number;
    settled_gross_sales_inr: number;
    settled_refunds_inr: number;
    settled_fees_inr: number;
    actual_net_settlement_inr: number;
    unmatched_sales_difference_inr: number;
    variance_settlements_count: number;
  };
  settlements: Array<Record<string, unknown>>;
  transactions: Array<Record<string, unknown>>;
  transactions_total_count: number;
}

export interface AdvertisingResponse {
  connected: boolean;
  status?: { connected: boolean; reason: string };
  summary: {
    impressions: number;
    clicks: number;
    spend_inr: number;
    attributed_sales_14d_inr: number;
    cpc_inr: number;
    ctr_pct: number;
    acos_pct: number | null;
    roas: number | null;
  } | null;
  campaigns: Array<Record<string, unknown>>;
}

export interface AlertItem {
  alert_id: string;
  alert_type: string;
  severity: string;
  entity_type: string;
  entity_id: string;
  title: string;
  description: string;
  status: "OPEN" | "ACKNOWLEDGED" | "RESOLVED";
  metric_value: string | null;
  threshold_value: string | null;
  last_updated_at: string;
}

export interface SkuMasterItem {
  master_record_id: string;
  internal_hicks_sku: string | null;
  channel: string;
  channel_sku: string;
  asin: string | null;
  product_name: string;
  category: string | null;
  brand: string | null;
  landed_cost_inr: number | null;
  packaging_cost_inr: number | null;
  other_unit_cost_inr: number | null;
  cost_source: string;
  product_status: "ACTIVE" | "INACTIVE" | "DISCONTINUED";
  mapping_status: "MAPPED" | "UNMAPPED";
  channel_mappings_json: string | null;
  last_updated_at: string;
}

export interface AutomationJobStatus {
  job_name: string;
  display_name: string;
  cron_expression: string;
  interval_minutes: number;
  description: string;
  last_successful_sync_utc: string | null;
  next_scheduled_sync_utc: string;
  last_run_status: string;
  last_error_message: string | null;
  last_imported_count: number;
  freshness_status: "FRESH" | "STALE" | "NEVER_RUN";
}

export interface AutomationStatusResponse {
  generated_at_utc: string;
  ist_date: string;
  summary: {
    total_jobs: number;
    fresh_jobs: number;
    stale_or_unrun_jobs: number;
    failed_runs_count: number;
    pending_or_failed_reports: number;
  };
  jobs: AutomationJobStatus[];
  failed_jobs: Array<Record<string, unknown>>;
  recent_logs: Array<Record<string, unknown>>;
  report_jobs: Array<Record<string, unknown>>;
}

export interface AiBiResponse {
  question: string;
  intent: string;
  read_only_guaranteed: boolean;
  reporting_period: Record<string, unknown> | null;
  answer: string;
  metrics: Record<string, unknown>;
  supporting_items: Array<Record<string, unknown>>;
  data_limitations: string[];
}

export interface DailyBriefingResponse {
  generated_at_utc: string;
  briefing_date_ist: string;
  mtd_window: { start_date: string; end_date: string };
  yesterday_sales: {
    date_ist: string;
    ordered_sales_inr: number;
    units_ordered: number;
    order_count: number;
    aov_inr: number;
    returns: number;
    return_rate_pct: number;
    sales_growth_vs_prior_day_pct: number | null;
  };
  month_to_date_sales: {
    start_date: string;
    end_date: string;
    ordered_sales_inr: number;
    units_ordered: number;
    order_count: number;
    net_settlement_inr: number;
    estimated_contribution_profit_inr: number | null;
    previous_month_sales_inr: number;
  };
  best_performing_products: ProductScoreItem[];
  declining_products: ProductScoreItem[];
  inventory_alerts: InventoryItem[];
  return_alerts: Array<{
    seller_sku: string;
    return_qty: number;
    ordered_units: number;
    return_rate_pct: number | null;
    refund_value_inr: number;
  }>;
  settlement_issues: Array<Record<string, unknown>>;
  important_business_changes: string[];
  suggested_management_actions: string[];
}
