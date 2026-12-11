import React from "react";
import { Info, TrendingDown, TrendingUp } from "lucide-react";
import { Badge, Card, CardContent } from "@/components/ui/primitives";
import { cn } from "@/utils/format";

export function KpiCard({
  title,
  value,
  subtitle,
  growthPct,
  badgeText,
  badgeVariant = "outline",
  tooltip,
  icon,
}: {
  title: string;
  value: string;
  subtitle?: string;
  growthPct?: number | null;
  badgeText?: string;
  badgeVariant?: "default" | "success" | "warning" | "danger" | "outline";
  tooltip?: string;
  icon?: React.ReactNode;
}) {
  return (
    <Card className="transition-shadow hover:shadow-md">
      <CardContent className="p-5">
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
            <span>{title}</span>
            {tooltip && (
              <span title={tooltip} className="cursor-help text-muted-foreground/70">
                <Info className="h-3.5 w-3.5" />
              </span>
            )}
          </div>
          {icon && <div className="text-muted-foreground">{icon}</div>}
        </div>
        <div className="mt-2 flex items-baseline justify-between gap-2">
          <div className="text-2xl font-semibold tracking-tight">{value}</div>
          {badgeText && <Badge variant={badgeVariant}>{badgeText}</Badge>}
        </div>
        <div className="mt-2 flex items-center justify-between text-xs text-muted-foreground">
          <span>{subtitle ?? ""}</span>
          {growthPct !== undefined && growthPct !== null && (
            <span
              className={cn(
                "inline-flex items-center gap-0.5 font-medium",
                growthPct >= 0
                  ? "text-emerald-600 dark:text-emerald-400"
                  : "text-rose-600 dark:text-rose-400"
              )}
            >
              {growthPct >= 0 ? (
                <TrendingUp className="h-3.5 w-3.5" />
              ) : (
                <TrendingDown className="h-3.5 w-3.5" />
              )}
              {growthPct > 0 ? "+" : ""}
              {growthPct.toFixed(1)}%
            </span>
          )}
        </div>
      </CardContent>
    </Card>
  );
}

export function PageSkeleton() {
  return (
    <div className="space-y-4">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {Array.from({ length: 4 }).map((_, i) => (
          <div key={i} className="h-28 animate-pulse rounded-lg border border-border bg-muted/50" />
        ))}
      </div>
      <div className="h-72 animate-pulse rounded-lg border border-border bg-muted/40" />
    </div>
  );
}

export function EmptyState({
  title,
  description,
  icon,
}: {
  title: string;
  description: string;
  icon?: React.ReactNode;
}) {
  return (
    <Card>
      <CardContent className="flex flex-col items-center justify-center py-12 text-center">
        {icon && <div className="mb-3 rounded-full bg-muted p-3 text-muted-foreground">{icon}</div>}
        <h4 className="text-sm font-semibold">{title}</h4>
        <p className="mt-1 max-w-md text-xs text-muted-foreground">{description}</p>
      </CardContent>
    </Card>
  );
}
