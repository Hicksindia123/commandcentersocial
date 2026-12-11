import { Megaphone } from "lucide-react";
import { EmptyState, KpiCard, PageSkeleton } from "@/components/ui/KpiCard";
import { Badge, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/primitives";
import { useCachedAnalytics } from "@/hooks/useCachedAnalytics";
import { useDateFilter } from "@/hooks/useDateFilter";
import { apiClient } from "@/services/apiClient";
import { formatInr, formatNumber, formatPct } from "@/utils/format";

export function AdvertisingPage() {
  const { filter } = useDateFilter();
  const cacheKey = `advertising:${filter.preset}:${filter.startDate ?? ""}:${filter.endDate ?? ""}`;
  const { data, isLoading, error } = useCachedAnalytics(cacheKey, () =>
    apiClient.getAdvertising(filter)
  );

  if (isLoading) return <PageSkeleton />;
  if (error && !data) {
    return (
      <EmptyState
        title="Unable to load Advertising Intelligence"
        description={error instanceof Error ? error.message : "Backend request failed."}
      />
    );
  }
  if (!data) return null;

  if (!data.connected || !data.summary) {
    return (
      <div className="space-y-4">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-lg font-semibold">Advertising Intelligence</h1>
            <p className="text-xs text-muted-foreground">
              Independent Amazon Advertising API Connector (Prepared Schema Ready)
            </p>
          </div>
          <Badge variant="outline">Ads API Not Connected</Badge>
        </div>

        <EmptyState
          title="Amazon Advertising API Not Connected"
          description={
            data.status?.reason ??
            "SP-API does not expose Sponsored Products/Brands/Display campaign telemetry. Connect Amazon Ads API credentials separately to populate Impressions, Clicks, Spend, ACOS, and ROAS."
          }
          icon={<Megaphone className="h-6 w-6" />}
        />
      </div>
    );
  }

  const s = data.summary;
  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <h1 className="text-lg font-semibold">Advertising Intelligence</h1>
        <Badge variant="success">Connected</Badge>
      </div>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard title="Ad Spend" value={formatInr(s.spend_inr)} />
        <KpiCard title="Attributed Sales (14d)" value={formatInr(s.attributed_sales_14d_inr)} />
        <KpiCard title="ACOS" value={formatPct(s.acos_pct)} />
        <KpiCard
          title="ROAS"
          value={s.roas !== null ? `${s.roas.toFixed(2)}x` : "—"}
          subtitle={`${formatNumber(s.clicks)} clicks · CTR ${formatPct(s.ctr_pct)}`}
        />
      </div>
      <Card>
        <CardHeader>
          <CardTitle>Campaigns ({data.campaigns.length})</CardTitle>
        </CardHeader>
        <CardContent className="text-xs text-muted-foreground">
          {data.campaigns.length} campaign rows synced in ADVERTISING tab.
        </CardContent>
      </Card>
    </div>
  );
}
