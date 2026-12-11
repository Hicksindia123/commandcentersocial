"""Returns Report & Finances Refunds synchronization service."""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Dict, List, Optional

from app.integrations.amazon.client import AmazonSPAPIClient
from app.integrations.amazon.reports import AmazonReportsEngine
from app.services.sync_helpers import load_sku_mapping, safe_float, safe_int, write_sync_log
from app.services.time_utils import parse_iso_utc, to_utc_iso, utc_now, utc_now_iso, utc_to_ist_date
from app.storage.interface import StorageAdapter


@dataclass(frozen=True)
class ReturnsSyncSummary:
    """Summary of customer returns & financial refunds sync."""

    sync_log_id: str
    returns_inserted: int
    returns_updated: int
    refunds_inserted: int
    refunds_updated: int
    high_return_alerts: int


class ReturnsSyncService:
    """Syncs customer returns (Reports API) and financial refunds (Finances API)."""

    def __init__(
        self,
        sp_client: AmazonSPAPIClient,
        storage: StorageAdapter,
        reports_engine: Optional[AmazonReportsEngine] = None,
    ) -> None:
        self.sp_client = sp_client
        self.storage = storage
        self.reports_engine = reports_engine or AmazonReportsEngine(sp_client, storage)

    def sync_returns_report(
        self,
        data_start_time: Optional[str] = None,
        data_end_time: Optional[str] = None,
        high_return_threshold_pct: float = 10.0,
        min_units_for_alert: int = 5,
        trigger_source: str = "MANUAL_API",
        triggered_by: str = "system",
        max_polls: int = 12,
        poll_interval_seconds: float = 5.0,
    ) -> ReturnsSyncSummary:
        """Fetch FBA customer returns report, persist RETURNS, and flag high-return SKUs."""
        started_at = utc_now_iso()
        sync_log_id = f"sync_returns_{uuid.uuid4().hex[:12]}"
        checkpoint_before = self.storage.get_sync_checkpoint("returns")

        try:
            parsed = self.reports_engine.run_report_pipeline(
                report_type="GET_FBA_FULFILLMENT_CUSTOMER_RETURNS_DATA",
                data_start_time=data_start_time,
                data_end_time=data_end_time,
                max_polls=max_polls,
                poll_interval_seconds=poll_interval_seconds,
            )
            sku_map = load_sku_mapping(self.storage, channel="AMAZON_IN")
            sync_ts = utc_now_iso()
            today_ist = utc_to_ist_date(sync_ts)

            return_records: List[Dict[str, Any]] = []
            for idx, row in enumerate(parsed.rows):
                order_id = str(row.get("order-id") or row.get("amazon-order-id") or "").strip()
                seller_sku = str(row.get("sku") or "").strip()
                if not order_id or not seller_sku:
                    continue

                ret_date_raw = str(row.get("return-date") or sync_ts).strip()
                ret_utc = to_utc_iso(parse_iso_utc(ret_date_raw))
                ret_ist = utc_to_ist_date(ret_utc)
                lpn = str(row.get("license-plate-number") or row.get("lpn") or "").strip()
                unique_seed = f"{order_id}__{seller_sku}__{ret_utc}__{lpn or idx}"
                digest = hashlib.sha1(unique_seed.encode("utf-8")).hexdigest()[:12]
                return_uid = f"RET_{order_id}_{digest}"

                return_records.append(
                    {
                        "return_uid": return_uid,
                        "amazon_order_id": order_id,
                        "return_date_utc": ret_utc,
                        "return_date_ist": ret_ist,
                        "seller_sku": seller_sku,
                        "asin": row.get("asin"),
                        "internal_hicks_sku": sku_map.get(seller_sku),
                        "quantity": safe_int(row.get("quantity"), 1),
                        "return_reason": row.get("reason") or "UNSPECIFIED",
                        "detailed_disposition": row.get("detailed-disposition"),
                        "return_status": row.get("status"),
                        "fulfilment_channel": row.get("fulfillment-center-id") or "AFN",
                        "customer_comments": row.get("customer-comments"),
                        "raw_json": json.dumps(row, separators=(",", ":")),
                        "source_updated_at": ret_utc,
                        "last_updated_at": sync_ts,
                    }
                )

            ret_res = self.storage.upsert_records("RETURNS", return_records)
            self.reports_engine.mark_report_written(parsed.report_job_uid, len(return_records))

            alerts = self._evaluate_high_return_alerts(
                today_ist=today_ist,
                sync_ts=sync_ts,
                threshold_pct=high_return_threshold_pct,
                min_units=min_units_for_alert,
            )
            alerts_res = self.storage.upsert_records("ALERTS", alerts)

            self.storage.update_sync_checkpoint("returns", sync_ts, updated_by=triggered_by)
            write_sync_log(
                storage=self.storage,
                sync_log_id=sync_log_id,
                job_name="returns_sync",
                trigger_source=trigger_source,
                triggered_by=triggered_by,
                started_at=started_at,
                status="SUCCESS",
                records_fetched=len(return_records),
                records_inserted=ret_res.inserted_count,
                records_updated=ret_res.updated_count,
                checkpoint_before=checkpoint_before,
                checkpoint_after=sync_ts,
            )

            return ReturnsSyncSummary(
                sync_log_id=sync_log_id,
                returns_inserted=ret_res.inserted_count,
                returns_updated=ret_res.updated_count,
                refunds_inserted=0,
                refunds_updated=0,
                high_return_alerts=alerts_res.inserted_count + alerts_res.updated_count,
            )
        except Exception as exc:
            write_sync_log(
                storage=self.storage,
                sync_log_id=sync_log_id,
                job_name="returns_sync",
                trigger_source=trigger_source,
                triggered_by=triggered_by,
                started_at=started_at,
                status="FAILED",
                records_fetched=0,
                records_inserted=0,
                records_updated=0,
                checkpoint_before=checkpoint_before,
                checkpoint_after=checkpoint_before,
                error_message=str(exc),
            )
            raise

    def _evaluate_high_return_alerts(
        self,
        today_ist: str,
        sync_ts: str,
        threshold_pct: float,
        min_units: int,
    ) -> List[Dict[str, Any]]:
        end_dt = utc_now()
        start_ist = utc_to_ist_date((end_dt - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        end_ist = utc_to_ist_date(end_dt.strftime("%Y-%m-%dT%H:%M:%SZ"))

        sales_rows = self.storage.get_analytics_data(
            "DAILY_SALES", start_date=start_ist, end_date=end_ist
        )
        return_rows = self.storage.get_analytics_data(
            "RETURNS", start_date=start_ist, end_date=end_ist
        )

        sold_by_sku: Dict[str, int] = {}
        for s in sales_rows:
            sku = str(s.get("seller_sku") or "").strip()
            if sku and sku != "__ALL__":
                sold_by_sku[sku] = sold_by_sku.get(sku, 0) + safe_int(s.get("ordered_units"), 0)

        ret_by_sku: Dict[str, int] = {}
        for r in return_rows:
            sku = str(r.get("seller_sku") or "").strip()
            if sku:
                ret_by_sku[sku] = ret_by_sku.get(sku, 0) + safe_int(r.get("quantity"), 0)

        alerts: List[Dict[str, Any]] = []
        for sku, ret_qty in ret_by_sku.items():
            sold_qty = sold_by_sku.get(sku, 0)
            if sold_qty < min_units or sold_qty <= 0:
                continue
            rate_pct = round((ret_qty / sold_qty) * 100.0, 2)
            if rate_pct >= threshold_pct:
                severity = "CRITICAL" if rate_pct >= (threshold_pct * 2.0) else "HIGH"
                alerts.append(
                    {
                        "alert_id": f"HIGH_RETURN_RATE__{sku}__{today_ist}",
                        "alert_type": "HIGH_RETURN_RATE",
                        "severity": severity,
                        "entity_type": "SKU",
                        "entity_id": sku,
                        "title": f"High Return Rate ({rate_pct:.1f}%): {sku}",
                        "description": (
                            f"30d returned units={ret_qty} vs ordered units={sold_qty} "
                            f"({rate_pct:.2f}% >= {threshold_pct:.1f}% threshold)."
                        ),
                        "status": "OPEN",
                        "metric_value": f"{rate_pct:.2f}%",
                        "threshold_value": f"{threshold_pct:.1f}%",
                        "source_updated_at": sync_ts,
                        "last_updated_at": sync_ts,
                    }
                )
        return alerts

    def sync_refunds_from_finances(
        self,
        default_lookback_days: int = 30,
        trigger_source: str = "MANUAL_API",
        triggered_by: str = "system",
    ) -> ReturnsSyncSummary:
        """Fetch RefundEventList from SP-API Finances v0 and batch-upsert REFUNDS."""
        started_at = utc_now_iso()
        sync_log_id = f"sync_refunds_{uuid.uuid4().hex[:12]}"
        checkpoint_before = self.storage.get_sync_checkpoint("refunds_finances")

        if checkpoint_before:
            since_dt = parse_iso_utc(checkpoint_before) - timedelta(minutes=15)
        else:
            since_dt = utc_now() - timedelta(days=default_lookback_days)
        now_upper = utc_now() - timedelta(minutes=2)
        if since_dt >= now_upper:
            since_dt = now_upper - timedelta(minutes=15)

        posted_after = to_utc_iso(since_dt)
        posted_before = to_utc_iso(now_upper)

        try:
            sync_ts = utc_now_iso()
            refund_records: List[Dict[str, Any]] = []
            max_posted_ts: Optional[str] = checkpoint_before

            for page in self.sp_client.paginate(
                "GET",
                "/finances/v0/financialEvents",
                params={
                    "PostedAfter": posted_after,
                    "PostedBefore": posted_before,
                    "MaxResultsPerPage": 100,
                },
                rate_key="GET:/finances/v0/financialEvents",
            ):
                fin_events = ((page.get("payload") or {}).get("FinancialEvents")) or {}
                refund_events = fin_events.get("RefundEventList") or []

                for ev in refund_events:
                    order_id = str(ev.get("AmazonOrderId") or "").strip()
                    posted_raw = str(ev.get("PostedDate") or sync_ts)
                    posted_utc = to_utc_iso(parse_iso_utc(posted_raw))
                    posted_ist = utc_to_ist_date(posted_utc)
                    if not max_posted_ts or posted_utc > max_posted_ts:
                        max_posted_ts = posted_utc

                    items = ev.get("ShipmentItemAdjustmentList") or []
                    for idx, item in enumerate(items):
                        seller_sku = str(item.get("SellerSKU") or "").strip()
                        qty = safe_int(item.get("QuantityShipped"), 1)
                        order_item_id = str(item.get("OrderItemAdjustmentId") or idx)

                        principal = 0.0
                        tax = 0.0
                        for chg in item.get("ItemChargeAdjustmentList") or []:
                            amt = safe_float((chg.get("ChargeAmount") or {}).get("CurrencyAmount"), 0.0)
                            ctype = str(chg.get("ChargeType") or "")
                            if ctype == "Principal":
                                principal += abs(amt)
                            elif "Tax" in ctype:
                                tax += abs(amt)

                        commission_refund = 0.0
                        refund_admin_fee = 0.0
                        for fee in item.get("ItemFeeAdjustmentList") or []:
                            amt = safe_float((fee.get("FeeAmount") or {}).get("CurrencyAmount"), 0.0)
                            ftype = str(fee.get("FeeType") or "")
                            if "RefundCommission" in ftype:
                                refund_admin_fee += abs(amt)
                            elif "Commission" in ftype:
                                commission_refund += abs(amt)

                        net_impact = round(
                            -(principal + tax) + commission_refund - refund_admin_fee, 2
                        )
                        refund_uid = f"FIN_{order_id}__{seller_sku or 'NA'}__{posted_utc}__{order_item_id}"

                        refund_records.append(
                            {
                                "refund_uid": refund_uid,
                                "amazon_order_id": order_id,
                                "settlement_id": None,
                                "posted_date_utc": posted_utc,
                                "posted_date_ist": posted_ist,
                                "seller_sku": seller_sku or None,
                                "asin": None,
                                "refund_quantity": qty,
                                "principal_refund_inr": round(principal, 2),
                                "tax_refund_inr": round(tax, 2),
                                "commission_refund_inr": round(commission_refund, 2),
                                "refund_admin_fee_inr": round(refund_admin_fee, 2),
                                "net_refund_impact_inr": net_impact,
                                "currency": "INR",
                                "raw_json": json.dumps(item, separators=(",", ":")),
                                "source_updated_at": posted_utc,
                                "last_updated_at": sync_ts,
                            }
                        )

            res = self.storage.upsert_records("REFUNDS", refund_records)
            checkpoint_after = max_posted_ts or posted_before
            self.storage.update_sync_checkpoint(
                "refunds_finances", checkpoint_after, updated_by=triggered_by
            )
            write_sync_log(
                storage=self.storage,
                sync_log_id=sync_log_id,
                job_name="refunds_sync_finances",
                trigger_source=trigger_source,
                triggered_by=triggered_by,
                started_at=started_at,
                status="SUCCESS",
                records_fetched=len(refund_records),
                records_inserted=res.inserted_count,
                records_updated=res.updated_count,
                checkpoint_before=checkpoint_before,
                checkpoint_after=checkpoint_after,
            )

            return ReturnsSyncSummary(
                sync_log_id=sync_log_id,
                returns_inserted=0,
                returns_updated=0,
                refunds_inserted=res.inserted_count,
                refunds_updated=res.updated_count,
                high_return_alerts=0,
            )
        except Exception as exc:
            write_sync_log(
                storage=self.storage,
                sync_log_id=sync_log_id,
                job_name="refunds_sync_finances",
                trigger_source=trigger_source,
                triggered_by=triggered_by,
                started_at=started_at,
                status="FAILED",
                records_fetched=0,
                records_inserted=0,
                records_updated=0,
                checkpoint_before=checkpoint_before,
                checkpoint_after=checkpoint_before,
                error_message=str(exc),
            )
            raise
