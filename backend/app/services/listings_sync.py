"""Merchant Listings & SKU Master Exception Queue synchronization service."""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from app.integrations.amazon.client import AmazonSPAPIClient
from app.integrations.amazon.exceptions import AmazonPermissionError, AmazonSPAPIError
from app.integrations.amazon.reports import AmazonReportsEngine
from app.services.sync_helpers import safe_float, write_sync_log
from app.services.time_utils import utc_now_iso, utc_to_ist_date
from app.storage.interface import StorageAdapter

logger = logging.getLogger("hicks_command_centre.services.listings")


@dataclass(frozen=True)
class ListingsSyncSummary:
    """Execution summary for merchant listings & SKU Master exception queue sync."""

    sync_log_id: str
    listings_fetched: int
    listings_inserted: int
    listings_updated: int
    new_unmapped_skus: int
    alerts_created: int


class ListingsSyncService:
    """Syncs GET_MERCHANT_LISTINGS_ALL_DATA into LISTINGS and populates SKU_MASTER exception queue."""

    def __init__(
        self,
        sp_client: AmazonSPAPIClient,
        storage: StorageAdapter,
        reports_engine: Optional[AmazonReportsEngine] = None,
    ) -> None:
        self.sp_client = sp_client
        self.storage = storage
        self.reports_engine = reports_engine or AmazonReportsEngine(sp_client, storage)

    def _enrich_catalog_attributes(self, asin: str) -> Dict[str, Any]:
        """Fetch optional Catalog Items 2022-04-01 brand/category attributes where permitted."""
        if not asin:
            return {}
        try:
            resp = self.sp_client.request(
                "GET",
                f"/catalog/2022-04-01/items/{asin}",
                params={
                    "marketplaceIds": self.sp_client.marketplace_id,
                    "includedData": "summaries,productTypes",
                },
                rate_key="GET:/catalog/2022-04-01/items/{asin}",
            )
            summaries = resp.get("summaries") or []
            product_types = resp.get("productTypes") or []
            first_summary = summaries[0] if summaries else {}
            first_pt = product_types[0] if product_types else {}
            return {
                "brand": first_summary.get("brand") or first_summary.get("manufacturer"),
                "category": first_pt.get("productType")
                or first_summary.get("websiteDisplayGroupName"),
                "browse_classification": (
                    first_summary.get("browseClassification") or {}
                ).get("displayName"),
            }
        except (AmazonPermissionError, AmazonSPAPIError) as exc:
            logger.debug("Catalog enrichment skipped for ASIN %s: %s", asin, exc)
            return {}

    @staticmethod
    def _normalize_listing_status(raw_status: Optional[str], qty_raw: Any) -> str:
        status = str(raw_status or "").strip().upper()
        if status in {"ACTIVE", "INACTIVE", "INCOMPLETE", "SUPPRESSED"}:
            return status
        if status == "BUYABLE":
            return "ACTIVE"
        if qty_raw is not None and str(qty_raw).strip() == "0":
            return "INACTIVE"
        return "ACTIVE" if not status else status

    def sync_listings(
        self,
        enrich_catalog: bool = False,
        trigger_source: str = "MANUAL_API",
        triggered_by: str = "system",
        max_polls: int = 12,
        poll_interval_seconds: float = 5.0,
    ) -> ListingsSyncSummary:
        """Fetch merchant listings report, update LISTINGS, and queue unmapped SKUs in SKU_MASTER."""
        started_at = utc_now_iso()
        sync_log_id = f"sync_listings_{uuid.uuid4().hex[:12]}"
        checkpoint_before = self.storage.get_sync_checkpoint("listings")

        try:
            parsed = self.reports_engine.run_report_pipeline(
                report_type="GET_MERCHANT_LISTINGS_ALL_DATA",
                max_polls=max_polls,
                poll_interval_seconds=poll_interval_seconds,
            )
            sync_ts = utc_now_iso()
            today_ist = utc_to_ist_date(sync_ts)

            existing_sku_rows = self.storage.get_records(
                "SKU_MASTER", filters={"channel": "AMAZON_IN"}
            )
            existing_by_sku = {
                str(r.get("channel_sku") or "").strip(): r for r in existing_sku_rows
            }

            listings_records: List[Dict[str, Any]] = []
            sku_master_inserts: List[Dict[str, Any]] = []
            unmapped_alerts: List[Dict[str, Any]] = []
            catalog_cache: Dict[str, Dict[str, Any]] = {}

            for row in parsed.rows:
                seller_sku = str(row.get("seller-sku") or row.get("sku") or "").strip()
                if not seller_sku:
                    continue

                asin = str(row.get("asin1") or row.get("asin") or "").strip() or None
                title = str(row.get("item-name") or row.get("product-name") or seller_sku).strip()
                fulfil_raw = str(row.get("fulfillment-channel") or "").strip().upper()
                fulfilment = "AFN" if fulfil_raw in {"AMAZON_IN", "AMAZON", "AFN", "DEFAULT"} and "AMAZON" in fulfil_raw else "MFN"
                if fulfil_raw == "AFN":
                    fulfilment = "AFN"
                elif fulfil_raw == "DEFAULT":
                    fulfilment = "MFN"

                price_val = safe_float(row.get("price"), 0.0) if row.get("price") not in (None, "") else None
                status = self._normalize_listing_status(row.get("status"), row.get("quantity"))

                cat_meta: Dict[str, Any] = {}
                if enrich_catalog and asin:
                    if asin not in catalog_cache:
                        catalog_cache[asin] = self._enrich_catalog_attributes(asin)
                    cat_meta = catalog_cache[asin]

                brand = row.get("brand") or cat_meta.get("brand")
                category = row.get("product-type") or cat_meta.get("category")
                open_date_raw = str(row.get("open-date") or "").strip()
                open_date = open_date_raw[:10] if len(open_date_raw) >= 10 else None

                attributes = {
                    "listing_id": row.get("listing-id"),
                    "mfn_quantity": row.get("quantity"),
                    "browse_classification": cat_meta.get("browse_classification"),
                }

                listings_records.append(
                    {
                        "seller_sku": seller_sku,
                        "asin": asin,
                        "product_title": title,
                        "listing_status": status,
                        "brand": brand,
                        "category": category,
                        "fulfilment_channel": fulfilment,
                        "listed_price_inr": price_val,
                        "open_date": open_date,
                        "item_condition": row.get("item-condition") or "New",
                        "attributes_json": json.dumps(attributes, separators=(",", ":")),
                        "source_updated_at": sync_ts,
                        "last_updated_at": sync_ts,
                    }
                )

                # Never merge products solely by title similarity; unmatched SKUs enter Exception Queue.
                if seller_sku not in existing_by_sku:
                    sku_master_inserts.append(
                        {
                            "master_record_id": f"SKU_AMAZON_IN_{seller_sku}",
                            "internal_hicks_sku": None,
                            "channel": "AMAZON_IN",
                            "channel_sku": seller_sku,
                            "asin": asin,
                            "product_name": title,
                            "category": category,
                            "brand": brand or "HICKS",
                            "landed_cost_inr": None,
                            "packaging_cost_inr": None,
                            "other_unit_cost_inr": None,
                            "cost_source": "UNSET",
                            "product_status": "ACTIVE" if status == "ACTIVE" else "INACTIVE",
                            "mapping_status": "UNMAPPED",
                            "channel_mappings_json": json.dumps(
                                {"amazon_in": {"seller_sku": seller_sku, "asin": asin}},
                                separators=(",", ":"),
                            ),
                            "source_updated_at": sync_ts,
                            "last_updated_at": sync_ts,
                        }
                    )
                    unmapped_alerts.append(
                        {
                            "alert_id": f"UNMAPPED_SKU__{seller_sku}__{today_ist}",
                            "alert_type": "UNMAPPED_SKU",
                            "severity": "MEDIUM",
                            "entity_type": "SKU",
                            "entity_id": seller_sku,
                            "title": f"Unmapped Amazon SKU in Exception Queue: {seller_sku}",
                            "description": (
                                f"Seller SKU '{seller_sku}' (ASIN: {asin or 'N/A'}) is not mapped "
                                "to an internal_hicks_sku in SKU_MASTER. Assign manually in Admin."
                            ),
                            "status": "OPEN",
                            "metric_value": asin or "N/A",
                            "threshold_value": "MAPPED",
                            "source_updated_at": sync_ts,
                            "last_updated_at": sync_ts,
                        }
                    )

            listings_res = self.storage.upsert_records("LISTINGS", listings_records)
            sku_res = self.storage.insert_records("SKU_MASTER", sku_master_inserts)
            alerts_res = self.storage.upsert_records("ALERTS", unmapped_alerts)
            self.reports_engine.mark_report_written(parsed.report_job_uid, len(listings_records))

            self.storage.update_sync_checkpoint("listings", sync_ts, updated_by=triggered_by)
            write_sync_log(
                storage=self.storage,
                sync_log_id=sync_log_id,
                job_name="listings_sync",
                trigger_source=trigger_source,
                triggered_by=triggered_by,
                started_at=started_at,
                status="SUCCESS",
                records_fetched=len(listings_records),
                records_inserted=listings_res.inserted_count + sku_res.inserted_count,
                records_updated=listings_res.updated_count,
                checkpoint_before=checkpoint_before,
                checkpoint_after=sync_ts,
            )

            return ListingsSyncSummary(
                sync_log_id=sync_log_id,
                listings_fetched=len(listings_records),
                listings_inserted=listings_res.inserted_count,
                listings_updated=listings_res.updated_count,
                new_unmapped_skus=sku_res.inserted_count,
                alerts_created=alerts_res.inserted_count + alerts_res.updated_count,
            )
        except Exception as exc:
            write_sync_log(
                storage=self.storage,
                sync_log_id=sync_log_id,
                job_name="listings_sync",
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
