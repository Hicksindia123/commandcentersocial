"""Orders & Order Items incremental synchronization service (Orders API + Reports)."""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Dict, List, Optional, Tuple

from app.integrations.amazon.client import AmazonSPAPIClient
from app.integrations.amazon.reports import AmazonReportsEngine
from app.services.sync_helpers import load_sku_mapping, safe_float, safe_int, write_sync_log
from app.services.time_utils import parse_iso_utc, to_utc_iso, utc_now, utc_now_iso, utc_to_ist_date
from app.storage.interface import StorageAdapter

logger = logging.getLogger("hicks_command_centre.services.orders")

ORDERS_CHECKPOINT_STREAM = "orders_api"
OVERLAP_LOOKBACK_MINUTES = 15

# PII keys that must never be persisted inside raw_json
_PII_KEYS = {
    "BuyerEmail",
    "BuyerName",
    "BuyerTaxInfo",
    "Name",
    "AddressLine1",
    "AddressLine2",
    "AddressLine3",
    "Phone",
    "PostalCode",
}


def _strip_pii(obj: Any) -> Any:
    """Recursively remove buyer PII fields before storing sanitized JSON."""
    if isinstance(obj, dict):
        return {k: _strip_pii(v) for k, v in obj.items() if k not in _PII_KEYS}
    if isinstance(obj, list):
        return [_strip_pii(item) for item in obj]
    return obj


@dataclass(frozen=True)
class OrdersSyncSummary:
    """Execution summary for an orders sync run."""

    sync_log_id: str
    mode: str
    orders_fetched: int
    orders_inserted: int
    orders_updated: int
    items_inserted: int
    items_updated: int
    checkpoint_after: Optional[str]


class OrdersSyncService:
    """Synchronizes Amazon Orders & Order Items into Google Sheets via StorageAdapter."""

    def __init__(
        self,
        sp_client: AmazonSPAPIClient,
        storage: StorageAdapter,
        reports_engine: Optional[AmazonReportsEngine] = None,
    ) -> None:
        self.sp_client = sp_client
        self.storage = storage
        self.reports_engine = reports_engine or AmazonReportsEngine(sp_client, storage)

    def _load_sku_mapping(self) -> Dict[str, str]:
        """Map exact Amazon Seller SKU -> internal_hicks_sku (never guesses by name)."""
        return load_sku_mapping(self.storage, channel="AMAZON_IN")

    def _write_sync_log(
        self,
        sync_log_id: str,
        job_name: str,
        trigger_source: str,
        triggered_by: str,
        started_at: str,
        status: str,
        records_fetched: int,
        records_inserted: int,
        records_updated: int,
        checkpoint_before: Optional[str],
        checkpoint_after: Optional[str],
        error_message: Optional[str] = None,
    ) -> None:
        write_sync_log(
            storage=self.storage,
            sync_log_id=sync_log_id,
            job_name=job_name,
            trigger_source=trigger_source,
            triggered_by=triggered_by,
            started_at=started_at,
            status=status,
            records_fetched=records_fetched,
            records_inserted=records_inserted,
            records_updated=records_updated,
            checkpoint_before=checkpoint_before,
            checkpoint_after=checkpoint_after,
            error_message=error_message,
        )

    def _transform_api_order(self, raw_order: Dict[str, Any], sync_ts: str) -> Dict[str, Any]:
        purchase_utc = str(raw_order.get("PurchaseDate") or sync_ts)
        last_upd_utc = str(raw_order.get("LastUpdateDate") or purchase_utc)
        order_total = raw_order.get("OrderTotal") or {}
        ship_addr = raw_order.get("ShippingAddress") or {}

        return {
            "amazon_order_id": str(raw_order["AmazonOrderId"]),
            "marketplace_id": str(raw_order.get("MarketplaceId") or self.sp_client.marketplace_id),
            "purchase_date_utc": to_utc_iso(parse_iso_utc(purchase_utc)),
            "purchase_date_ist": utc_to_ist_date(purchase_utc),
            "last_update_date_utc": to_utc_iso(parse_iso_utc(last_upd_utc)),
            "order_status": str(raw_order.get("OrderStatus") or "Pending"),
            "fulfilment_channel": str(raw_order.get("FulfillmentChannel") or "MFN"),
            "sales_channel": raw_order.get("SalesChannel"),
            "order_total_amount": safe_float(order_total.get("Amount"), 0.0),
            "currency": str(order_total.get("CurrencyCode") or "INR"),
            "number_of_items_shipped": safe_int(raw_order.get("NumberOfItemsShipped"), 0),
            "number_of_items_unshipped": safe_int(raw_order.get("NumberOfItemsUnshipped"), 0),
            "is_prime": bool(raw_order.get("IsPrime", False)),
            "is_business_order": bool(raw_order.get("IsBusinessOrder", False)),
            "ship_state": ship_addr.get("StateOrRegion"),
            "ship_city": ship_addr.get("City"),
            "cancellation_reason": raw_order.get("CancelReason"),
            "raw_json": json.dumps(_strip_pii(raw_order), separators=(",", ":")),
            "source_updated_at": to_utc_iso(parse_iso_utc(last_upd_utc)),
            "last_updated_at": sync_ts,
        }

    def _transform_api_order_item(
        self,
        order_record: Dict[str, Any],
        raw_item: Dict[str, Any],
        sku_map: Dict[str, str],
        sync_ts: str,
    ) -> Dict[str, Any]:
        order_id = order_record["amazon_order_id"]
        order_item_id = str(raw_item["OrderItemId"])
        seller_sku = str(raw_item.get("SellerSKU") or "")
        item_price = raw_item.get("ItemPrice") or {}
        item_tax = raw_item.get("ItemTax") or {}
        ship_price = raw_item.get("ShippingPrice") or {}
        promo_disc = raw_item.get("PromotionDiscount") or {}

        return {
            "order_item_uid": f"{order_id}__{order_item_id}",
            "amazon_order_id": order_id,
            "order_item_id": order_item_id,
            "purchase_date_ist": order_record["purchase_date_ist"],
            "order_status": order_record["order_status"],
            "seller_sku": seller_sku,
            "asin": raw_item.get("ASIN"),
            "internal_hicks_sku": sku_map.get(seller_sku),
            "product_title": raw_item.get("Title"),
            "quantity_ordered": safe_int(raw_item.get("QuantityOrdered"), 0),
            "quantity_shipped": safe_int(raw_item.get("QuantityShipped"), 0),
            "item_price_amount": safe_float(item_price.get("Amount"), 0.0),
            "item_tax_amount": safe_float(item_tax.get("Amount"), 0.0),
            "shipping_price_amount": safe_float(ship_price.get("Amount"), 0.0),
            "promotion_discount_amount": safe_float(promo_disc.get("Amount"), 0.0),
            "currency": str(item_price.get("CurrencyCode") or order_record["currency"] or "INR"),
            "raw_json": json.dumps(_strip_pii(raw_item), separators=(",", ":")),
            "source_updated_at": order_record["source_updated_at"],
            "last_updated_at": sync_ts,
        }

    def sync_orders_incremental(
        self,
        default_lookback_days: int = 30,
        trigger_source: str = "MANUAL_API",
        triggered_by: str = "system",
        fetch_items: bool = True,
    ) -> OrdersSyncSummary:
        """Fetch updated orders since last checkpoint (with 15m overlap) and persist in batches."""
        started_at = utc_now_iso()
        sync_log_id = f"sync_orders_{uuid.uuid4().hex[:12]}"
        checkpoint_before = self.storage.get_sync_checkpoint(ORDERS_CHECKPOINT_STREAM)

        if checkpoint_before:
            since_dt = parse_iso_utc(checkpoint_before) - timedelta(minutes=OVERLAP_LOOKBACK_MINUTES)
        else:
            since_dt = utc_now() - timedelta(days=default_lookback_days)

        # Amazon Orders API requires LastUpdatedBefore to be at least ~2 minutes in the past
        now_upper = utc_now() - timedelta(minutes=2)
        if since_dt >= now_upper:
            since_dt = now_upper - timedelta(minutes=OVERLAP_LOOKBACK_MINUTES)

        last_updated_after = to_utc_iso(since_dt)
        last_updated_before = to_utc_iso(now_upper)

        try:
            sku_map = self._load_sku_mapping()
            order_records: List[Dict[str, Any]] = []
            item_records: List[Dict[str, Any]] = []
            max_source_ts: Optional[str] = checkpoint_before
            sync_ts = utc_now_iso()

            for page in self.sp_client.paginate(
                "GET",
                "/orders/v0/orders",
                params={
                    "MarketplaceIds": self.sp_client.marketplace_id,
                    "LastUpdatedAfter": last_updated_after,
                    "LastUpdatedBefore": last_updated_before,
                    "MaxResultsPerPage": 100,
                },
                rate_key="GET:/orders/v0/orders",
            ):
                raw_orders = (page.get("payload") or {}).get("Orders", []) or []
                for raw_order in raw_orders:
                    order_rec = self._transform_api_order(raw_order, sync_ts)
                    order_records.append(order_rec)
                    if not max_source_ts or order_rec["source_updated_at"] > max_source_ts:
                        max_source_ts = order_rec["source_updated_at"]

                    if fetch_items:
                        order_id = order_rec["amazon_order_id"]
                        for item_page in self.sp_client.paginate(
                            "GET",
                            f"/orders/v0/orders/{order_id}/orderItems",
                            rate_key="GET:/orders/v0/orders/{id}/orderItems",
                        ):
                            raw_items = (item_page.get("payload") or {}).get("OrderItems", []) or []
                            for raw_item in raw_items:
                                item_records.append(
                                    self._transform_api_order_item(
                                        order_rec, raw_item, sku_map, sync_ts
                                    )
                                )

            orders_res = self.storage.upsert_records("ORDERS", order_records)
            items_res = self.storage.upsert_records("ORDER_ITEMS", item_records)

            checkpoint_after = max_source_ts or last_updated_before
            self.storage.update_sync_checkpoint(
                ORDERS_CHECKPOINT_STREAM, checkpoint_after, updated_by=triggered_by
            )
            self._write_sync_log(
                sync_log_id=sync_log_id,
                job_name="orders_sync_api",
                trigger_source=trigger_source,
                triggered_by=triggered_by,
                started_at=started_at,
                status="SUCCESS",
                records_fetched=len(order_records),
                records_inserted=orders_res.inserted_count + items_res.inserted_count,
                records_updated=orders_res.updated_count + items_res.updated_count,
                checkpoint_before=checkpoint_before,
                checkpoint_after=checkpoint_after,
            )

            return OrdersSyncSummary(
                sync_log_id=sync_log_id,
                mode="ORDERS_API",
                orders_fetched=len(order_records),
                orders_inserted=orders_res.inserted_count,
                orders_updated=orders_res.updated_count,
                items_inserted=items_res.inserted_count,
                items_updated=items_res.updated_count,
                checkpoint_after=checkpoint_after,
            )
        except Exception as exc:
            self._write_sync_log(
                sync_log_id=sync_log_id,
                job_name="orders_sync_api",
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

    def sync_orders_from_report(
        self,
        data_start_time: str,
        data_end_time: str,
        trigger_source: str = "MANUAL_API",
        triggered_by: str = "system",
        max_polls: int = 12,
        poll_interval_seconds: float = 5.0,
    ) -> OrdersSyncSummary:
        """Backfill/reconcile ORDERS and ORDER_ITEMS using flat-file orders report."""
        started_at = utc_now_iso()
        sync_log_id = f"sync_orders_rpt_{uuid.uuid4().hex[:12]}"
        checkpoint_before = self.storage.get_sync_checkpoint("orders_report")

        try:
            parsed = self.reports_engine.run_report_pipeline(
                report_type="GET_FLAT_FILE_ALL_ORDERS_DATA_BY_ORDER_DATE_GENERAL",
                data_start_time=data_start_time,
                data_end_time=data_end_time,
                max_polls=max_polls,
                poll_interval_seconds=poll_interval_seconds,
            )
            sku_map = self._load_sku_mapping()
            sync_ts = utc_now_iso()

            orders_by_id: Dict[str, Dict[str, Any]] = {}
            order_items: List[Dict[str, Any]] = []
            max_source_ts: Optional[str] = checkpoint_before

            for idx, row in enumerate(parsed.rows):
                order_id = str(row.get("amazon-order-id") or "").strip()
                if not order_id:
                    continue

                purchase_ts = str(row.get("purchase-date") or sync_ts)
                last_upd_ts = str(row.get("last-updated-date") or purchase_ts)
                purchase_utc = to_utc_iso(parse_iso_utc(purchase_ts))
                purchase_ist = utc_to_ist_date(purchase_ts)
                source_upd_utc = to_utc_iso(parse_iso_utc(last_upd_ts))
                order_status = str(row.get("order-status") or "Pending")
                fulfilment = str(row.get("fulfillment-channel") or "MFN")
                qty = safe_int(row.get("quantity"), 0)
                item_price = safe_float(row.get("item-price"), 0.0)
                item_tax = safe_float(row.get("item-tax"), 0.0)
                ship_price = safe_float(row.get("shipping-price"), 0.0)
                promo_disc = abs(safe_float(row.get("item-promotion-discount"), 0.0))
                currency = str(row.get("currency") or "INR")
                seller_sku = str(row.get("sku") or "").strip()
                asin = str(row.get("asin") or "").strip() or None

                if not max_source_ts or source_upd_utc > max_source_ts:
                    max_source_ts = source_upd_utc

                if order_id not in orders_by_id:
                    orders_by_id[order_id] = {
                        "amazon_order_id": order_id,
                        "marketplace_id": self.sp_client.marketplace_id,
                        "purchase_date_utc": purchase_utc,
                        "purchase_date_ist": purchase_ist,
                        "last_update_date_utc": source_upd_utc,
                        "order_status": order_status,
                        "fulfilment_channel": "AFN" if fulfilment.upper() in {"AMAZON", "AFN"} else "MFN",
                        "sales_channel": row.get("sales-channel") or "Amazon.in",
                        "order_total_amount": 0.0,
                        "currency": currency,
                        "number_of_items_shipped": 0,
                        "number_of_items_unshipped": 0,
                        "is_prime": False,
                        "is_business_order": str(row.get("is-business-order", "")).lower() == "true",
                        "ship_state": row.get("ship-state"),
                        "ship_city": row.get("ship-city"),
                        "cancellation_reason": None,
                        "raw_json": None,
                        "source_updated_at": source_upd_utc,
                        "last_updated_at": sync_ts,
                    }

                hdr = orders_by_id[order_id]
                hdr["order_total_amount"] = round(
                    float(hdr["order_total_amount"]) + item_price + item_tax + ship_price - promo_disc,
                    2,
                )
                if order_status == "Shipped":
                    hdr["number_of_items_shipped"] += qty
                elif order_status != "Canceled":
                    hdr["number_of_items_unshipped"] += qty

                item_id = str(row.get("order-item-id") or f"{seller_sku}_{idx}")
                order_items.append(
                    {
                        "order_item_uid": f"{order_id}__{item_id}",
                        "amazon_order_id": order_id,
                        "order_item_id": item_id,
                        "purchase_date_ist": purchase_ist,
                        "order_status": order_status,
                        "seller_sku": seller_sku,
                        "asin": asin,
                        "internal_hicks_sku": sku_map.get(seller_sku),
                        "product_title": row.get("product-name"),
                        "quantity_ordered": qty,
                        "quantity_shipped": qty if order_status == "Shipped" else 0,
                        "item_price_amount": item_price,
                        "item_tax_amount": item_tax,
                        "shipping_price_amount": ship_price,
                        "promotion_discount_amount": promo_disc,
                        "currency": currency,
                        "raw_json": None,
                        "source_updated_at": source_upd_utc,
                        "last_updated_at": sync_ts,
                    }
                )

            order_list = list(orders_by_id.values())
            orders_res = self.storage.upsert_records("ORDERS", order_list)
            items_res = self.storage.upsert_records("ORDER_ITEMS", order_items)
            self.reports_engine.mark_report_written(
                parsed.report_job_uid, len(order_list) + len(order_items)
            )

            checkpoint_after = max_source_ts or data_end_time
            self.storage.update_sync_checkpoint(
                "orders_report", checkpoint_after, updated_by=triggered_by
            )
            self._write_sync_log(
                sync_log_id=sync_log_id,
                job_name="orders_sync_report",
                trigger_source=trigger_source,
                triggered_by=triggered_by,
                started_at=started_at,
                status="SUCCESS",
                records_fetched=len(parsed.rows),
                records_inserted=orders_res.inserted_count + items_res.inserted_count,
                records_updated=orders_res.updated_count + items_res.updated_count,
                checkpoint_before=checkpoint_before,
                checkpoint_after=checkpoint_after,
            )

            return OrdersSyncSummary(
                sync_log_id=sync_log_id,
                mode="ORDERS_REPORT",
                orders_fetched=len(order_list),
                orders_inserted=orders_res.inserted_count,
                orders_updated=orders_res.updated_count,
                items_inserted=items_res.inserted_count,
                items_updated=items_res.updated_count,
                checkpoint_after=checkpoint_after,
            )
        except Exception as exc:
            self._write_sync_log(
                sync_log_id=sync_log_id,
                job_name="orders_sync_report",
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
