import {
  Activity,
  IndianRupee,
  Megaphone,
  PackageCheck,
  RotateCcw,
  ShoppingCart,
  Wallet,
} from "lucide-react";
import { EChartBox } from "@/components/ui/EChartBox";
import { EmptyState, KpiCard, PageSkeleton } from "@/components/ui/KpiCard";
import { Badge, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/primitives";
import { useCachedAnalytics } from "@/hooks/useCachedAnalytics";
import { useDateFilter } from "@/hooks/useDateFilter";
import { apiClient } from "@/services/apiClient";
import { formatInr, formatNumber, formatPct } from "@/utils/format";

export function ExecutiveOverviewPage() {
  const { filter } = useDateFilter();
  const cacheKey = `overview:${filter.preset}:${filter.startDate ?? ""}:${filter.endDate ?? ""}`;

  const { data, isLoading, isFromCache, cachedAt, error } = useCachedAnalytics(cacheKey, () =>
    apiClient.getOverview(filter)
  );

  if (isLoading) return <PageSkeleton />;
  if (error && !data) {
    return (
      <EmptyState
        title="Unable to load Executive Overview"
        description={error instanceof Error ? error.message : "Backend request failed."}
      />
    );
  }
  if (!data) return null;

  const { kpis, trends, best_performing_products, poor_performing_products, freshness, window } =
    data;

  const trendOption = {
    tooltip: { trigger: "axis" },
    legend: { data: ["Ordered Sales (INR)", "Orders"] },
    grid: { left: 55, right: 55, top: 35, bottom: 30 },
    xAxis: { type: "category", data: trends.map((t) => t.date_ist) },
    yAxis: [
      { type: "value", name: "Sales (INR)" },
      { type: "value", name: "Orders" },
    ],
    series: [
      {
        name: "Ordered Sales (INR)",
        type: "bar",
        data: trends.map((t) => t.ordered_sales_inr),
        itemStyle: { color: "#2563eb", borderRadius: [4, 4, 0, 0] },
      },
      {
        name: "Orders",
        type: "line",
        yAxisIndex: 1,
        smooth: true,
        data: trends.map((t) => t.order_count),
        itemStyle: { color: "#10b981" },
      },
    ],
  };

  return (
    <div className="space-y-5">
      {/* Header & Data Freshness */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-lg font-semibold">Executive Overview</h1>
          <p className="text-xs text-muted-foreground">
            Reporting Period: {window.start_date} to {window.end_date} (IST)
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <Badge variant="outline">
            <Activity className="mr-1 h-3 w-3" />
            Last Sync: {freshness.last_successful_sync_utc ?? "Not synced yet"}
          </Badge>
          {isFromCache && cachedAt && (
            <Badge variant="warning">
              IndexedDB Cache ({new Date(cachedAt).toLocaleTimeString()})
            </Badge>
          )}
        </div>
      </div>

      {/* KPI Grid */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          title="Total Ordered Sales"
          value={formatInr(kpis.total_ordered_sales_inr)}
          growthPct={kpis.sales_growth_pct}
          subtitle={`vs ${window.prev_start_date} – ${window.prev_end_date}`}
          icon={<IndianRupee className="h-4 w-4" />}
        />
        <KpiCard
          title="Units Ordered"
          value={formatNumber(kpis.units_ordered)}
          growthPct={kpis.units_growth_pct}
          subtitle={`${formatNumber(kpis.order_count)} orders`}
          icon={<PackageCheck className="h-4 w-4" />}
        />
        <KpiCard
          title="Average Order Value"
          value={formatInr(kpis.aov_inr)}
          subtitle={`${formatNumber(kpis.order_count)} distinct orders`}
          icon={<ShoppingCart className="h-4 w-4" />}
        />
        <KpiCard
          title="Returns & Return Rate"
          value={`${formatNumber(kpis.total_returns)} (${formatPct(kpis.return_rate_pct)})`}
          subtitle="Units returned in period"
          badgeVariant={kpis.return_rate_pct >= 10 ? "danger" : "outline"}
          icon={<RotateCcw className="h-4 w-4" />}
        />
        <KpiCard
          title="Net Settlement"
          value={formatInr(kpis.net_settlement_inr)}
          subtitle="Settled payouts in period"
          icon={<Wallet className="h-4 w-4" />}
        />
        <KpiCard
          title="Est. Contribution Profit"
          value={formatInr(kpis.estimated_contribution_profit_inr)}
          badgeText="Estimated"
          badgeVariant="warning"
          tooltip="Computed from actual revenue/fees minus manual landed cost assumptions"
          subtitle={
            kpis.estimated_contribution_profit_inr === null
              ? "Add landed costs in SKU Master"
              : "Excludes unsettled/unconfigured COGS"
          }
        />
        <KpiCard
          title="Advertising Spend"
          value={kpis.ads_connected ? formatInr(kpis.advertising_spend_inr) : "Not Connected"}
          badgeText={kpis.ads_connected ? "Ads API" : "Disconnected"}
          badgeVariant={kpis.ads_connected ? "success" : "outline"}
          subtitle="Separate Amazon Ads API"
          icon={<Megaphone className="h-4 w-4" />}
        />
      </div>

      {/* Trend Chart */}
      <Card>
        <CardHeader>
          <CardTitle>
            Ordered Sales & Order Volume Trend ({window.start_date} to {window.end_date})
          </CardTitle>
        </CardHeader>
        <CardContent>
          {trends.length === 0 ? (
            <EmptyState
              title="No daily sales records in this window"
              description="Run an Orders sync or adjust the global date filter."
            />
          ) : (
            <EChartBox option={trendOption} height={320} />
          )}
        </CardContent>
      </Card>

      {/* Best & Poor Performing Products */}
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Best-Performing Products (Top 5 by Sales)</CardTitle>
          </CardHeader>
          <CardContent>
            <div className="space-y-2 text-xs">
              {best_performing_products.length === 0 ? (
                <p className="text-muted-foreground">No product data available.</p>
              ) : (
                best_performing_products.map((p) => (
                  <div
                    key={p.seller_sku}
                    className="flex items-center justify-between rounded-md border border-border p-2.5"
                  >
                    <div className="min-w-0 pr-2">
                      <div className="truncate font-medium">{p.product_name}</div>
                      <div className="text-muted-foreground">
                        {p.seller_sku} · {formatNumber(p.units_sold)} units
                      </div>
                    </div>
                    <div className="text-right">
                      <div className="font-semibold">{formatInr(p.ordered_sales_inr)}</div>
                      <Badge variant="success">Score {p.performance_score}</Badge>
                    </div>
                  </div>
                ))
              )}
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Products Requiring Attention (Lowest Score)</CardTitle>
          </CardHeader>
          <CardContent>
            <div className="space-y-2 text-xs">
              {poor_performing_products.length === 0 ? (
                <p className="text-muted-foreground">No product data available.</p>
              ) : (
                poor_performing_products.map((p) => (
                  <div
                    key={p.seller_sku}
                    className="flex items-center justify-between rounded-md border border-border p-2.5"
                  >
                    <div className="min-w-0 pr-2">
                      <div className="truncate font-medium">{p.product_name}</div>
                      <div className="text-muted-foreground">
                        {p.seller_sku} · Return {formatPct(p.return_rate_pct)} · Stock{" "}
                        {formatNumber(p.available_inventory)}
                      </div>
                    </div>
                    <div className="text-right">
                      <div className="font-semibold">{formatInr(p.ordered_sales_inr)}</div>
                      <Badge variant="warning">Score {p.performance_score}</Badge>
                    </div>
                  </div>
                ))
              )}
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
