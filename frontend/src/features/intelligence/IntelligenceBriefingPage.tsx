import React, { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Bot, Download, FileSpreadsheet, FileText, Info, Send } from "lucide-react";
import { EmptyState, KpiCard, PageSkeleton } from "@/components/ui/KpiCard";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/primitives";
import { useDateFilter } from "@/hooks/useDateFilter";
import { apiClient } from "@/services/apiClient";
import type { AiBiResponse } from "@/types/api";
import { formatInr, formatNumber, formatPct } from "@/utils/format";

const QUICK_QUESTIONS = [
  "Why did sales decline?",
  "Which SKUs generated the highest sales?",
  "Which products have high return rates?",
  "Which SKUs may run out of stock?",
  "Which products have declining performance?",
  "What is estimated profitability?",
  "Which products need management attention?",
  "How is this month performing against last month?",
];

export function IntelligenceBriefingPage() {
  const { filter } = useDateFilter();
  const [question, setQuestion] = useState("");
  const [aiResponse, setAiResponse] = useState<AiBiResponse | null>(null);
  const [aiLoading, setAiLoading] = useState(false);
  const [aiError, setAiError] = useState<string | null>(null);
  const [exportErr, setExportErr] = useState<string | null>(null);

  const briefingQuery = useQuery({
    queryKey: ["daily_briefing"],
    queryFn: () => apiClient.getDailyBriefing(),
  });

  const submitQuestion = async (q: string) => {
    const trimmed = q.trim();
    if (!trimmed) return;
    setQuestion(trimmed);
    setAiLoading(true);
    setAiError(null);
    try {
      const resp = await apiClient.askAiBi(trimmed, filter);
      setAiResponse(resp);
    } catch (err) {
      setAiError(err instanceof Error ? err.message : "Query failed.");
    } finally {
      setAiLoading(false);
    }
  };

  const handleFormSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    void submitQuestion(question);
  };

  const handleExport = async (fmt: "pdf" | "xlsx") => {
    setExportErr(null);
    try {
      await apiClient.downloadBriefingExport(fmt);
    } catch (err) {
      setExportErr(err instanceof Error ? err.message : "Export failed.");
    }
  };

  return (
    <div className="space-y-6">
      {/* Module 9: Read-Only AI Business Intelligence */}
      <Card>
        <CardHeader className="flex flex-row items-center justify-between">
          <div>
            <CardTitle className="flex items-center gap-2 text-base">
              <Bot className="h-4 w-4 text-primary" />
              AI Business Intelligence Assistant (Read-Only)
            </CardTitle>
            <p className="text-xs text-muted-foreground">
              Retrieves verified backend analytics directly; never guesses, executes SQL, or writes
              to Google Sheets.
            </p>
          </div>
          <Badge variant="success">Read-Only Verified</Badge>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex flex-wrap gap-1.5">
            {QUICK_QUESTIONS.map((q) => (
              <Button
                key={q}
                type="button"
                size="sm"
                variant="outline"
                onClick={() => void submitQuestion(q)}
                disabled={aiLoading}
              >
                {q}
              </Button>
            ))}
          </div>

          <form onSubmit={handleFormSubmit} className="flex gap-2">
            <input
              type="text"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="Ask management analytics question..."
              className="h-9 flex-1 rounded-md border border-input bg-background px-3 text-sm focus:outline-none focus:ring-1 focus:ring-ring"
            />
            <Button type="submit" disabled={aiLoading || !question.trim()}>
              <Send className="h-3.5 w-3.5" />
              {aiLoading ? "Analyzing..." : "Ask"}
            </Button>
          </form>

          {aiError && (
            <div className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
              {aiError}
            </div>
          )}

          {aiResponse && (
            <div className="space-y-3 rounded-lg border border-border bg-muted/20 p-4 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <Badge variant="outline">Intent: {aiResponse.intent}</Badge>
                {aiResponse.reporting_period && (
                  <span className="text-muted-foreground">
                    Period: {JSON.stringify(aiResponse.reporting_period)}
                  </span>
                )}
              </div>
              <p className="text-sm font-medium leading-relaxed">{aiResponse.answer}</p>

              {aiResponse.data_limitations.length > 0 && (
                <div className="rounded-md border border-border bg-card p-2.5 text-[11px] text-muted-foreground">
                  <div className="mb-1 flex items-center gap-1 font-semibold text-foreground">
                    <Info className="h-3.5 w-3.5" />
                    Data Freshness & Limitations
                  </div>
                  <ul className="list-disc space-y-0.5 pl-4">
                    {aiResponse.data_limitations.map((lim, idx) => (
                      <li key={idx}>{lim}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Module 10: Daily Management Briefing */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-lg font-semibold">Daily Management Briefing</h2>
          <p className="text-xs text-muted-foreground">
            Automated executive digest with PDF and Excel exports
          </p>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" size="sm" onClick={() => void handleExport("pdf")}>
            <FileText className="h-3.5 w-3.5" />
            Export PDF
          </Button>
          <Button variant="outline" size="sm" onClick={() => void handleExport("xlsx")}>
            <FileSpreadsheet className="h-3.5 w-3.5" />
            Export Excel
          </Button>
        </div>
      </div>

      {exportErr && (
        <div className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          {exportErr}
        </div>
      )}

      {briefingQuery.isLoading ? (
        <PageSkeleton />
      ) : briefingQuery.error || !briefingQuery.data ? (
        <EmptyState
          title="Unable to generate Daily Briefing"
          description={
            briefingQuery.error instanceof Error
              ? briefingQuery.error.message
              : "Backend request failed."
          }
          icon={<Download className="h-5 w-5" />}
        />
      ) : (
        <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <KpiCard
              title={`Yesterday Sales (${briefingQuery.data.yesterday_sales.date_ist})`}
              value={formatInr(briefingQuery.data.yesterday_sales.ordered_sales_inr)}
              growthPct={briefingQuery.data.yesterday_sales.sales_growth_vs_prior_day_pct}
              subtitle={`${formatNumber(briefingQuery.data.yesterday_sales.units_ordered)} units`}
            />
            <KpiCard
              title="MTD Sales"
              value={formatInr(briefingQuery.data.month_to_date_sales.ordered_sales_inr)}
              subtitle={`Prev Month: ${formatInr(
                briefingQuery.data.month_to_date_sales.previous_month_sales_inr
              )}`}
            />
            <KpiCard
              title="Inventory & Return Alerts"
              value={`${briefingQuery.data.inventory_alerts.length} Stock / ${briefingQuery.data.return_alerts.length} Ret`}
              badgeVariant={
                briefingQuery.data.inventory_alerts.length +
                  briefingQuery.data.return_alerts.length >
                0
                  ? "danger"
                  : "success"
              }
            />
            <KpiCard
              title="Settlement Variances"
              value={formatNumber(briefingQuery.data.settlement_issues.length)}
              badgeVariant={
                briefingQuery.data.settlement_issues.length > 0 ? "danger" : "success"
              }
              subtitle={`Yesterday Return Rate ${formatPct(
                briefingQuery.data.yesterday_sales.return_rate_pct
              )}`}
            />
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle>Important Business Changes</CardTitle>
              </CardHeader>
              <CardContent>
                <ul className="list-disc space-y-1.5 pl-4 text-xs text-muted-foreground">
                  {briefingQuery.data.important_business_changes.length === 0 ? (
                    <li>No significant deltas recorded yet.</li>
                  ) : (
                    briefingQuery.data.important_business_changes.map((c, idx) => (
                      <li key={idx}>{c}</li>
                    ))
                  )}
                </ul>
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle>Suggested Management Actions (Advisory)</CardTitle>
              </CardHeader>
              <CardContent>
                <ul className="list-disc space-y-1.5 pl-4 text-xs">
                  {briefingQuery.data.suggested_management_actions.map((a, idx) => (
                    <li key={idx}>{a}</li>
                  ))}
                </ul>
              </CardContent>
            </Card>
          </div>
        </div>
      )}
    </div>
  );
}
