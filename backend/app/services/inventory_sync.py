"""FBA/MFN Inventory, Ageing, Sales Velocity, and Stockout Risk synchronization service."""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Dict, List, Optional

from app.integrations.amazon.client import AmazonSPAPIClient
from app.integrations.amazon.exceptions import AmazonPermissionError, AmazonSPAPIError
from app.integrations.amazon.reports import AmazonReportsEngine
from app.services.sync_helpers import load_sku_mapping, safe_int, write_sync_log
from app.services.time_utils import utc_now, utc_now_iso, utc_to_ist_date
from app.storage.interface import StorageAdapter

logger = logging.getLogger("hicks_command_centre.services.inventory")


def classify_stockout_risk(available_qty: int, avg_daily_sales_30d: float) -> tuple[Optional[float], str]:
    """Compute Estimated Days of Inventory (DOI) and stockout risk tier."""
    if avg_daily_sales_30d <= 0.0:
        return None, "NO_SALES"
    doi = round(available_qty / avg_daily_sales_30d, 1)
    if available_qty <= 0 or doi <= 7.0:
        return doi, "CRITICAL"
    if doi <= 14.0:
        return doi, "HIGH"
    if doi <= 30.0:
        return doi, "MODERATE"
    return doi, "HEALTHY"


@dataclass(frozen=True)
class InventorySyncSummary:
    """Execution summary for inventory & stockout risk synchronization."""

    sync_log_id: str
    skus_synced: int
    inserted_count: int
    updated_count: int
    critical_or_high_alerts: int


class InventorySyncService:
    """Syncs FBA Inventory Summaries (+ optional ageing & MFN fallback) into INVENTORY."""

    def __init__(
        self,
        sp_client: AmazonSPAPIClient,
        storage: StorageAdapter,
        reports_engine: Optional[AmazonReportsEngine] = None,
    ) -> None:
        self.sp_client = sp_client
        self.storage = storage
        self.reports_engine = reports_engine or AmazonReportsEngine(sp_client, storage)

    def _compute_30d_velocity_by_sku(self) -> Dict[str, float]:
        """Compute trailing 30-day average daily units ordered per SKU from DAILY_SALES."""
        end_dt = utc_now()
        start_dt = end_dt - timedelta(days=30)
        start_ist = utc_to_ist_date(start_dt.strftime("%Y-%m-%dT%H:%M:%SZ"))
        end_ist = utc_to_ist_date(end_dt.strftime("%Y-%m-%dT%H:%M:%SZ"))

        sales_rows = self.storage.get_analytics_data(
            "DAILY_SALES", start_date=start_ist, end_date=end_ist
        )
        units_by_sku: Dict[str, int] = {}
        for row in sales_rows:
            sku = str(row.get("seller_sku") or "").strip()
            if not sku or sku == "__ALL__":
                continue
            units_by_sku[sku] = units_by_sku.get(sku, 0) + safe_int(row.get("ordered_units"), 0)

        return {sku: round(total / 30.0, 3) for sku, total in units_by_sku.items()}

    def _fetch_ageing_by_sku(self) -> Dict[str, Dict[str, int]]:
        """Attempt to fetch FBA Inventory Planning ageing buckets if report role permits."""
        try:
            parsed = self.reports_engine.run_report_pipeline(
                report_type="GET_FBA_INVENTORY_PLANNING_DATA",
                max_polls=6,
                poll_interval_seconds=2.0,
            )
            age_map: Dict[str, Dict[str, int]] = {}
            for row in parsed.rows:
                sku = str(row.get("sku") or "").strip()
                if not sku:
                    continue
                age_map[sku] = {
                    "age_0_90_days_qty": safe_int(row.get("inv-age-0-to-90-days"), 0),
                    "age_91_180_days_qty": safe_int(row.get("inv-age-91-to-180-days"), 0),
                    "age_181_270_days_qty": safe_int(row.get("inv-age-181-to-270-days"), 0),
                    "age_271_365_days_qty": safe_int(row.get("inv-age-271-to-365-days"), 0),
                    "age_365_plus_days_qty": safe_int(row.get("inv-age-365-plus-days"), 0),
                }
            self.reports_engine.mark_report_written(parsed.report_job_uid, len(age_map))
            return age_map
        except (AmazonPermissionError, AmazonSPAPIError) as exc:
            logger.info("Inventory ageing report unavailable/skipped: %s", exc)
            return {}

    def sync_inventory(
        self,
        include_ageing: bool = False,
        include_mfn_from_listings: bool = True,
        trigger_source: str = "MANUAL_API",
        triggered_by: str = "system",
    ) -> InventorySyncSummary:
        """Fetch FBA inventory summaries, compute velocity & DOI, upsert INVENTORY & ALERTS."""
        started_at = utc_now_iso()
        sync_log_id = f"sync_inventory_{uuid.uuid4().hex[:12]}"
        checkpoint_before = self.storage.get_sync_checkpoint("inventory")

        try:
            sku_map = load_sku_mapping(self.storage, channel="AMAZON_IN")
            velocity_map = self._compute_30d_velocity_by_sku()
            ageing_map = self._fetch_ageing_by_sku() if include_ageing else {}

            sync_ts = utc_now_iso()
            today_ist = utc_to_ist_date(sync_ts)
            inventory_records: List[Dict[str, Any]] = []
            stockout_alerts: List[Dict[str, Any]] = []
            seen_fba_skus = set()

            for page in self.sp_client.paginate(
                "GET",
                "/fba/inventory/v1/summaries",
                params={
                    "details": "true",
                    "granularityType": "Marketplace",
                    "granularityId": self.sp_client.marketplace_id,
                    "marketplaceIds": self.sp_client.marketplace_id,
                },
                next_token_param="nextToken",
                rate_key="GET:/fba/inventory/v1/summaries",
            ):
                summaries = (page.get("payload") or {}).get("inventorySummaries", []) or []
                for item in summaries:
                    seller_sku = str(item.get("sellerSku") or "").strip()
                    if not seller_sku:
                        continue
                    seen_fba_skus.add(seller_sku)

                    details = item.get("inventoryDetails") or {}
                    reserved_details = details.get("reservedQuantity") or {}
                    unfulfillable_details = details.get("unfulfillableQuantity") or {}

                    available_qty = safe_int(details.get("fulfillableQuantity"), 0)
                    reserved_qty = safe_int(reserved_details.get("totalReservedQuantity"), 0)
                    inbound_working = safe_int(details.get("inboundWorkingQuantity"), 0)
                    inbound_shipped = safe_int(details.get("inboundShippedQuantity"), 0)
                    inbound_receiving = safe_int(details.get("inboundReceivingQuantity"), 0)
                    unfulfillable = safe_int(
                        unfulfillable_details.get("totalUnfulfillableQuantity"), 0
                    )

                    avg_daily = velocity_map.get(seller_sku, 0.0)
                    doi, risk = classify_stockout_risk(available_qty, avg_daily)
                    age_data = ageing_map.get(seller_sku, {})

                    inventory_records.append(
                        {
                            "inventory_uid": f"{seller_sku}__AFN",
                            "seller_sku": seller_sku,
                            "fnsku": item.get("fnSku"),
                            "asin": item.get("asin"),
                            "internal_hicks_sku": sku_map.get(seller_sku),
                            "fulfilment_channel": "AFN",
                            "available_qty": available_qty,
                            "reserved_qty": reserved_qty,
                            "inbound_working_qty": inbound_working,
                            "inbound_shipped_qty": inbound_shipped,
                            "inbound_receiving_qty": inbound_receiving,
                            "unfulfillable_qty": unfulfillable,
                            "age_0_90_days_qty": age_data.get("age_0_90_days_qty"),
                            "age_91_180_days_qty": age_data.get("age_91_180_days_qty"),
                            "age_181_270_days_qty": age_data.get("age_181_270_days_qty"),
                            "age_271_365_days_qty": age_data.get("age_271_365_days_qty"),
                            "age_365_plus_days_qty": age_data.get("age_365_plus_days_qty"),
                            "avg_daily_sales_30d": avg_daily,
                            "estimated_doi_days": doi,
                            "stockout_risk_level": risk,
                            "raw_json": json.dumps(item, separators=(",", ":")),
                            "source_updated_at": item.get("lastUpdatedTime") or sync_ts,
                            "last_updated_at": sync_ts,
                        }
                    )

                    if risk in {"CRITICAL", "HIGH"}:
                        stockout_alerts.append(
                            {
                                "alert_id": f"STOCKOUT_RISK__{seller_sku}__{today_ist}",
                                "alert_type": "STOCKOUT_RISK",
                                "severity": risk,
                                "entity_type": "SKU",
                                "entity_id": seller_sku,
                                "title": f"{risk} Stockout Risk: {seller_sku} ({doi} days cover)",
                                "description": (
                                    f"Available FBA qty={available_qty}, 30d avg daily sales={avg_daily:.2f}, "
                                    f"estimated DOI={doi} days, inbound={inbound_shipped + inbound_receiving}. "
                                    "Manual replenishment review recommended (no auto-PO placed)."
                                ),
                                "status": "OPEN",
                                "metric_value": f"{doi} days",
                                "threshold_value": "14 days",
                                "source_updated_at": sync_ts,
                                "last_updated_at": sync_ts,
                            }
                        )

            if include_mfn_from_listings:
                listings = self.storage.get_records("LISTINGS", filters={"fulfilment_channel": "MFN"})
                for lst in listings:
                    seller_sku = str(lst.get("seller_sku") or "").strip()
                    if not seller_sku or seller_sku in seen_fba_skus:
                        continue
                    attrs = {}
                    try:
                        attrs = json.loads(lst.get("attributes_json") or "{}")
                    except ValueError:
                        attrs = {}
                    if attrs.get("mfn_quantity") in (None, ""):
                        continue
                    avail_mfn = safe_int(attrs.get("mfn_quantity"), 0)
                    avg_daily = velocity_map.get(seller_sku, 0.0)
                    doi, risk = classify_stockout_risk(avail_mfn, avg_daily)
                    inventory_records.append(
                        {
                            "inventory_uid": f"{seller_sku}__MFN",
                            "seller_sku": seller_sku,
                            "fnsku": None,
                            "asin": lst.get("asin"),
                            "internal_hicks_sku": sku_map.get(seller_sku),
                            "fulfilment_channel": "MFN",
                            "available_qty": avail_mfn,
                            "reserved_qty": 0,
                            "inbound_working_qty": 0,
                            "inbound_shipped_qty": 0,
                            "inbound_receiving_qty": 0,
                            "unfulfillable_qty": 0,
                            "age_0_90_days_qty": None,
                            "age_91_180_days_qty": None,
                            "age_181_270_days_qty": None,
                            "age_271_365_days_qty": None,
                            "age_365_plus_days_qty": None,
                            "avg_daily_sales_30d": avg_daily,
                            "estimated_doi_days": doi,
                            "stockout_risk_level": risk,
                            "raw_json": None,
                            "source_updated_at": lst.get("source_updated_at") or sync_ts,
                            "last_updated_at": sync_ts,
                        }
                    )

            inv_res = self.storage.upsert_records("INVENTORY", inventory_records)
            alerts_res = self.storage.upsert_records("ALERTS", stockout_alerts)

            self.storage.update_sync_checkpoint("inventory", sync_ts, updated_by=triggered_by)
            write_sync_log(
                storage=self.storage,
                sync_log_id=sync_log_id,
                job_name="inventory_sync",
                trigger_source=trigger_source,
                triggered_by=triggered_by,
                started_at=started_at,
                status="SUCCESS",
                records_fetched=len(inventory_records),
                records_inserted=inv_res.inserted_count,
                records_updated=inv_res.updated_count,
                checkpoint_before=checkpoint_before,
                checkpoint_after=sync_ts,
            )

            return InventorySyncSummary(
                sync_log_id=sync_log_id,
                skus_synced=len(inventory_records),
                inserted_count=inv_res.inserted_count,
                updated_count=inv_res.updated_count,
                critical_or_high_alerts=alerts_res.inserted_count + alerts_res.updated_count,
            )
        except Exception as exc:
            write_sync_log(
                storage=self.storage,
                sync_log_id=sync_log_id,
                job_name="inventory_sync",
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
