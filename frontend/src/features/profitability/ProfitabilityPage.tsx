import type { ColumnDef } from "@tanstack/react-table";
import { AlertTriangle } from "lucide-react";
import { DataTable } from "@/components/ui/DataTable";
import { EmptyState, KpiCard, PageSkeleton } from "@/components/ui/KpiCard";
import { Badge, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/primitives";
import { useCachedAnalytics } from "@/hooks/useCachedAnalytics";
import { useDateFilter } from "@/hooks/useDateFilter";
import { apiClient } from "@/services/apiClient";
import type { ProfitabilityItem } from "@/types/api";
import { formatInr, formatNumber, formatPct } from "@/utils/format";

export function ProfitabilityPage() {
  const { filter, globalSearch } = useDateFilter();
  const cacheKey = `profitability:${filter.preset}:${filter.startDate ?? ""}:${
    filter.endDate ?? ""
  }`;
  const { data, isLoading, error } = useCachedAnalytics(cacheKey, () =>
    apiClient.getProfitability(filter)
  );

  if (isLoading) return <PageSkeleton />;
  if (error && !data) {
    return (
      <EmptyState
        title="Unable to load Profitability Intelligence"
        description={error instanceof Error ? error.message : "Backend request failed."}
      />
    );
  }
  if (!data) return null;

  const { summary, items, window } = data;

  const columns: ColumnDef<ProfitabilityItem, unknown>[] = [
    { accessorKey: "seller_sku", header: "Seller SKU" },
    {
      accessorKey: "product_name",
      header: "Product",
      cell: ({ row }) => (
        <div className="max-w-xs truncate font-medium">{row.original.product_name}</div>
      ),
    },
    {
      accessorKey: "net_units",
      header: "Net Units",
      cell: ({ row }) => formatNumber(row.original.net_units),
    },
    {
      accessorKey: "net_revenue_inr",
      header: "Net Revenue (Actual)",
      cell: ({ row }) => formatInr(row.original.net_revenue_inr),
    },
    {
      accessorKey: "product_cost_inr",
      header: "COGS (Manual)",
      cell: ({ row }) => formatInr(row.original.product_cost_inr),
    },
    {
      accessorKey: "marketplace_fees_inr",
      header: "Mkt Fees",
      cell: ({ row }) => formatInr(row.original.marketplace_fees_inr),
    },
    {
      accessorKey: "fulfilment_charges_inr",
      header: "Fulfilment",
      cell: ({ row }) => formatInr(row.original.fulfilment_charges_inr),
    },
    {
      accessorKey: "estimated_contribution_inr",
      header: "Est. Contribution",
      cell: ({ row }) => (
        <span className="font-semibold">{formatInr(row.original.estimated_contribution_inr)}</span>
      ),
    },
    {
      accessorKey: "estimated_margin_pct",
      header: "Est. Margin %",
      cell: ({ row }) => formatPct(row.original.estimated_margin_pct),
    },
    {
      accessorKey: "estimation_status",
      header: "Lineage",
      cell: ({ row }) => (
        <Badge
          variant={
            row.original.estimation_status === "MISSING_LANDED_COST"
              ? "danger"
              : row.original.data_lineage.fees_source === "ACTUAL_SETTLEMENT"
              ? "success"
              : "warning"
          }
        >
          {row.original.estimation_status}
        </Badge>
      ),
    },
  ];

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-lg font-semibold">Profitability Intelligence</h1>
        <p className="text-xs text-muted-foreground">
          {window.start_date} to {window.end_date} · Cost Coverage:{" "}
          {formatPct(summary.cost_coverage_pct)} ({summary.skus_with_landed_cost} mapped /{" "}
          {summary.skus_missing_landed_cost} missing landed cost)
        </p>
      </div>

      {/* Mandatory Estimate Disclaimer */}
      <div className="flex items-start gap-2.5 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
        <div>
          <span className="font-semibold">Estimated Contribution (Not Audited Profit): </span>
          <span className="text-muted-foreground">{summary.disclaimer}</span>
        </div>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          title="Net Revenue (Actual)"
          value={formatInr(summary.net_revenue_inr)}
          badgeText="Actual"
          badgeVariant="success"
          subtitle={`Gross ${formatInr(summary.sales_revenue_inr)} − Refunds ${formatInr(
            summary.refunds_inr
          )}`}
        />
        <KpiCard
          title="Product Cost (Manual COGS)"
          value={formatInr(summary.product_cost_inr)}
          badgeText="Manual Assumption"
          badgeVariant="outline"
          subtitle={`${summary.skus_with_landed_cost} SKUs with landed cost`}
        />
        <KpiCard
          title="Marketplace + Fulfilment Fees"
          value={formatInr(summary.marketplace_fees_inr + summary.fulfilment_charges_inr)}
          subtitle={`Mkt ${formatInr(summary.marketplace_fees_inr)} · FBA ${formatInr(
            summary.fulfilment_charges_inr
          )}`}
        />
        <KpiCard
          title="Est. Contribution Profit"
          value={formatInr(summary.estimated_contribution_inr)}
          badgeText="Estimated"
          badgeVariant="warning"
          subtitle={`Est. Margin ${formatPct(summary.estimated_margin_pct)}`}
        />
      </div>

      <Card>
        <CardHeader>
          <CardTitle>SKU Profitability Breakdown</CardTitle>
        </CardHeader>
        <CardContent>
          <DataTable data={items} columns={columns} searchFilter={globalSearch} />
        </CardContent>
      </Card>
    </div>
  );
}
