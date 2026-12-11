"""Automation Centre job registry, execution runner, and status aggregator."""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Dict, List, Optional

from app.analytics.date_ranges import resolve_date_window
from app.analytics.kpi_engine import AnalyticsEngine
from app.integrations.amazon.client import AmazonSPAPIClient
from app.integrations.amazon.reports import AmazonReportsEngine
from app.services.inventory_sync import InventorySyncService
from app.services.listings_sync import ListingsSyncService
from app.services.orders_sync import OrdersSyncService
from app.services.returns_sync import ReturnsSyncService
from app.services.sales_aggregator import DailySalesAggregator
from app.services.settlements_sync import SettlementsSyncService
from app.services.sync_helpers import safe_int, write_sync_log
from app.services.time_utils import IST_TZ, parse_iso_utc, to_utc_iso, utc_now, utc_now_iso
from app.storage.interface import StorageAdapter

logger = logging.getLogger("hicks_command_centre.jobs")


@dataclass(frozen=True)
class JobSpec:
    """Declarative schedule and metadata for a backend synchronization job."""

    job_name: str
    display_name: str
    cron_expression: str
    interval_minutes: int
    description: str


JOB_REGISTRY: Dict[str, JobSpec] = {
    "orders_sync_api": JobSpec(
        job_name="orders_sync_api",
        display_name="Orders & Order Items Sync",
        cron_expression="*/15 * * * *",
        interval_minutes=15,
        description="Incremental SP-API Orders & OrderItems sync every 15 minutes.",
    ),
    "order_status_sync": JobSpec(
        job_name="order_status_sync",
        display_name="Order Status Refresh",
        cron_expression="*/30 * * * *",
        interval_minutes=30,
        description="Lightweight order status & shipping update refresh every 30 minutes.",
    ),
    "inventory_sync": JobSpec(
        job_name="inventory_sync",
        display_name="Inventory & Stockout Risk Sync",
        cron_expression="0 * * * *",
        interval_minutes=60,
        description="FBA Inventory Summaries, MFN fallback, DOI & stockout alerts hourly.",
    ),
    "returns_sync": JobSpec(
        job_name="returns_sync",
        display_name="Returns & Refunds Sync",
        cron_expression="0 */4 * * *",
        interval_minutes=240,
        description="Customer returns report & Finances RefundEventList every 4 hours.",
    ),
    "sales_reports_sync": JobSpec(
        job_name="sales_reports_sync",
        display_name="Daily Sales Aggregation",
        cron_expression="0 */6 * * *",
        interval_minutes=360,
        description="Rebuilds DAILY_SALES SKU-by-date metrics from orders & refunds.",
    ),
    "settlements_sync": JobSpec(
        job_name="settlements_sync",
        display_name="Settlements & Reconciliation Sync",
        cron_expression="0 */12 * * *",
        interval_minutes=720,
        description="Discovers & reconciles V2 Settlement Reports every 12 hours.",
    ),
    "listings_sync": JobSpec(
        job_name="listings_sync",
        display_name="Listings & SKU Master Queue Sync",
        cron_expression="0 2 * * *",
        interval_minutes=1440,
        description="Daily merchant catalog sync and unmapped SKU exception queueing.",
    ),
    "daily_snapshot": JobSpec(
        job_name="daily_snapshot",
        display_name="Daily Analytics Snapshot",
        cron_expression="30 2 * * *",
        interval_minutes=1440,
        description="Persists once-daily executive snapshot into DAILY_SNAPSHOT.",
    ),
}


class AutomationJobRunner:
    """Executes backend sync jobs independently of any active browser session."""

    def __init__(
        self,
        storage: StorageAdapter,
        sp_client: Optional[AmazonSPAPIClient] = None,
        reports_engine: Optional[AmazonReportsEngine] = None,
    ) -> None:
        self.storage = storage
        self.sp_client = sp_client
        self.reports_engine = (
            reports_engine
            if reports_engine is not None
            else (AmazonReportsEngine(sp_client, storage) if sp_client is not None else None)
        )

    def _require_sp_client(self) -> AmazonSPAPIClient:
        if self.sp_client is None:
            raise RuntimeError("AmazonSPAPIClient is required for SP-API sync jobs.")
        return self.sp_client

    def run_job(
        self,
        job_name: str,
        trigger_source: str = "MANUAL_API",
        triggered_by: str = "system",
    ) -> Dict[str, Any]:
        """Execute a registered job by name and return structured summary."""
        if job_name not in JOB_REGISTRY:
            raise ValueError(f"Unknown automation job '{job_name}'.")

        if job_name == "orders_sync_api":
            svc = OrdersSyncService(self._require_sp_client(), self.storage, self.reports_engine)
            res = svc.sync_orders_incremental(
                trigger_source=trigger_source, triggered_by=triggered_by, fetch_items=True
            )
            return {"job_name": job_name, "status": "SUCCESS", "details": res.__dict__}

        if job_name == "order_status_sync":
            svc = OrdersSyncService(self._require_sp_client(), self.storage, self.reports_engine)
            res = svc.sync_orders_incremental(
                default_lookback_days=3,
                trigger_source=trigger_source,
                triggered_by=triggered_by,
                fetch_items=False,
            )
            return {"job_name": job_name, "status": "SUCCESS", "details": res.__dict__}

        if job_name == "inventory_sync":
            svc = InventorySyncService(self._require_sp_client(), self.storage, self.reports_engine)
            res = svc.sync_inventory(
                trigger_source=trigger_source, triggered_by=triggered_by
            )
            return {"job_name": job_name, "status": "SUCCESS", "details": res.__dict__}

        if job_name == "returns_sync":
            svc = ReturnsSyncService(self._require_sp_client(), self.storage, self.reports_engine)
            ret = svc.sync_returns_report(
                trigger_source=trigger_source, triggered_by=triggered_by
            )
            ref = svc.sync_refunds_from_finances(
                trigger_source=trigger_source, triggered_by=triggered_by
            )
            return {
                "job_name": job_name,
                "status": "SUCCESS",
                "details": {"returns": ret.__dict__, "refunds": ref.__dict__},
            }

        if job_name == "sales_reports_sync":
            return self._run_daily_sales_aggregation(trigger_source, triggered_by)

        if job_name == "settlements_sync":
            svc = SettlementsSyncService(
                self._require_sp_client(), self.storage, self.reports_engine
            )
            summaries = svc.sync_settlements_via_report_list(
                trigger_source=trigger_source, triggered_by=triggered_by
            )
            return {
                "job_name": job_name,
                "status": "SUCCESS",
                "details": {"reports_processed": [s.__dict__ for s in summaries]},
            }

        if job_name == "listings_sync":
            svc = ListingsSyncService(self._require_sp_client(), self.storage, self.reports_engine)
            res = svc.sync_listings(
                trigger_source=trigger_source, triggered_by=triggered_by
            )
            return {"job_name": job_name, "status": "SUCCESS", "details": res.__dict__}

        # daily_snapshot
        return self._run_daily_snapshot(trigger_source, triggered_by)

    def _run_daily_sales_aggregation(
        self, trigger_source: str, triggered_by: str
    ) -> Dict[str, Any]:
        started_at = utc_now_iso()
        sync_log_id = f"sync_sales_agg_{uuid.uuid4().hex[:12]}"
        try:
            window = resolve_date_window("last_30_days")
            res = DailySalesAggregator(self.storage).rebuild_daily_sales(
                start_date=window.start_date, end_date=window.end_date
            )
            write_sync_log(
                storage=self.storage,
                sync_log_id=sync_log_id,
                job_name="sales_reports_sync",
                trigger_source=trigger_source,
                triggered_by=triggered_by,
                started_at=started_at,
                status="SUCCESS",
                records_fetched=res.inserted_count + res.updated_count,
                records_inserted=res.inserted_count,
                records_updated=res.updated_count,
                checkpoint_after=window.end_date,
            )
            return {
                "job_name": "sales_reports_sync",
                "status": "SUCCESS",
                "details": {
                    "inserted": res.inserted_count,
                    "updated": res.updated_count,
                    "window": f"{window.start_date}..{window.end_date}",
                },
            }
        except Exception as exc:
            write_sync_log(
                storage=self.storage,
                sync_log_id=sync_log_id,
                job_name="sales_reports_sync",
                trigger_source=trigger_source,
                triggered_by=triggered_by,
                started_at=started_at,
                status="FAILED",
                records_fetched=0,
                records_inserted=0,
                records_updated=0,
                error_message=str(exc),
            )
            raise

    def _run_daily_snapshot(self, trigger_source: str, triggered_by: str) -> Dict[str, Any]:
        started_at = utc_now_iso()
        sync_log_id = f"sync_snapshot_{uuid.uuid4().hex[:12]}"
        try:
            # Snapshot yesterday IST (complete day)
            window = resolve_date_window("yesterday")
            engine = AnalyticsEngine(self.storage)
            ov = engine.get_executive_overview(window)
            inv = engine.get_inventory_intelligence()
            sku_rows = self.storage.get_records("SKU_MASTER", filters={"channel": "AMAZON_IN"})
            active_skus = sum(1 for r in sku_rows if r.get("product_status") == "ACTIVE")

            kpis = ov["kpis"]
            sales_rows = self.storage.get_analytics_data(
                "DAILY_SALES", start_date=window.start_date, end_date=window.end_date
            )
            shipped_sales = round(
                sum(float(r.get("shipped_product_sales_inr") or 0.0) for r in sales_rows), 2
            )
            refunds_inr = round(
                sum(float(r.get("refund_amount_inr") or 0.0) for r in sales_rows), 2
            )

            now_ts = utc_now_iso()
            snapshot = {
                "snapshot_date_ist": window.start_date,
                "ordered_sales_inr": kpis["total_ordered_sales_inr"],
                "shipped_sales_inr": shipped_sales,
                "units_ordered": kpis["units_ordered"],
                "order_count": kpis["order_count"],
                "aov_inr": kpis["aov_inr"],
                "returns_units": kpis["total_returns"],
                "refunds_inr": refunds_inr,
                "return_rate_pct": kpis["return_rate_pct"],
                "net_settlement_inr": kpis["net_settlement_inr"],
                "estimated_contribution_inr": kpis["estimated_contribution_profit_inr"],
                "ad_spend_inr": kpis["advertising_spend_inr"],
                "active_sku_count": active_skus,
                "low_stock_sku_count": inv["summary"]["stockout_risk_count"],
                "summary_json": json.dumps(
                    {
                        "top_products": [p["seller_sku"] for p in ov["best_performing_products"]],
                        "ads_connected": kpis["ads_connected"],
                    },
                    separators=(",", ":"),
                ),
                "source_updated_at": now_ts,
                "last_updated_at": now_ts,
            }
            res = self.storage.upsert_records("DAILY_SNAPSHOT", [snapshot])
            write_sync_log(
                storage=self.storage,
                sync_log_id=sync_log_id,
                job_name="daily_snapshot",
                trigger_source=trigger_source,
                triggered_by=triggered_by,
                started_at=started_at,
                status="SUCCESS",
                records_fetched=1,
                records_inserted=res.inserted_count,
                records_updated=res.updated_count,
                checkpoint_after=window.start_date,
            )
            return {
                "job_name": "daily_snapshot",
                "status": "SUCCESS",
                "details": snapshot,
            }
        except Exception as exc:
            write_sync_log(
                storage=self.storage,
                sync_log_id=sync_log_id,
                job_name="daily_snapshot",
                trigger_source=trigger_source,
                triggered_by=triggered_by,
                started_at=started_at,
                status="FAILED",
                records_fetched=0,
                records_inserted=0,
                records_updated=0,
                error_message=str(exc),
            )
            raise

    def retry_report_job(
        self, report_job_uid: str, triggered_by: str = "admin"
    ) -> Dict[str, Any]:
        """Recover a failed or incomplete REPORT_JOBS entry idempotently."""
        if self.reports_engine is None:
            raise RuntimeError("AmazonReportsEngine is required to retry report jobs.")
        job = self.storage.get_record_by_id("REPORT_JOBS", report_job_uid)
        if not job:
            raise ValueError(f"REPORT_JOBS '{report_job_uid}' not found.")

        report_type = str(job["report_type"])
        if job.get("amazon_processing_status") in {"CANCELLED", "FATAL"} or not job.get(
            "amazon_report_id"
        ):
            parsed = self.reports_engine.run_report_pipeline(
                report_type=report_type,
                data_start_time=job.get("data_start_time_utc"),
                data_end_time=job.get("data_end_time_utc"),
            )
        else:
            if job.get("amazon_processing_status") != "DONE":
                self.reports_engine.poll_report_until_done(report_job_uid)
            parsed = self.reports_engine.fetch_and_parse_report(report_job_uid)

        self.reports_engine.mark_report_written(parsed.report_job_uid, len(parsed.rows))
        return {
            "report_job_uid": parsed.report_job_uid,
            "report_type": parsed.report_type,
            "rows_parsed": len(parsed.rows),
            "status": "WRITTEN",
            "triggered_by": triggered_by,
        }

    def get_automation_status(self) -> Dict[str, Any]:
        """Aggregate Automation Centre view: schedules, freshness, failures & REPORT_JOBS."""
        sync_logs = self.storage.get_records("SYNC_LOGS")
        report_jobs = self.storage.get_records("REPORT_JOBS")

        now_dt = utc_now()
        logs_by_job: Dict[str, List[Dict[str, Any]]] = {}
        for log in sync_logs:
            jn = str(log.get("job_name") or "")
            if jn:
                logs_by_job.setdefault(jn, []).append(log)

        jobs_status: List[Dict[str, Any]] = []
        stale_count = 0

        for spec in JOB_REGISTRY.values():
            entries = sorted(
                logs_by_job.get(spec.job_name, []),
                key=lambda x: str(x.get("started_at_utc") or ""),
            )
            latest_any = entries[-1] if entries else None
            success_entries = [e for e in entries if e.get("status") == "SUCCESS"]
            latest_success = success_entries[-1] if success_entries else None

            last_success_ts = (
                latest_success.get("finished_at_utc") or latest_success.get("started_at_utc")
                if latest_success
                else None
            )

            if last_success_ts:
                last_dt = parse_iso_utc(str(last_success_ts))
                next_dt = last_dt + timedelta(minutes=spec.interval_minutes)
                age_minutes = (now_dt - last_dt).total_seconds() / 60.0
                if age_minutes <= spec.interval_minutes * 2.0:
                    freshness = "FRESH"
                else:
                    freshness = "STALE"
                    stale_count += 1
                next_scheduled = to_utc_iso(next_dt)
            else:
                freshness = "NEVER_RUN"
                next_scheduled = to_utc_iso(now_dt + timedelta(minutes=spec.interval_minutes))
                stale_count += 1

            imported_count = 0
            if latest_success:
                imported_count = safe_int(latest_success.get("records_inserted"), 0) + safe_int(
                    latest_success.get("records_updated"), 0
                )

            jobs_status.append(
                {
                    "job_name": spec.job_name,
                    "display_name": spec.display_name,
                    "cron_expression": spec.cron_expression,
                    "interval_minutes": spec.interval_minutes,
                    "description": spec.description,
                    "last_successful_sync_utc": last_success_ts,
                    "next_scheduled_sync_utc": next_scheduled,
                    "last_run_status": latest_any.get("status") if latest_any else "NEVER_RUN",
                    "last_error_message": latest_any.get("error_message")
                    if latest_any and latest_any.get("status") == "FAILED"
                    else None,
                    "last_imported_count": imported_count,
                    "freshness_status": freshness,
                }
            )

        failed_logs = sorted(
            [l for l in sync_logs if l.get("status") == "FAILED"],
            key=lambda x: str(x.get("started_at_utc") or ""),
            reverse=True,
        )[:25]

        sorted_reports = sorted(
            report_jobs,
            key=lambda x: str(x.get("last_updated_at") or ""),
            reverse=True,
        )[:50]

        recent_logs = sorted(
            sync_logs,
            key=lambda x: str(x.get("started_at_utc") or ""),
            reverse=True,
        )[:30]

        return {
            "generated_at_utc": to_utc_iso(now_dt),
            "ist_date": now_dt.astimezone(IST_TZ).strftime("%Y-%m-%d"),
            "summary": {
                "total_jobs": len(jobs_status),
                "fresh_jobs": len(jobs_status) - stale_count,
                "stale_or_unrun_jobs": stale_count,
                "failed_runs_count": len(failed_logs),
                "pending_or_failed_reports": sum(
                    1
                    for r in report_jobs
                    if r.get("local_pipeline_status") in {"REQUESTED", "FAILED"}
                ),
            },
            "jobs": jobs_status,
            "failed_jobs": failed_logs,
            "recent_logs": recent_logs,
            "report_jobs": sorted_reports,
        }
