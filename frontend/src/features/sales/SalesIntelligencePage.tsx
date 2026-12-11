import { useState } from "react";
import type { ColumnDef } from "@tanstack/react-table";
import { DataTable } from "@/components/ui/DataTable";
import { EChartBox } from "@/components/ui/EChartBox";
import { EmptyState, PageSkeleton } from "@/components/ui/KpiCard";
import { Button, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/primitives";
import { useCachedAnalytics } from "@/hooks/useCachedAnalytics";
import { useDateFilter } from "@/hooks/useDateFilter";
import { apiClient } from "@/services/apiClient";
import type { SalesBreakdownRow } from "@/types/api";
import { formatInr, formatNumber, formatPct } from "@/utils/format";

export function SalesIntelligencePage() {
  const { filter, globalSearch } = useDateFilter();
  const [granularity, setGranularity] = useState<"daily" | "weekly" | "monthly" | "yearly">(
    "daily"
  );
  const [tab, setTab] = useState<"sku" | "asin" | "category">("sku");

  const cacheKey = `sales:${granularity}:${filter.preset}:${filter.startDate ?? ""}:${
    filter.endDate ?? ""
  }`;
  const { data, isLoading, error } = useCachedAnalytics(cacheKey, () =>
    apiClient.getSales(filter, granularity)
  );

  if (isLoading) return <PageSkeleton />;
  if (error && !data) {
    return (
      <EmptyState
        title="Unable to load Sales Intelligence"
        description={error instanceof Error ? error.message : "Backend request failed."}
      />
    );
  }
  if (!data) return null;

  const chartOption = {
    tooltip: { trigger: "axis" },
    legend: { data: ["Ordered Sales (INR)", "Units Sold"] },
    xAxis: { type: "category", data: data.series.map((s) => s.period) },
    yAxis: [
      { type: "value", name: "INR" },
      { type: "value", name: "Units" },
    ],
    series: [
      {
        name: "Ordered Sales (INR)",
        type: "line",
        smooth: true,
        data: data.series.map((s) => s.ordered_sales_inr),
        itemStyle: { color: "#2563eb" },
      },
      {
        name: "Units Sold",
        type: "bar",
        yAxisIndex: 1,
        data: data.series.map((s) => s.units_ordered),
        itemStyle: { color: "#64748b" },
      },
    ],
  };

  const rows = tab === "sku" ? data.by_sku : tab === "asin" ? data.by_asin : data.by_category;
  const keyField = tab === "sku" ? "seller_sku" : tab === "asin" ? "asin" : "category";

  const columns: ColumnDef<SalesBreakdownRow, unknown>[] = [
    {
      accessorKey: keyField,
      header: tab.toUpperCase(),
    },
    {
      accessorKey: "ordered_sales_inr",
      header: "Ordered Sales (INR)",
      cell: ({ row }) => formatInr(row.original.ordered_sales_inr),
    },
    {
      accessorKey: "units_ordered",
      header: "Units",
      cell: ({ row }) => formatNumber(row.original.units_ordered),
    },
    {
      accessorKey: "order_count",
      header: "Orders",
      cell: ({ row }) => formatNumber(row.original.order_count),
    },
    {
      accessorKey: "asp_inr",
      header: "ASP (INR)",
      cell: ({ row }) => formatInr(row.original.asp_inr),
    },
    {
      accessorKey: "revenue_share_pct",
      header: "Contribution %",
      cell: ({ row }) => formatPct(row.original.revenue_share_pct),
    },
    ...(tab === "sku"
      ? [
          {
            accessorKey: "growth_pct",
            header: "Growth %",
            cell: ({ row }: { row: { original: SalesBreakdownRow } }) =>
              row.original.growth_pct === null || row.original.growth_pct === undefined
                ? "—"
                : formatPct(row.original.growth_pct),
          },
        ]
      : []),
  ];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-lg font-semibold">Sales Intelligence</h1>
          <p className="text-xs text-muted-foreground">
            {data.window.start_date} to {data.window.end_date} · Total Ordered Sales:{" "}
            {formatInr(data.total_ordered_sales_inr)}
          </p>
        </div>
        <div className="flex gap-1">
          {(["daily", "weekly", "monthly", "yearly"] as const).map((g) => (
            <Button
              key={g}
              size="sm"
              variant={granularity === g ? "primary" : "outline"}
              onClick={() => setGranularity(g)}
            >
              {g.charAt(0).toUpperCase() + g.slice(1)}
            </Button>
          ))}
        </div>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>
            Sales & Units Trend ({granularity.toUpperCase()} · {data.window.start_date} to{" "}
            {data.window.end_date})
          </CardTitle>
        </CardHeader>
        <CardContent>
          {data.series.length === 0 ? (
            <EmptyState
              title="No sales trend data"
              description="No DAILY_SALES rows exist for the selected reporting period."
            />
          ) : (
            <EChartBox option={chartOption} height={300} />
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="flex flex-row items-center justify-between">
          <CardTitle>Sales Breakdown</CardTitle>
          <div className="flex gap-1">
            {(["sku", "asin", "category"] as const).map((t) => (
              <Button
                key={t}
                size="sm"
                variant={tab === t ? "primary" : "outline"}
                onClick={() => setTab(t)}
              >
                By {t.toUpperCase()}
              </Button>
            ))}
          </div>
        </CardHeader>
        <CardContent>
          <DataTable data={rows} columns={columns} searchFilter={globalSearch} />
        </CardContent>
      </Card>
    </div>
  );
}
