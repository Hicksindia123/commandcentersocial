"""Settlements & Transaction-Level Reconciliation synchronization service."""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from app.integrations.amazon.client import AmazonSPAPIClient
from app.integrations.amazon.reports import AmazonReportsEngine
from app.services.sync_helpers import safe_float, safe_int, write_sync_log
from app.services.time_utils import parse_iso_utc, to_utc_iso, utc_now_iso, utc_to_ist_date
from app.storage.interface import StorageAdapter

RECONCILIATION_TOLERANCE_INR = 0.50


@dataclass(frozen=True)
class SettlementsSyncSummary:
    """Summary of settlement statement & line-item reconciliation sync."""

    sync_log_id: str
    settlements_synced: int
    detail_lines_inserted: int
    detail_lines_updated: int
    variances_found: int


class SettlementsSyncService:
    """Syncs Amazon Settlement Reports / Financial Event Groups with variance detection."""

    def __init__(
        self,
        sp_client: AmazonSPAPIClient,
        storage: StorageAdapter,
        reports_engine: Optional[AmazonReportsEngine] = None,
    ) -> None:
        self.sp_client = sp_client
        self.storage = storage
        self.reports_engine = reports_engine or AmazonReportsEngine(sp_client, storage)

    @staticmethod
    def _classify_settlement_line(
        tx_type: str, amount_type: str, amount_desc: str
    ) -> str:
        tx_lower = tx_type.lower()
        amt_type_lower = amount_type.lower()
        desc_lower = amount_desc.lower()

        if "reimbursement" in tx_lower or "reimbursement" in desc_lower:
            return "reimbursements"
        if "refund" in tx_lower and ("itemprice" in amt_type_lower or "principal" in desc_lower or "tax" in desc_lower):
            return "refunds"
        if "order" in tx_lower and ("itemprice" in amt_type_lower or "promotion" in amt_type_lower):
            return "gross_sales"
        if "commission" in desc_lower or "referral" in desc_lower:
            return "commission"
        if "fba" in desc_lower or "fulfillment" in desc_lower or "fulfilment" in desc_lower or "easyship" in desc_lower:
            return "fulfilment_fees"
        if "fee" in amt_type_lower or "fee" in desc_lower:
            return "other_fees"
        if "adjustment" in tx_lower or "reserve" in desc_lower:
            return "adjustments"
        return "other_fees"

    def process_settlement_report_document(
        self,
        report_id: str,
        report_document_id: str,
        trigger_source: str = "MANUAL_API",
        triggered_by: str = "system",
    ) -> SettlementsSyncSummary:
        """Download, parse, reconcile, and persist an existing V2 Settlement Report."""
        started_at = utc_now_iso()
        sync_log_id = f"sync_settle_{uuid.uuid4().hex[:12]}"
        checkpoint_before = self.storage.get_sync_checkpoint("settlements")

        try:
            now_ts = utc_now_iso()
            job_uid = f"GET_V2_SETTLEMENT_REPORT_DATA_FLAT_FILE_V2__{report_id}"
            self.storage.upsert_records(
                "REPORT_JOBS",
                [
                    {
                        "report_job_uid": job_uid,
                        "report_type": "GET_V2_SETTLEMENT_REPORT_DATA_FLAT_FILE_V2",
                        "amazon_report_id": report_id,
                        "report_document_id": report_document_id,
                        "amazon_processing_status": "DONE",
                        "local_pipeline_status": "REQUESTED",
                        "retry_count": 0,
                        "rows_parsed": 0,
                        "rows_written": 0,
                        "source_updated_at": now_ts,
                        "last_updated_at": now_ts,
                    }
                ],
            )
            parsed = self.reports_engine.fetch_and_parse_report(job_uid)
            summary = self._persist_v2_settlement_rows(
                rows=parsed.rows,
                sync_log_id=sync_log_id,
                started_at=started_at,
                trigger_source=trigger_source,
                triggered_by=triggered_by,
                checkpoint_before=checkpoint_before,
            )
            self.reports_engine.mark_report_written(
                job_uid, summary.settlements_synced + summary.detail_lines_inserted + summary.detail_lines_updated
            )
            return summary
        except Exception as exc:
            write_sync_log(
                storage=self.storage,
                sync_log_id=sync_log_id,
                job_name="settlements_sync",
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

    def _persist_v2_settlement_rows(
        self,
        rows: List[Dict[str, Any]],
        sync_log_id: str,
        started_at: str,
        trigger_source: str,
        triggered_by: str,
        checkpoint_before: Optional[str],
    ) -> SettlementsSyncSummary:
        sync_ts = utc_now_iso()
        today_ist = utc_to_ist_date(sync_ts)

        headers_by_id: Dict[str, Dict[str, Any]] = {}
        detail_lines: List[Dict[str, Any]] = []
        stated_totals: Dict[str, Optional[float]] = {}

        for idx, row in enumerate(rows):
            settlement_id = str(row.get("settlement-id") or "").strip()
            if not settlement_id:
                continue

            if settlement_id not in headers_by_id:
                start_raw = str(row.get("settlement-start-date") or sync_ts)
                end_raw = str(row.get("settlement-end-date") or sync_ts)
                dep_raw = str(row.get("deposit-date") or "").strip()
                headers_by_id[settlement_id] = {
                    "settlement_id": settlement_id,
                    "settlement_start_date_utc": to_utc_iso(parse_iso_utc(start_raw)),
                    "settlement_end_date_utc": to_utc_iso(parse_iso_utc(end_raw)),
                    "deposit_date_utc": to_utc_iso(parse_iso_utc(dep_raw)) if dep_raw else None,
                    "processing_status": "CLOSED" if dep_raw else "OPEN",
                    "gross_sales_amount_inr": 0.0,
                    "total_refunds_inr": 0.0,
                    "total_commission_inr": 0.0,
                    "total_fulfilment_fees_inr": 0.0,
                    "total_other_fees_inr": 0.0,
                    "total_reimbursements_inr": 0.0,
                    "total_adjustments_inr": 0.0,
                    "net_settlement_amount_inr": 0.0,
                    "currency": str(row.get("currency") or "INR"),
                    "reconciliation_status": "PENDING",
                    "raw_json": None,
                    "source_updated_at": to_utc_iso(parse_iso_utc(end_raw)),
                    "last_updated_at": sync_ts,
                }

            total_amt_raw = row.get("total-amount")
            if total_amt_raw not in (None, ""):
                stated_totals[settlement_id] = safe_float(total_amt_raw, 0.0)

            tx_type = str(row.get("transaction-type") or "").strip()
            amount_type = str(row.get("amount-type") or "").strip()
            amount_desc = str(row.get("amount-description") or "").strip()
            amount_raw = row.get("amount")
            if not tx_type and amount_raw in (None, ""):
                continue  # Header-only summary row in V2 flat file

            amount_inr = safe_float(amount_raw, 0.0)
            posted_raw = str(row.get("posted-date-time") or row.get("posted-date") or sync_ts).strip()
            posted_utc = to_utc_iso(parse_iso_utc(posted_raw))
            posted_ist = utc_to_ist_date(posted_utc)
            order_id = str(row.get("order-id") or "").strip() or None
            order_item_code = str(row.get("order-item-code") or "").strip() or None
            seller_sku = str(row.get("sku") or "").strip() or None
            qty_raw = row.get("quantity-purchased")
            qty = safe_int(qty_raw, 0) if qty_raw not in (None, "") else None

            bucket = self._classify_settlement_line(tx_type, amount_type, amount_desc)
            hdr = headers_by_id[settlement_id]
            if bucket == "gross_sales":
                hdr["gross_sales_amount_inr"] = round(hdr["gross_sales_amount_inr"] + amount_inr, 2)
            elif bucket == "refunds":
                hdr["total_refunds_inr"] = round(hdr["total_refunds_inr"] + amount_inr, 2)
            elif bucket == "commission":
                hdr["total_commission_inr"] = round(hdr["total_commission_inr"] + amount_inr, 2)
            elif bucket == "fulfilment_fees":
                hdr["total_fulfilment_fees_inr"] = round(hdr["total_fulfilment_fees_inr"] + amount_inr, 2)
            elif bucket == "reimbursements":
                hdr["total_reimbursements_inr"] = round(hdr["total_reimbursements_inr"] + amount_inr, 2)
            elif bucket == "adjustments":
                hdr["total_adjustments_inr"] = round(hdr["total_adjustments_inr"] + amount_inr, 2)
            else:
                hdr["total_other_fees_inr"] = round(hdr["total_other_fees_inr"] + amount_inr, 2)

            hdr["net_settlement_amount_inr"] = round(hdr["net_settlement_amount_inr"] + amount_inr, 2)

            seed = (
                f"{settlement_id}__{tx_type}__{order_id or ''}__{order_item_code or ''}"
                f"__{seller_sku or ''}__{posted_utc}__{amount_type}__{amount_desc}__{amount_inr}__{idx}"
            )
            line_uid = f"STL_{settlement_id}_{hashlib.sha1(seed.encode('utf-8')).hexdigest()[:12]}"

            detail_lines.append(
                {
                    "settlement_line_uid": line_uid,
                    "settlement_id": settlement_id,
                    "transaction_type": tx_type or "Other",
                    "amazon_order_id": order_id,
                    "order_item_code": order_item_code,
                    "seller_sku": seller_sku,
                    "posted_date_utc": posted_utc,
                    "posted_date_ist": posted_ist,
                    "amount_type": amount_type or "Other",
                    "amount_description": amount_desc or "Unspecified",
                    "amount_inr": amount_inr,
                    "quantity_purchased": qty,
                    "currency": str(row.get("currency") or "INR"),
                    "raw_json": json.dumps(row, separators=(",", ":")),
                    "source_updated_at": posted_utc,
                    "last_updated_at": sync_ts,
                }
            )

        variance_alerts: List[Dict[str, Any]] = []
        for sid, hdr in headers_by_id.items():
            stated = stated_totals.get(sid)
            computed = hdr["net_settlement_amount_inr"]
            if stated is None:
                hdr["reconciliation_status"] = "PENDING"
            else:
                diff = round(stated - computed, 2)
                if abs(diff) <= RECONCILIATION_TOLERANCE_INR:
                    hdr["reconciliation_status"] = "MATCHED"
                else:
                    hdr["reconciliation_status"] = "VARIANCE_FOUND"
                    variance_alerts.append(
                        {
                            "alert_id": f"SETTLEMENT_VARIANCE__{sid}__{today_ist}",
                            "alert_type": "SETTLEMENT_VARIANCE",
                            "severity": "HIGH",
                            "entity_type": "SETTLEMENT",
                            "entity_id": sid,
                            "title": f"Settlement Reconciliation Variance: {sid}",
                            "description": (
                                f"Amazon stated net deposit={stated:.2f} INR vs computed "
                                f"transaction line sum={computed:.2f} INR (variance={diff:+.2f} INR)."
                            ),
                            "status": "OPEN",
                            "metric_value": f"{diff:+.2f} INR",
                            "threshold_value": f"+/- {RECONCILIATION_TOLERANCE_INR:.2f} INR",
                            "source_updated_at": sync_ts,
                            "last_updated_at": sync_ts,
                        }
                    )

        settlements_list = list(headers_by_id.values())
        self.storage.upsert_records("SETTLEMENTS", settlements_list)
        det_res = self.storage.upsert_records("SETTLEMENT_DETAILS", detail_lines)
        if variance_alerts:
            self.storage.upsert_records("ALERTS", variance_alerts)

        self.storage.update_sync_checkpoint("settlements", sync_ts, updated_by=triggered_by)
        write_sync_log(
            storage=self.storage,
            sync_log_id=sync_log_id,
            job_name="settlements_sync",
            trigger_source=trigger_source,
            triggered_by=triggered_by,
            started_at=started_at,
            status="SUCCESS",
            records_fetched=len(rows),
            records_inserted=det_res.inserted_count,
            records_updated=det_res.updated_count,
            checkpoint_before=checkpoint_before,
            checkpoint_after=sync_ts,
        )

        return SettlementsSyncSummary(
            sync_log_id=sync_log_id,
            settlements_synced=len(settlements_list),
            detail_lines_inserted=det_res.inserted_count,
            detail_lines_updated=det_res.updated_count,
            variances_found=len(variance_alerts),
        )

    def sync_settlements_via_report_list(
        self,
        max_reports: int = 5,
        trigger_source: str = "MANUAL_API",
        triggered_by: str = "system",
    ) -> List[SettlementsSyncSummary]:
        """Discover recent Amazon-generated V2 Settlement Reports and process new ones."""
        resp = self.sp_client.request(
            "GET",
            "/reports/2021-06-30/reports",
            params={
                "reportTypes": "GET_V2_SETTLEMENT_REPORT_DATA_FLAT_FILE_V2",
                "processingStatuses": "DONE",
                "pageSize": max_reports,
            },
            rate_key="GET:/reports/2021-06-30/reports",
        )
        reports = resp.get("reports") or []
        summaries: List[SettlementsSyncSummary] = []

        for rpt in reports:
            rpt_id = str(rpt.get("reportId") or "").strip()
            doc_id = str(rpt.get("reportDocumentId") or "").strip()
            if not rpt_id or not doc_id:
                continue

            existing_job = self.storage.get_record_by_id(
                "REPORT_JOBS",
                f"GET_V2_SETTLEMENT_REPORT_DATA_FLAT_FILE_V2__{rpt_id}",
            )
            if existing_job and existing_job.get("local_pipeline_status") == "WRITTEN":
                continue

            summaries.append(
                self.process_settlement_report_document(
                    report_id=rpt_id,
                    report_document_id=doc_id,
                    trigger_source=trigger_source,
                    triggered_by=triggered_by,
                )
            )
        return summaries
