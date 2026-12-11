"""Python/Pandas Daily Sales aggregation engine writing clean DAILY_SALES rows."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import pandas as pd

from app.services.time_utils import utc_now_iso
from app.storage.interface import StorageAdapter, UpsertResult


class DailySalesAggregator:
    """Aggregates ORDER_ITEMS + REFUNDS + optional Sales & Traffic into DAILY_SALES."""

    def __init__(self, storage: StorageAdapter) -> None:
        self.storage = storage

    def rebuild_daily_sales(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        traffic_by_date_asin: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> UpsertResult:
        """Recompute SKU-by-day sales metrics in Python and batch-upsert DAILY_SALES."""
        items = self.storage.get_analytics_data(
            "ORDER_ITEMS", start_date=start_date, end_date=end_date
        )
        refunds = self.storage.get_analytics_data(
            "REFUNDS", start_date=start_date, end_date=end_date
        )
        sku_master = self.storage.get_records("SKU_MASTER", filters={"channel": "AMAZON_IN"})

        sku_meta: Dict[str, Dict[str, Optional[str]]] = {}
        for row in sku_master:
            ch_sku = str(row.get("channel_sku") or "").strip()
            if ch_sku:
                sku_meta[ch_sku] = {
                    "internal_hicks_sku": row.get("internal_hicks_sku"),
                    "category": row.get("category"),
                    "asin": row.get("asin"),
                }

        if not items and not refunds:
            return UpsertResult(collection="DAILY_SALES", inserted_count=0, updated_count=0)

        now_ts = utc_now_iso()
        agg_map: Dict[tuple[str, str], Dict[str, Any]] = {}

        if items:
            df = pd.DataFrame(items)
            df["quantity_ordered"] = pd.to_numeric(df.get("quantity_ordered"), errors="coerce").fillna(0).astype(int)
            df["quantity_shipped"] = pd.to_numeric(df.get("quantity_shipped"), errors="coerce").fillna(0).astype(int)
            df["item_price_amount"] = pd.to_numeric(df.get("item_price_amount"), errors="coerce").fillna(0.0)
            df["promotion_discount_amount"] = pd.to_numeric(
                df.get("promotion_discount_amount"), errors="coerce"
            ).fillna(0.0)

            for (date_ist, seller_sku), grp in df.groupby(["purchase_date_ist", "seller_sku"], dropna=False):
                date_str = str(date_ist)
                sku_str = str(seller_sku or "UNKNOWN")

                non_canceled = grp[grp["order_status"] != "Canceled"]
                canceled = grp[grp["order_status"] == "Canceled"]
                shipped = grp[grp["order_status"].isin(["Shipped", "PartiallyShipped"])]

                ordered_units = int(non_canceled["quantity_ordered"].sum())
                shipped_units = int(grp["quantity_shipped"].sum())
                cancelled_units = int(canceled["quantity_ordered"].sum())
                order_count = int(non_canceled["amazon_order_id"].nunique())
                ordered_sales = round(float(non_canceled["item_price_amount"].sum()), 2)
                shipped_sales = round(float(shipped["item_price_amount"].sum()), 2)
                discounts = round(float(non_canceled["promotion_discount_amount"].sum()), 2)

                asin_vals = grp["asin"].dropna().astype(str).tolist()
                asin = asin_vals[0] if asin_vals else sku_meta.get(sku_str, {}).get("asin")
                meta = sku_meta.get(sku_str, {})
                latest_src = str(grp["source_updated_at"].max() or now_ts)

                agg_map[(date_str, sku_str)] = {
                    "daily_sales_uid": f"{date_str}__{sku_str}",
                    "date_ist": date_str,
                    "seller_sku": sku_str,
                    "asin": asin,
                    "internal_hicks_sku": meta.get("internal_hicks_sku")
                    or (grp["internal_hicks_sku"].dropna().iloc[0] if not grp["internal_hicks_sku"].dropna().empty else None),
                    "category": meta.get("category"),
                    "ordered_units": ordered_units,
                    "shipped_units": shipped_units,
                    "cancelled_units": cancelled_units,
                    "order_count": order_count,
                    "ordered_product_sales_inr": ordered_sales,
                    "shipped_product_sales_inr": shipped_sales,
                    "discount_amount_inr": discounts,
                    "refund_units": 0,
                    "refund_amount_inr": 0.0,
                    "asp_inr": round(ordered_sales / ordered_units, 2) if ordered_units > 0 else 0.0,
                    "sessions": None,
                    "page_views": None,
                    "unit_session_pct": None,
                    "data_source": "ORDERS_AGG",
                    "source_updated_at": latest_src,
                    "last_updated_at": now_ts,
                }

        if refunds:
            rdf = pd.DataFrame(refunds)
            rdf["refund_quantity"] = pd.to_numeric(rdf.get("refund_quantity"), errors="coerce").fillna(0).astype(int)
            rdf["principal_refund_inr"] = pd.to_numeric(
                rdf.get("principal_refund_inr"), errors="coerce"
            ).fillna(0.0)

            for (date_ist, seller_sku), grp in rdf.groupby(["posted_date_ist", "seller_sku"], dropna=False):
                date_str = str(date_ist)
                sku_str = str(seller_sku or "UNKNOWN")
                key = (date_str, sku_str)
                ref_units = int(grp["refund_quantity"].sum())
                ref_amt = round(float(grp["principal_refund_inr"].sum()), 2)

                if key not in agg_map:
                    meta = sku_meta.get(sku_str, {})
                    agg_map[key] = {
                        "daily_sales_uid": f"{date_str}__{sku_str}",
                        "date_ist": date_str,
                        "seller_sku": sku_str,
                        "asin": meta.get("asin"),
                        "internal_hicks_sku": meta.get("internal_hicks_sku"),
                        "category": meta.get("category"),
                        "ordered_units": 0,
                        "shipped_units": 0,
                        "cancelled_units": 0,
                        "order_count": 0,
                        "ordered_product_sales_inr": 0.0,
                        "shipped_product_sales_inr": 0.0,
                        "discount_amount_inr": 0.0,
                        "refund_units": ref_units,
                        "refund_amount_inr": ref_amt,
                        "asp_inr": 0.0,
                        "sessions": None,
                        "page_views": None,
                        "unit_session_pct": None,
                        "data_source": "ORDERS_AGG",
                        "source_updated_at": str(grp["source_updated_at"].max() or now_ts),
                        "last_updated_at": now_ts,
                    }
                else:
                    agg_map[key]["refund_units"] = ref_units
                    agg_map[key]["refund_amount_inr"] = ref_amt

        if traffic_by_date_asin:
            for rec in agg_map.values():
                t_key = f"{rec['date_ist']}__{rec.get('asin') or ''}"
                t_data = traffic_by_date_asin.get(t_key)
                if t_data:
                    sessions = int(t_data.get("sessions") or 0)
                    rec["sessions"] = sessions
                    rec["page_views"] = int(t_data.get("page_views") or 0)
                    rec["unit_session_pct"] = (
                        round((rec["ordered_units"] / sessions) * 100.0, 2)
                        if sessions > 0
                        else 0.0
                    )
                    rec["data_source"] = "MERGED"

        rows_to_write = sorted(agg_map.values(), key=lambda r: (r["date_ist"], r["seller_sku"]))
        return self.storage.upsert_records("DAILY_SALES", rows_to_write)
