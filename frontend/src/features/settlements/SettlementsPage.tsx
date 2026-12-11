import { useState } from "react";
import type { ColumnDef } from "@tanstack/react-table";
import { DataTable } from "@/components/ui/DataTable";
import { EmptyState, KpiCard, PageSkeleton } from "@/components/ui/KpiCard";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/primitives";
import { useCachedAnalytics } from "@/hooks/useCachedAnalytics";
import { useDateFilter } from "@/hooks/useDateFilter";
import { apiClient } from "@/services/apiClient";
import { formatInr } from "@/utils/format";

export function SettlementsPage() {
  const { filter, globalSearch } = useDateFilter();
  const [selectedSettlement, setSelectedSettlement] = useState<string>("");
  const cacheKey = `settlements:${filter.preset}:${filter.startDate ?? ""}:${
    filter.endDate ?? ""
  }:${selectedSettlement}`;

  const { data, isLoading, error } = useCachedAnalytics(cacheKey, () =>
    apiClient.getSettlements(filter, selectedSettlement || undefined)
  );

  if (isLoading) return <PageSkeleton />;
  if (error && !data) {
    return (
      <EmptyState
        title="Unable to load Settlement Reconciliation"
        description={error instanceof Error ? error.message : "Backend request failed."}
      />
    );
  }
  if (!data) return null;

  const { comparison, settlements, transactions } = data;

  const settlementCols: ColumnDef<Record<string, unknown>, unknown>[] = [
    {
      accessorKey: "settlement_id",
      header: "Settlement ID",
      cell: ({ row }) => (
        <button
          type="button"
          onClick={() => setSelectedSettlement(String(row.original.settlement_id ?? ""))}
          className="font-semibold text-primary hover:underline"
        >
          {String(row.original.settlement_id ?? "")}
        </button>
      ),
    },
    { accessorKey: "settlement_start_date_utc", header: "Start (UTC)" },
    { accessorKey: "settlement_end_date_utc", header: "End (UTC)" },
    {
      accessorKey: "gross_sales_amount_inr",
      header: "Gross Sales",
      cell: ({ row }) => formatInr(Number(row.original.gross_sales_amount_inr ?? 0)),
    },
    {
      accessorKey: "total_refunds_inr",
      header: "Refunds",
      cell: ({ row }) => formatInr(Number(row.original.total_refunds_inr ?? 0)),
    },
    {
      accessorKey: "net_settlement_amount_inr",
      header: "Net Payout",
      cell: ({ row }) => (
        <span className="font-semibold">
          {formatInr(Number(row.original.net_settlement_amount_inr ?? 0))}
        </span>
      ),
    },
    {
      accessorKey: "reconciliation_status",
      header: "Status",
      cell: ({ row }) => {
        const st = String(row.original.reconciliation_status ?? "PENDING");
        return (
          <Badge variant={st === "MATCHED" ? "success" : st === "VARIANCE_FOUND" ? "danger" : "outline"}>
            {st}
          </Badge>
        );
      },
    },
  ];

  const txCols: ColumnDef<Record<string, unknown>, unknown>[] = [
    { accessorKey: "settlement_id", header: "Settlement ID" },
    { accessorKey: "transaction_type", header: "Type" },
    { accessorKey: "amazon_order_id", header: "Order ID" },
    { accessorKey: "seller_sku", header: "SKU" },
    { accessorKey: "posted_date_ist", header: "Posted (IST)" },
    { accessorKey: "amount_type", header: "Category" },
    { accessorKey: "amount_description", header: "Description" },
    {
      accessorKey: "amount_inr",
      header: "Amount (INR)",
      cell: ({ row }) => formatInr(Number(row.original.amount_inr ?? 0)),
    },
  ];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-lg font-semibold">Settlement Reconciliation</h1>
          <p className="text-xs text-muted-foreground">
            Orders window: {data.window.start_date} to {data.window.end_date}
          </p>
        </div>
        {selectedSettlement && (
          <Button variant="outline" size="sm" onClick={() => setSelectedSettlement("")}>
            Clear Drill-down ({selectedSettlement})
          </Button>
        )}
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard title="Window Order Sales" value={formatInr(comparison.window_order_sales_inr)} />
        <KpiCard title="Settled Gross Sales" value={formatInr(comparison.settled_gross_sales_inr)} />
        <KpiCard title="Settled Fees" value={formatInr(comparison.settled_fees_inr)} />
        <KpiCard
          title="Actual Net Settlement"
          value={formatInr(comparison.actual_net_settlement_inr)}
          badgeText={
            comparison.variance_settlements_count > 0
              ? `${comparison.variance_settlements_count} Variances`
              : "Reconciled"
          }
          badgeVariant={comparison.variance_settlements_count > 0 ? "danger" : "success"}
          subtitle={`Unmatched sales diff: ${formatInr(comparison.unmatched_sales_difference_inr)}`}
        />
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Settlement Statements (Click Settlement ID to Drill Down)</CardTitle>
        </CardHeader>
        <CardContent>
          <DataTable data={settlements} columns={settlementCols} searchFilter={globalSearch} />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>
            Transaction-Level Drill-Down{" "}
            {selectedSettlement ? `(${selectedSettlement})` : "(All Recent Lines)"}
          </CardTitle>
        </CardHeader>
        <CardContent>
          <DataTable data={transactions} columns={txCols} searchFilter={globalSearch} />
        </CardContent>
      </Card>
    </div>
  );
}
