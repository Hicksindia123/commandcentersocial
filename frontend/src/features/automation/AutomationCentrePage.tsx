import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, AlertTriangle, Play, RefreshCw, RotateCcw } from "lucide-react";
import { EmptyState, KpiCard, PageSkeleton } from "@/components/ui/KpiCard";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/primitives";
import { useAuth } from "@/hooks/useAuth";
import { apiClient } from "@/services/apiClient";
import { invalidateCachePrefix } from "@/services/indexedDbCache";
import { formatNumber } from "@/utils/format";

export function AutomationCentrePage() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const [runningJob, setRunningJob] = useState<string | null>(null);
  const [actionMsg, setActionMsg] = useState<string | null>(null);
  const [actionErr, setActionErr] = useState<string | null>(null);

  const isAdmin = user?.role === "admin";

  const statusQuery = useQuery({
    queryKey: ["automation_status"],
    queryFn: () => apiClient.getAutomationStatus(),
    refetchInterval: 30_000,
  });

  const handleRunJob = async (jobName: string) => {
    setActionMsg(null);
    setActionErr(null);
    setRunningJob(jobName);
    try {
      await apiClient.runAutomationJob(jobName);
      await invalidateCachePrefix("");
      await queryClient.invalidateQueries();
      setActionMsg(`Job '${jobName}' executed successfully.`);
    } catch (err) {
      setActionErr(err instanceof Error ? err.message : "Job execution failed.");
    } finally {
      setRunningJob(null);
    }
  };

  const handleRetryReport = async (reportJobUid: string) => {
    setActionMsg(null);
    setActionErr(null);
    setRunningJob(reportJobUid);
    try {
      const res = await apiClient.retryReportJob(reportJobUid);
      await queryClient.invalidateQueries({ queryKey: ["automation_status"] });
      setActionMsg(`Report '${res.report_job_uid}' recovered (${res.rows_parsed} rows).`);
    } catch (err) {
      setActionErr(err instanceof Error ? err.message : "Report retry failed.");
    } finally {
      setRunningJob(null);
    }
  };

  if (statusQuery.isLoading) return <PageSkeleton />;
  if (statusQuery.error || !statusQuery.data) {
    return (
      <EmptyState
        title="Unable to load Automation Centre"
        description={
          statusQuery.error instanceof Error
            ? statusQuery.error.message
            : "Backend request failed."
        }
      />
    );
  }

  const { summary, jobs, failed_jobs, report_jobs } = statusQuery.data;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-lg font-semibold">Automation Centre</h1>
          <p className="text-xs text-muted-foreground">
            Backend scheduled synchronization & Render Cron status (independent of browser sessions)
          </p>
        </div>
        <Button
          variant="outline"
          size="sm"
          onClick={() => void queryClient.invalidateQueries({ queryKey: ["automation_status"] })}
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Refresh Status
        </Button>
      </div>

      {actionMsg && (
        <div className="rounded-md border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-700 dark:text-emerald-300">
          {actionMsg}
        </div>
      )}
      {actionErr && (
        <div className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          {actionErr}
        </div>
      )}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          title="Fresh Sync Streams"
          value={`${summary.fresh_jobs} / ${summary.total_jobs}`}
          badgeVariant={summary.stale_or_unrun_jobs === 0 ? "success" : "warning"}
          icon={<Activity className="h-4 w-4" />}
        />
        <KpiCard
          title="Stale or Never Run"
          value={formatNumber(summary.stale_or_unrun_jobs)}
          badgeVariant={summary.stale_or_unrun_jobs > 0 ? "warning" : "success"}
        />
        <KpiCard
          title="Failed Job Runs"
          value={formatNumber(summary.failed_runs_count)}
          badgeVariant={summary.failed_runs_count > 0 ? "danger" : "success"}
          icon={<AlertTriangle className="h-4 w-4" />}
        />
        <KpiCard
          title="Pending / Failed Reports"
          value={formatNumber(summary.pending_or_failed_reports)}
          badgeVariant={summary.pending_or_failed_reports > 0 ? "warning" : "outline"}
        />
      </div>

      {/* Scheduled Jobs Table */}
      <Card>
        <CardHeader>
          <CardTitle>Scheduled Sync Jobs & Data Freshness</CardTitle>
        </CardHeader>
        <CardContent className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead className="border-b border-border bg-muted/50 text-muted-foreground">
              <tr>
                <th className="px-3 py-2">Job</th>
                <th className="px-3 py-2">Cron</th>
                <th className="px-3 py-2">Freshness</th>
                <th className="px-3 py-2">Last Success (UTC)</th>
                <th className="px-3 py-2">Next Run (UTC)</th>
                <th className="px-3 py-2">Imported</th>
                <th className="px-3 py-2">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {jobs.map((job) => (
                <tr key={job.job_name} className="hover:bg-muted/20">
                  <td className="px-3 py-2.5">
                    <div className="font-medium">{job.display_name}</div>
                    <div className="text-[11px] text-muted-foreground">{job.description}</div>
                  </td>
                  <td className="px-3 py-2.5 font-mono text-[11px]">{job.cron_expression}</td>
                  <td className="px-3 py-2.5">
                    <Badge
                      variant={
                        job.freshness_status === "FRESH"
                          ? "success"
                          : job.freshness_status === "STALE"
                          ? "danger"
                          : "outline"
                      }
                    >
                      {job.freshness_status}
                    </Badge>
                  </td>
                  <td className="px-3 py-2.5 text-muted-foreground">
                    {job.last_successful_sync_utc ?? "Never"}
                  </td>
                  <td className="px-3 py-2.5 text-muted-foreground">
                    {job.next_scheduled_sync_utc}
                  </td>
                  <td className="px-3 py-2.5 font-medium">
                    {formatNumber(job.last_imported_count)}
                  </td>
                  <td className="px-3 py-2.5">
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={!isAdmin || runningJob !== null}
                      onClick={() => void handleRunJob(job.job_name)}
                      title={isAdmin ? "Trigger sync now" : "Admin role required"}
                    >
                      <Play className="h-3 w-3" />
                      {runningJob === job.job_name ? "Running..." : "Run Now"}
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </CardContent>
      </Card>

      {/* Failed Jobs & Error Logs */}
      <Card>
        <CardHeader>
          <CardTitle>Failed Jobs & API Error Details ({failed_jobs.length})</CardTitle>
        </CardHeader>
        <CardContent>
          {failed_jobs.length === 0 ? (
            <p className="text-xs text-muted-foreground">No failed sync runs recorded.</p>
          ) : (
            <div className="space-y-2 text-xs">
              {failed_jobs.map((fj) => (
                <div
                  key={String(fj.sync_log_id)}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-destructive/30 bg-destructive/5 p-2.5"
                >
                  <div>
                    <div className="font-semibold">
                      {String(fj.job_name)} · {String(fj.started_at_utc)}
                    </div>
                    <div className="text-[11px] text-destructive">
                      {String(fj.error_message ?? "Unknown error")}
                    </div>
                  </div>
                  {isAdmin && (
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={runningJob !== null}
                      onClick={() => void handleRunJob(String(fj.job_name))}
                    >
                      <RotateCcw className="h-3 w-3" />
                      Retry Job
                    </Button>
                  )}
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Report Jobs Pipeline */}
      <Card>
        <CardHeader>
          <CardTitle>SP-API Report Jobs Pipeline ({report_jobs.length})</CardTitle>
        </CardHeader>
        <CardContent className="overflow-x-auto">
          {report_jobs.length === 0 ? (
            <p className="text-xs text-muted-foreground">No SP-API reports requested yet.</p>
          ) : (
            <table className="w-full border-collapse text-left text-xs">
              <thead className="border-b border-border bg-muted/50 text-muted-foreground">
                <tr>
                  <th className="px-3 py-2">Report Type</th>
                  <th className="px-3 py-2">Amazon Status</th>
                  <th className="px-3 py-2">Pipeline</th>
                  <th className="px-3 py-2">Parsed / Written</th>
                  <th className="px-3 py-2">Error</th>
                  <th className="px-3 py-2">Recover</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {report_jobs.map((rj) => {
                  const uid = String(rj.report_job_uid);
                  const localStatus = String(rj.local_pipeline_status ?? "");
                  return (
                    <tr key={uid}>
                      <td className="px-3 py-2 font-medium">{String(rj.report_type)}</td>
                      <td className="px-3 py-2">{String(rj.amazon_processing_status)}</td>
                      <td className="px-3 py-2">
                        <Badge
                          variant={
                            localStatus === "WRITTEN"
                              ? "success"
                              : localStatus === "FAILED"
                              ? "danger"
                              : "warning"
                          }
                        >
                          {localStatus}
                        </Badge>
                      </td>
                      <td className="px-3 py-2">
                        {String(rj.rows_parsed ?? 0)} / {String(rj.rows_written ?? 0)}
                      </td>
                      <td className="px-3 py-2 text-destructive">
                        {rj.error_message ? String(rj.error_message) : "—"}
                      </td>
                      <td className="px-3 py-2">
                        {localStatus !== "WRITTEN" && isAdmin && (
                          <Button
                            size="sm"
                            variant="outline"
                            disabled={runningJob !== null}
                            onClick={() => void handleRetryReport(uid)}
                          >
                            Retry
                          </Button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
