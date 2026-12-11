import type { ColumnDef } from "@tanstack/react-table";
import { DataTable } from "@/components/ui/DataTable";
import { EChartBox } from "@/components/ui/EChartBox";
import { EmptyState, KpiCard, PageSkeleton } from "@/components/ui/KpiCard";
import { Badge, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/primitives";
import { useCachedAnalytics } from "@/hooks/useCachedAnalytics";
import { useDateFilter } from "@/hooks/useDateFilter";
import { apiClient } from "@/services/apiClient";
import { formatInr, formatNumber, formatPct } from "@/utils/format";

export function ReturnsIntelligencePage() {
  const { filter, globalSearch } = useDateFilter();
  const cacheKey = `returns:${filter.preset}:${filter.startDate ?? ""}:${filter.endDate ?? ""}`;
  const { data, isLoading, error } = useCachedAnalytics(cacheKey, () =>
    apiClient.getReturns(filter)
  );

  if (isLoading) return <PageSkeleton />;
  if (error && !data) {
    return (
      <EmptyState
        title="Unable to load Returns Intelligence"
        description={error instanceof Error ? error.message : "Backend request failed."}
      />
    );
  }
  if (!data) return null;

  const reasonsOption = {
    tooltip: { trigger: "axis" },
    xAxis: { type: "category", data: data.by_reason.map((r) => r.reason) },
    yAxis: { type: "value", name: "Return Units" },
    series: [
      {
        name: "Units Returned",
        type: "bar",
        data: data.by_reason.map((r) => r.quantity),
        itemStyle: { color: "#e11d48", borderRadius: [4, 4, 0, 0] },
      },
    ],
  };

  const columns: ColumnDef<ReturnsSkuRow, unknown>[] = [
    { accessorKey: "seller_sku", header: "Seller SKU" },
    {
      accessorKey: "return_qty",
      header: "Returned Units",
      cell: ({ row }) => formatNumber(row.original.return_qty),
    },
    {
      accessorKey: "ordered_units",
      header: "Ordered Units",
      cell: ({ row }) => formatNumber(row.original.ordered_units),
    },
    {
      accessorKey: "return_rate_pct",
      header: "Return Rate",
      cell: ({ row }) => formatPct(row.original.return_rate_pct),
    },
    {
      accessorKey: "refund_value_inr",
      header: "Refund Value (INR)",
      cell: ({ row }) => formatInr(row.original.refund_value_inr),
    },
    {
      accessorKey: "high_risk",
      header: "Risk Flag",
      cell: ({ row }) =>
        row.original.high_risk ? (
          <Badge variant="danger">HIGH RISK (&gt;=10%)</Badge>
        ) : (
          <Badge variant="outline">Normal</Badge>
        ),
    },
  ];

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-lg font-semibold">Returns Intelligence</h1>
        <p className="text-xs text-muted-foreground">
          Reporting Period: {data.window.start_date} to {data.window.end_date}
        </p>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard title="Returned Units" value={formatNumber(data.summary.total_return_qty)} />
        <KpiCard
          title="Overall Return Rate"
          value={formatPct(data.summary.overall_return_rate_pct)}
          badgeVariant={data.summary.overall_return_rate_pct >= 10 ? "danger" : "outline"}
        />
        <KpiCard title="Refund Value" value={formatInr(data.summary.total_refund_value_inr)} />
        <KpiCard
          title="High-Risk SKUs"
          value={formatNumber(data.summary.high_risk_sku_count)}
          badgeVariant={data.summary.high_risk_sku_count > 0 ? "danger" : "success"}
        />
      </div>

      <Card>
        <CardHeader>
          <CardTitle>
            Return Reasons Breakdown ({data.window.start_date} to {data.window.end_date})
          </CardTitle>
        </CardHeader>
        <CardContent>
          {data.by_reason.length === 0 ? (
            <EmptyState title="No return events" description="Zero return events recorded in window." />
          ) : (
            <EChartBox option={reasonsOption} height={260} />
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>SKU-wise Return Trends</CardTitle>
        </CardHeader>
        <CardContent>
          <DataTable data={data.by_sku} columns={columns} searchFilter={globalSearch} />
        </CardContent>
      </Card>
    </div>
  );
}

type ReturnsSkuRow = {
  seller_sku: string;
  return_qty: number;
  ordered_units: number;
  return_rate_pct: number | null;
  refund_value_inr: number;
  high_risk: boolean;
};
