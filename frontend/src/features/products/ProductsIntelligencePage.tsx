import type { ColumnDef } from "@tanstack/react-table";
import { DataTable } from "@/components/ui/DataTable";
import { EmptyState, PageSkeleton } from "@/components/ui/KpiCard";
import { Badge, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/primitives";
import { useCachedAnalytics } from "@/hooks/useCachedAnalytics";
import { useDateFilter } from "@/hooks/useDateFilter";
import { apiClient } from "@/services/apiClient";
import type { ProductScoreItem } from "@/types/api";
import { formatInr, formatNumber, formatPct } from "@/utils/format";

export function ProductsIntelligencePage() {
  const { filter, globalSearch } = useDateFilter();
  const cacheKey = `products:${filter.preset}:${filter.startDate ?? ""}:${filter.endDate ?? ""}`;
  const { data, isLoading, error } = useCachedAnalytics(cacheKey, () =>
    apiClient.getProducts(filter)
  );

  if (isLoading) return <PageSkeleton />;
  if (error && !data) {
    return (
      <EmptyState
        title="Unable to load Product Intelligence"
        description={error instanceof Error ? error.message : "Backend request failed."}
      />
    );
  }
  if (!data) return null;

  const columns: ColumnDef<ProductScoreItem, unknown>[] = [
    { accessorKey: "seller_sku", header: "Seller SKU" },
    {
      accessorKey: "product_name",
      header: "Product Name",
      cell: ({ row }) => (
        <div className="max-w-xs truncate font-medium" title={row.original.product_name}>
          {row.original.product_name}
        </div>
      ),
    },
    { accessorKey: "asin", header: "ASIN", cell: ({ row }) => row.original.asin ?? "—" },
    {
      accessorKey: "units_sold",
      header: "Units",
      cell: ({ row }) => formatNumber(row.original.units_sold),
    },
    {
      accessorKey: "ordered_sales_inr",
      header: "Sales (INR)",
      cell: ({ row }) => formatInr(row.original.ordered_sales_inr),
    },
    {
      accessorKey: "asp_inr",
      header: "ASP",
      cell: ({ row }) => formatInr(row.original.asp_inr),
    },
    {
      accessorKey: "return_rate_pct",
      header: "Return Rate",
      cell: ({ row }) => formatPct(row.original.return_rate_pct),
    },
    {
      accessorKey: "available_inventory",
      header: "Stock",
      cell: ({ row }) => formatNumber(row.original.available_inventory),
    },
    {
      accessorKey: "estimated_contribution_inr",
      header: "Est. Profit",
      cell: ({ row }) => formatInr(row.original.estimated_contribution_inr),
    },
    {
      accessorKey: "performance_score",
      header: "Score",
      cell: ({ row }) => (
        <Badge
          variant={
            row.original.performance_score >= 70
              ? "success"
              : row.original.performance_score >= 40
              ? "warning"
              : "danger"
          }
        >
          {row.original.performance_score}
        </Badge>
      ),
    },
    {
      id: "classifications",
      header: "Segments",
      cell: ({ row }) => (
        <div className="flex flex-wrap gap-1">
          {row.original.classifications.map((tag) => (
            <Badge
              key={tag}
              variant={
                tag === "BEST_SELLER" || tag === "HIGH_REVENUE"
                  ? "success"
                  : tag === "HIGH_RETURN" || tag === "DECLINING" || tag === "NEEDS_ATTENTION"
                  ? "danger"
                  : "outline"
              }
            >
              {tag}
            </Badge>
          ))}
        </div>
      ),
    },
  ];

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-lg font-semibold">Product / SKU Intelligence</h1>
        <p className="text-xs text-muted-foreground">
          {data.window.start_date} to {data.window.end_date} · {data.items.length} SKUs tracked
        </p>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>SKU Scorecard & Segment Classification</CardTitle>
        </CardHeader>
        <CardContent>
          <DataTable data={data.items} columns={columns} searchFilter={globalSearch} />
        </CardContent>
      </Card>
    </div>
  );
}
