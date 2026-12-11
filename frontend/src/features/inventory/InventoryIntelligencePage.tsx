import type { ColumnDef } from "@tanstack/react-table";
import { AlertCircle, Boxes, PackagePlus, Warehouse } from "lucide-react";
import { DataTable } from "@/components/ui/DataTable";
import { EmptyState, KpiCard, PageSkeleton } from "@/components/ui/KpiCard";
import { Badge, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/primitives";
import { useCachedAnalytics } from "@/hooks/useCachedAnalytics";
import { useDateFilter } from "@/hooks/useDateFilter";
import { apiClient } from "@/services/apiClient";
import type { InventoryItem } from "@/types/api";
import { formatNumber } from "@/utils/format";

export function InventoryIntelligencePage() {
  const { globalSearch } = useDateFilter();
  const { data, isLoading, error } = useCachedAnalytics("inventory:latest", () =>
    apiClient.getInventory()
  );

  if (isLoading) return <PageSkeleton />;
  if (error && !data) {
    return (
      <EmptyState
        title="Unable to load Inventory Intelligence"
        description={error instanceof Error ? error.message : "Backend request failed."}
      />
    );
  }
  if (!data) return null;

  const columns: ColumnDef<InventoryItem, unknown>[] = [
    { accessorKey: "seller_sku", header: "Seller SKU" },
    {
      accessorKey: "internal_hicks_sku",
      header: "HICKS SKU",
      cell: ({ row }) => row.original.internal_hicks_sku ?? "—",
    },
    { accessorKey: "fulfilment_channel", header: "Channel" },
    {
      accessorKey: "available_qty",
      header: "Available",
      cell: ({ row }) => formatNumber(row.original.available_qty),
    },
    {
      accessorKey: "reserved_qty",
      header: "Reserved",
      cell: ({ row }) => formatNumber(row.original.reserved_qty),
    },
    {
      accessorKey: "inbound_qty",
      header: "Inbound",
      cell: ({ row }) => formatNumber(row.original.inbound_qty),
    },
    {
      accessorKey: "avg_daily_sales_30d",
      header: "30d Avg/Day",
      cell: ({ row }) => row.original.avg_daily_sales_30d.toFixed(2),
    },
    {
      accessorKey: "estimated_doi_days",
      header: "Est. DOI (Days)",
      cell: ({ row }) =>
        row.original.estimated_doi_days === null
          ? "No Sales"
          : `${row.original.estimated_doi_days.toFixed(1)}d`,
    },
    {
      accessorKey: "stockout_risk_level",
      header: "Risk Tier",
      cell: ({ row }) => {
        const tier = row.original.stockout_risk_level;
        const variant =
          tier === "CRITICAL" || tier === "HIGH"
            ? "danger"
            : tier === "MODERATE"
            ? "warning"
            : tier === "HEALTHY"
            ? "success"
            : "outline";
        return <Badge variant={variant}>{tier}</Badge>;
      },
    },
    {
      accessorKey: "suggested_replenishment_qty",
      header: `Advisory Reorder (${data.target_cover_days}d cover)`,
      cell: ({ row }) => (
        <span className="font-semibold">
          {formatNumber(row.original.suggested_replenishment_qty)}
        </span>
      ),
    },
  ];

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-lg font-semibold">Inventory Intelligence</h1>
        <p className="text-xs text-muted-foreground">
          Target Cover: {data.target_cover_days} days · Replenishment suggestions are advisory only
          (no automated purchase orders).
        </p>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          title="Available Units"
          value={formatNumber(data.summary.total_available_units)}
          subtitle={`${data.summary.total_skus} SKU channels`}
          icon={<Boxes className="h-4 w-4" />}
        />
        <KpiCard
          title="Reserved Units"
          value={formatNumber(data.summary.total_reserved_units)}
          icon={<Warehouse className="h-4 w-4" />}
        />
        <KpiCard
          title="Inbound Units"
          value={formatNumber(data.summary.total_inbound_units)}
          icon={<PackagePlus className="h-4 w-4" />}
        />
        <KpiCard
          title="Stockout Alerts (Critical/High)"
          value={formatNumber(data.summary.stockout_risk_count)}
          badgeVariant={data.summary.stockout_risk_count > 0 ? "danger" : "success"}
          subtitle={`${data.summary.slow_moving_count} slow-moving SKUs`}
          icon={<AlertCircle className="h-4 w-4" />}
        />
      </div>

      <Card>
        <CardHeader>
          <CardTitle>FBA & MFN Stock Health & Replenishment Recommendations</CardTitle>
        </CardHeader>
        <CardContent>
          <DataTable data={data.items} columns={columns} searchFilter={globalSearch} />
        </CardContent>
      </Card>
    </div>
  );
}
