import { useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import type { ColumnDef } from "@tanstack/react-table";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { DataTable } from "@/components/ui/DataTable";
import { EmptyState, PageSkeleton } from "@/components/ui/KpiCard";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/primitives";
import { useDateFilter } from "@/hooks/useDateFilter";
import { apiClient } from "@/services/apiClient";
import { invalidateCachePrefix } from "@/services/indexedDbCache";
import type { SkuMasterItem } from "@/types/api";
import { formatInr } from "@/utils/format";

const skuEditSchema = z.object({
  internal_hicks_sku: z.string().min(1, "Internal HICKS SKU is required"),
  landed_cost_inr: z.coerce.number().min(0, "Must be >= 0"),
  packaging_cost_inr: z.coerce.number().min(0).optional(),
  other_unit_cost_inr: z.coerce.number().min(0).optional(),
  category: z.string().optional(),
  flipkart_fsn: z.string().optional(),
  zepto_sku: z.string().optional(),
});

type SkuEditFormValues = z.infer<typeof skuEditSchema>;

export function SkuMasterPage() {
  const { globalSearch } = useDateFilter();
  const queryClient = useQueryClient();
  const [filterMode, setFilterMode] = useState<"ALL" | "UNMAPPED">("ALL");
  const [editing, setEditing] = useState<SkuMasterItem | null>(null);
  const [saveMsg, setSaveMsg] = useState<string | null>(null);

  const skuQuery = useQuery({
    queryKey: ["admin_sku_master", filterMode],
    queryFn: () => apiClient.getSkuMaster(filterMode === "UNMAPPED" ? "UNMAPPED" : undefined),
  });

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<SkuEditFormValues>({
    resolver: zodResolver(skuEditSchema),
  });

  const startEdit = (item: SkuMasterItem) => {
    setSaveMsg(null);
    setEditing(item);
    let parsedMap: Record<string, string> = {};
    try {
      parsedMap = JSON.parse(item.channel_mappings_json || "{}");
    } catch {
      parsedMap = {};
    }
    reset({
      internal_hicks_sku: item.internal_hicks_sku ?? "",
      landed_cost_inr: item.landed_cost_inr ?? 0,
      packaging_cost_inr: item.packaging_cost_inr ?? 0,
      other_unit_cost_inr: item.other_unit_cost_inr ?? 0,
      category: item.category ?? "",
      flipkart_fsn: parsedMap.flipkart_fsn ?? "",
      zepto_sku: parsedMap.zepto_sku ?? "",
    });
  };

  const onSubmit = async (values: SkuEditFormValues) => {
    if (!editing) return;
    await apiClient.updateSkuMaster(editing.master_record_id, {
      internal_hicks_sku: values.internal_hicks_sku,
      landed_cost_inr: values.landed_cost_inr,
      packaging_cost_inr: values.packaging_cost_inr,
      other_unit_cost_inr: values.other_unit_cost_inr,
      category: values.category,
      channel_mappings: {
        flipkart_fsn: values.flipkart_fsn || undefined,
        zepto_sku: values.zepto_sku || undefined,
      },
    });
    await invalidateCachePrefix("");
    await queryClient.invalidateQueries();
    setSaveMsg(`Saved ${editing.channel_sku} -> ${values.internal_hicks_sku}`);
    setEditing(null);
  };

  if (skuQuery.isLoading) return <PageSkeleton />;
  if (skuQuery.error) {
    return (
      <EmptyState
        title="SKU Master Access Restricted or Failed"
        description={
          skuQuery.error instanceof Error ? skuQuery.error.message : "Failed loading SKU Master."
        }
      />
    );
  }

  const columns: ColumnDef<SkuMasterItem, unknown>[] = [
    { accessorKey: "channel_sku", header: "Amazon Seller SKU" },
    {
      accessorKey: "internal_hicks_sku",
      header: "Internal HICKS SKU",
      cell: ({ row }) => row.original.internal_hicks_sku ?? <Badge variant="danger">UNMAPPED</Badge>,
    },
    { accessorKey: "asin", header: "ASIN", cell: ({ row }) => row.original.asin ?? "—" },
    {
      accessorKey: "product_name",
      header: "Product Name",
      cell: ({ row }) => <div className="max-w-xs truncate">{row.original.product_name}</div>,
    },
    {
      accessorKey: "landed_cost_inr",
      header: "Landed Cost",
      cell: ({ row }) => formatInr(row.original.landed_cost_inr),
    },
    {
      accessorKey: "mapping_status",
      header: "Mapping",
      cell: ({ row }) => (
        <Badge variant={row.original.mapping_status === "MAPPED" ? "success" : "warning"}>
          {row.original.mapping_status}
        </Badge>
      ),
    },
    {
      id: "actions",
      header: "Admin Edit",
      cell: ({ row }) => (
        <Button size="sm" variant="outline" onClick={() => startEdit(row.original)}>
          Map / Set Cost
        </Button>
      ),
    },
  ];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-lg font-semibold">HICKS SKU Master & Exception Queue</h1>
          <p className="text-xs text-muted-foreground">
            Admin-only mapping & landed cost entry · Supports future Flipkart & Zepto identifiers ·{" "}
            {skuQuery.data?.unmapped_count ?? 0} unmapped SKUs in Exception Queue
          </p>
        </div>
        <div className="flex gap-1">
          <Button
            size="sm"
            variant={filterMode === "ALL" ? "primary" : "outline"}
            onClick={() => setFilterMode("ALL")}
          >
            All SKUs ({skuQuery.data?.count ?? 0})
          </Button>
          <Button
            size="sm"
            variant={filterMode === "UNMAPPED" ? "primary" : "outline"}
            onClick={() => setFilterMode("UNMAPPED")}
          >
            Exception Queue ({skuQuery.data?.unmapped_count ?? 0})
          </Button>
        </div>
      </div>

      {saveMsg && (
        <div className="rounded-md border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-700 dark:text-emerald-300">
          {saveMsg}
        </div>
      )}

      {editing && (
        <Card>
          <CardHeader>
            <CardTitle>
              Edit Mapping & Costs: {editing.channel_sku} ({editing.asin ?? "No ASIN"})
            </CardTitle>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleSubmit(onSubmit)} className="grid gap-3 sm:grid-cols-3">
              <div>
                <label className="mb-1 block text-xs font-medium">Internal HICKS SKU *</label>
                <input
                  {...register("internal_hicks_sku")}
                  className="h-8 w-full rounded-md border border-input bg-background px-2 text-xs"
                />
                {errors.internal_hicks_sku && (
                  <p className="mt-1 text-[11px] text-destructive">
                    {errors.internal_hicks_sku.message}
                  </p>
                )}
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium">Landed Cost (INR) *</label>
                <input
                  type="number"
                  step="0.01"
                  {...register("landed_cost_inr")}
                  className="h-8 w-full rounded-md border border-input bg-background px-2 text-xs"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium">Packaging Cost (INR)</label>
                <input
                  type="number"
                  step="0.01"
                  {...register("packaging_cost_inr")}
                  className="h-8 w-full rounded-md border border-input bg-background px-2 text-xs"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium">Other Unit Cost (INR)</label>
                <input
                  type="number"
                  step="0.01"
                  {...register("other_unit_cost_inr")}
                  className="h-8 w-full rounded-md border border-input bg-background px-2 text-xs"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium">Category</label>
                <input
                  {...register("category")}
                  className="h-8 w-full rounded-md border border-input bg-background px-2 text-xs"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium">Flipkart FSN (Future)</label>
                <input
                  {...register("flipkart_fsn")}
                  className="h-8 w-full rounded-md border border-input bg-background px-2 text-xs"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium">Zepto SKU (Future)</label>
                <input
                  {...register("zepto_sku")}
                  className="h-8 w-full rounded-md border border-input bg-background px-2 text-xs"
                />
              </div>
              <div className="flex items-end gap-2 sm:col-span-2">
                <Button type="submit" size="sm" disabled={isSubmitting}>
                  {isSubmitting ? "Saving..." : "Save to Google Sheets"}
                </Button>
                <Button type="button" size="sm" variant="outline" onClick={() => setEditing(null)}>
                  Cancel
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardContent className="pt-5">
          <DataTable
            data={skuQuery.data?.items ?? []}
            columns={columns}
            searchFilter={globalSearch}
          />
        </CardContent>
      </Card>
    </div>
  );
}
