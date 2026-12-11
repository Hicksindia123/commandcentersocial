"""Management Analytics Engines for Modules 1-8 (Python / Pandas / NumPy)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import pandas as pd

from app.analytics.date_ranges import DateWindow
from app.analytics.profitability_engine import ProfitabilityEngine, _load_profitability_assumptions
from app.integrations.amazon_ads import AmazonAdsClient
from app.services.sync_helpers import safe_float, safe_int
from app.storage.interface import StorageAdapter


def _pct_growth(current: float, previous: float) -> Optional[float]:
    if previous <= 0:
        return None if current == 0 else 100.0
    return round(((current - previous) / previous) * 100.0, 2)


class AnalyticsEngine:
    """Computes management analytics across Overview, Sales, Products, Inventory, Returns, Settlements & Ads."""

    def __init__(self, storage: StorageAdapter) -> None:
        self.storage = storage
        self.profitability = ProfitabilityEngine(storage)
        self.ads_client = AmazonAdsClient()

    def _get_freshness(self) -> Dict[str, Any]:
        logs = self.storage.get_records("SYNC_LOGS")
        success_logs = [l for l in logs if l.get("status") == "SUCCESS"]
        latest_by_job: Dict[str, str] = {}
        last_overall: Optional[str] = None
        for log in success_logs:
            job = str(log.get("job_name") or "")
            finished = str(log.get("finished_at_utc") or log.get("started_at_utc") or "")
            if job and finished and finished > latest_by_job.get(job, ""):
                latest_by_job[job] = finished
            if finished and (not last_overall or finished > last_overall):
                last_overall = finished

        failed_recent = [l for l in logs if l.get("status") == "FAILED"][-5:]
        return {
            "last_successful_sync_utc": last_overall,
            "by_job": latest_by_job,
            "recent_failures_count": len(failed_recent),
        }

    def get_executive_overview(self, window: DateWindow) -> Dict[str, Any]:
        """Module 1: Executive Overview KPIs, trends, winners/losers, and data freshness."""
        sales_curr = self.storage.get_analytics_data(
            "DAILY_SALES", start_date=window.start_date, end_date=window.end_date
        )
        sales_prev = self.storage.get_analytics_data(
            "DAILY_SALES", start_date=window.prev_start_date, end_date=window.prev_end_date
        )
        returns_curr = self.storage.get_analytics_data(
            "RETURNS", start_date=window.start_date, end_date=window.end_date
        )
        settlements_all = self.storage.get_records("SETTLEMENTS")
        ad_rows = self.storage.get_analytics_data(
            "ADVERTISING", start_date=window.start_date, end_date=window.end_date
        )
        prof = self.profitability.compute_profitability(window)

        def _sum_sales(rows: List[Dict[str, Any]]) -> Dict[str, float]:
            ordered_sales = sum(safe_float(r.get("ordered_product_sales_inr"), 0.0) for r in rows)
            units = sum(safe_int(r.get("ordered_units"), 0) for r in rows)
            orders = sum(safe_int(r.get("order_count"), 0) for r in rows)
            return {
                "ordered_sales": round(ordered_sales, 2),
                "units": units,
                "orders": orders,
            }

        curr_totals = _sum_sales(sales_curr)
        prev_totals = _sum_sales(sales_prev)
        total_returns = sum(safe_int(r.get("quantity"), 0) for r in returns_curr)
        return_rate = (
            round((total_returns / curr_totals["units"]) * 100.0, 2)
            if curr_totals["units"] > 0
            else 0.0
        )
        aov = (
            round(curr_totals["ordered_sales"] / curr_totals["orders"], 2)
            if curr_totals["orders"] > 0
            else 0.0
        )

        # Net settlements whose end date or deposit date falls in window
        net_settlement = 0.0
        for st in settlements_all:
            end_d = str(st.get("settlement_end_date_utc") or "")[:10]
            if window.start_date <= end_d <= window.end_date:
                net_settlement += safe_float(st.get("net_settlement_amount_inr"), 0.0)

        ads_connected = self.ads_client.is_connected or bool(ad_rows)
        ad_spend = (
            round(sum(safe_float(a.get("spend_inr"), 0.0) for a in ad_rows), 2)
            if ads_connected
            else None
        )

        # Daily trends
        trend_map: Dict[str, Dict[str, Any]] = {}
        for r in sales_curr:
            d = str(r.get("date_ist") or "")
            if not d:
                continue
            pt = trend_map.setdefault(
                d, {"date_ist": d, "ordered_sales_inr": 0.0, "units_ordered": 0, "order_count": 0}
            )
            pt["ordered_sales_inr"] = round(
                pt["ordered_sales_inr"] + safe_float(r.get("ordered_product_sales_inr"), 0.0), 2
            )
            pt["units_ordered"] += safe_int(r.get("ordered_units"), 0)
            pt["order_count"] += safe_int(r.get("order_count"), 0)

        products = self.get_product_intelligence(window)["items"]
        best_products = sorted(products, key=lambda x: x["ordered_sales_inr"], reverse=True)[:5]
        poor_products = sorted(products, key=lambda x: x["performance_score"])[:5]

        return {
            "window": {
                "preset": window.preset,
                "start_date": window.start_date,
                "end_date": window.end_date,
                "prev_start_date": window.prev_start_date,
                "prev_end_date": window.prev_end_date,
            },
            "kpis": {
                "total_ordered_sales_inr": curr_totals["ordered_sales"],
                "sales_growth_pct": _pct_growth(
                    curr_totals["ordered_sales"], prev_totals["ordered_sales"]
                ),
                "units_ordered": curr_totals["units"],
                "units_growth_pct": _pct_growth(curr_totals["units"], prev_totals["units"]),
                "order_count": curr_totals["orders"],
                "aov_inr": aov,
                "total_returns": total_returns,
                "return_rate_pct": return_rate,
                "net_settlement_inr": round(net_settlement, 2),
                "estimated_contribution_profit_inr": prof["summary"]["estimated_contribution_inr"],
                "estimated_contribution_is_estimated": True,
                "advertising_spend_inr": ad_spend,
                "ads_connected": ads_connected,
            },
            "trends": sorted(trend_map.values(), key=lambda x: x["date_ist"]),
            "best_performing_products": best_products,
            "poor_performing_products": poor_products,
            "freshness": self._get_freshness(),
        }

    def get_sales_intelligence(
        self, window: DateWindow, granularity: str = "daily"
    ) -> Dict[str, Any]:
        """Module 2: Daily/Weekly/Monthly/Yearly, SKU, ASIN, Category sales & growth."""
        curr = self.storage.get_analytics_data(
            "DAILY_SALES", start_date=window.start_date, end_date=window.end_date
        )
        prev = self.storage.get_analytics_data(
            "DAILY_SALES", start_date=window.prev_start_date, end_date=window.prev_end_date
        )

        if not curr:
            return {
                "window": {"start_date": window.start_date, "end_date": window.end_date},
                "granularity": granularity,
                "series": [],
                "by_sku": [],
                "by_asin": [],
                "by_category": [],
            }

        df = pd.DataFrame(curr)
        df["ordered_units"] = pd.to_numeric(df["ordered_units"], errors="coerce").fillna(0).astype(int)
        df["ordered_product_sales_inr"] = pd.to_numeric(
            df["ordered_product_sales_inr"], errors="coerce"
        ).fillna(0.0)
        df["order_count"] = pd.to_numeric(df["order_count"], errors="coerce").fillna(0).astype(int)
        df["dt"] = pd.to_datetime(df["date_ist"])

        gran = granularity.lower()
        if gran == "weekly":
            df["period"] = df["dt"].dt.to_period("W").apply(lambda p: str(p.start_time.date()))
        elif gran == "monthly":
            df["period"] = df["dt"].dt.strftime("%Y-%m")
        elif gran == "yearly":
            df["period"] = df["dt"].dt.strftime("%Y")
        else:
            df["period"] = df["date_ist"]

        series_df = (
            df.groupby("period", as_index=False)
            .agg(
                ordered_sales_inr=("ordered_product_sales_inr", "sum"),
                units_ordered=("ordered_units", "sum"),
                order_count=("order_count", "sum"),
            )
            .sort_values("period")
        )
        series_df["asp_inr"] = series_df.apply(
            lambda r: round(r["ordered_sales_inr"] / r["units_ordered"], 2)
            if r["units_ordered"] > 0
            else 0.0,
            axis=1,
        )

        prev_by_sku: Dict[str, float] = {}
        for p in prev:
            sku = str(p.get("seller_sku") or "")
            prev_by_sku[sku] = prev_by_sku.get(sku, 0.0) + safe_float(
                p.get("ordered_product_sales_inr"), 0.0
            )

        total_rev = float(df["ordered_product_sales_inr"].sum())

        def _group_breakdown(col: str) -> List[Dict[str, Any]]:
            work = df.copy()
            work[col] = work[col].fillna("Unassigned").replace("", "Unassigned")
            grp = (
                work.groupby(col, as_index=False)
                .agg(
                    ordered_sales_inr=("ordered_product_sales_inr", "sum"),
                    units_ordered=("ordered_units", "sum"),
                    order_count=("order_count", "sum"),
                )
                .sort_values("ordered_sales_inr", ascending=False)
            )
            out: List[Dict[str, Any]] = []
            for _, row in grp.iterrows():
                sales_val = round(float(row["ordered_sales_inr"]), 2)
                units_val = int(row["units_ordered"])
                key_val = str(row[col])
                rec: Dict[str, Any] = {
                    col: key_val,
                    "ordered_sales_inr": sales_val,
                    "units_ordered": units_val,
                    "order_count": int(row["order_count"]),
                    "asp_inr": round(sales_val / units_val, 2) if units_val > 0 else 0.0,
                    "revenue_share_pct": round((sales_val / total_rev) * 100.0, 2)
                    if total_rev > 0
                    else 0.0,
                }
                if col == "seller_sku":
                    rec["growth_pct"] = _pct_growth(sales_val, prev_by_sku.get(key_val, 0.0))
                out.append(rec)
            return out

        return {
            "window": {
                "preset": window.preset,
                "start_date": window.start_date,
                "end_date": window.end_date,
            },
            "granularity": gran,
            "total_ordered_sales_inr": round(total_rev, 2),
            "series": [
                {
                    "period": r["period"],
                    "ordered_sales_inr": round(float(r["ordered_sales_inr"]), 2),
                    "units_ordered": int(r["units_ordered"]),
                    "order_count": int(r["order_count"]),
                    "asp_inr": float(r["asp_inr"]),
                }
                for _, r in series_df.iterrows()
            ],
            "by_sku": _group_breakdown("seller_sku"),
            "by_asin": _group_breakdown("asin"),
            "by_category": _group_breakdown("category"),
        }

    def get_product_intelligence(self, window: DateWindow) -> Dict[str, Any]:
        """Module 3: Detailed SKU scorecard with tags and 0-100 performance score."""
        curr_sales = self.storage.get_analytics_data(
            "DAILY_SALES", start_date=window.start_date, end_date=window.end_date
        )
        prev_sales = self.storage.get_analytics_data(
            "DAILY_SALES", start_date=window.prev_start_date, end_date=window.prev_end_date
        )
        returns_curr = self.storage.get_analytics_data(
            "RETURNS", start_date=window.start_date, end_date=window.end_date
        )
        inventory_rows = self.storage.get_records("INVENTORY")
        sku_master = self.storage.get_records("SKU_MASTER", filters={"channel": "AMAZON_IN"})
        prof_map = {
            item["seller_sku"]: item
            for item in self.profitability.compute_profitability(window)["items"]
        }

        master_map = {str(m["channel_sku"]): m for m in sku_master if m.get("channel_sku")}
        inv_map: Dict[str, int] = {}
        for inv in inventory_rows:
            sku = str(inv.get("seller_sku") or "")
            inv_map[sku] = inv_map.get(sku, 0) + safe_int(inv.get("available_qty"), 0)

        ret_map: Dict[str, int] = {}
        for ret in returns_curr:
            sku = str(ret.get("seller_sku") or "")
            ret_map[sku] = ret_map.get(sku, 0) + safe_int(ret.get("quantity"), 0)

        curr_by_sku: Dict[str, Dict[str, Any]] = {}
        for row in curr_sales:
            sku = str(row.get("seller_sku") or "")
            if not sku or sku == "__ALL__":
                continue
            agg = curr_by_sku.setdefault(
                sku, {"units": 0, "sales": 0.0, "asin": row.get("asin")}
            )
            agg["units"] += safe_int(row.get("ordered_units"), 0)
            agg["sales"] += safe_float(row.get("ordered_product_sales_inr"), 0.0)

        prev_by_sku: Dict[str, float] = {}
        for row in prev_sales:
            sku = str(row.get("seller_sku") or "")
            prev_by_sku[sku] = prev_by_sku.get(sku, 0.0) + safe_float(
                row.get("ordered_product_sales_inr"), 0.0
            )

        all_skus = sorted(set(curr_by_sku.keys()) | set(master_map.keys()))
        max_sales = max((v["sales"] for v in curr_by_sku.values()), default=0.0)

        items: List[Dict[str, Any]] = []
        for sku in all_skus:
            m = master_map.get(sku, {})
            c = curr_by_sku.get(sku, {"units": 0, "sales": 0.0, "asin": m.get("asin")})
            units = c["units"]
            sales = round(c["sales"], 2)
            asp = round(sales / units, 2) if units > 0 else 0.0
            rets = ret_map.get(sku, 0)
            ret_rate = round((rets / units) * 100.0, 2) if units > 0 else 0.0
            inv_qty = inv_map.get(sku, 0)
            growth = _pct_growth(sales, prev_by_sku.get(sku, 0.0))
            prof_item = prof_map.get(sku, {})

            # Transparent 0-100 composite score (revenue weight 50, growth 25, low-return 25)
            rev_score = (sales / max_sales) * 50.0 if max_sales > 0 else 0.0
            growth_norm = 25.0 if (growth or 0.0) >= 20.0 else max(0.0, min(25.0, 12.5 + ((growth or 0.0) / 4.0)))
            ret_penalty = max(0.0, 25.0 - (ret_rate * 1.5))
            perf_score = round(min(100.0, rev_score + growth_norm + ret_penalty), 1)

            tags: List[str] = []
            if max_sales > 0 and sales >= max_sales * 0.5:
                tags.append("HIGH_REVENUE")
            if units > 0 and perf_score >= 70.0:
                tags.append("BEST_SELLER")
            if units <= 2:
                tags.append("SLOW_MOVING")
            if growth is not None and growth <= -15.0:
                tags.append("DECLINING")
            if ret_rate >= 10.0 and units >= 5:
                tags.append("HIGH_RETURN")
            if inv_qty == 0 and units > 0:
                tags.append("NEEDS_ATTENTION")
            if "DECLINING" in tags or "HIGH_RETURN" in tags:
                if "NEEDS_ATTENTION" not in tags:
                    tags.append("NEEDS_ATTENTION")

            items.append(
                {
                    "seller_sku": sku,
                    "internal_hicks_sku": m.get("internal_hicks_sku"),
                    "product_name": m.get("product_name") or sku,
                    "asin": c.get("asin") or m.get("asin"),
                    "units_sold": units,
                    "ordered_sales_inr": sales,
                    "asp_inr": asp,
                    "returns": rets,
                    "return_rate_pct": ret_rate,
                    "available_inventory": inv_qty,
                    "estimated_contribution_inr": prof_item.get("estimated_contribution_inr"),
                    "sales_growth_pct": growth,
                    "performance_score": perf_score,
                    "classifications": tags,
                }
            )

        items.sort(key=lambda x: x["ordered_sales_inr"], reverse=True)
        return {
            "window": {
                "preset": window.preset,
                "start_date": window.start_date,
                "end_date": window.end_date,
            },
            "items": items,
        }

    def get_inventory_intelligence(self) -> Dict[str, Any]:
        """Module 5: Stock levels, DOI, stockout alerts, and advisory replenishment."""
        inv_rows = self.storage.get_records("INVENTORY")
        assumptions = _load_profitability_assumptions(self.storage)
        target_cover_days = assumptions["target_inventory_cover_days"]

        items: List[Dict[str, Any]] = []
        stockout_alerts: List[Dict[str, Any]] = []
        slow_moving: List[Dict[str, Any]] = []

        for row in inv_rows:
            avail = safe_int(row.get("available_qty"), 0)
            reserved = safe_int(row.get("reserved_qty"), 0)
            inbound = (
                safe_int(row.get("inbound_working_qty"), 0)
                + safe_int(row.get("inbound_shipped_qty"), 0)
                + safe_int(row.get("inbound_receiving_qty"), 0)
            )
            velocity = safe_float(row.get("avg_daily_sales_30d"), 0.0)
            doi = row.get("estimated_doi_days")
            risk = str(row.get("stockout_risk_level") or "NO_SALES")

            target_stock = round(velocity * target_cover_days)
            suggested_reorder_qty = max(0, target_stock - (avail + inbound))

            item = {
                "inventory_uid": row.get("inventory_uid"),
                "seller_sku": row.get("seller_sku"),
                "internal_hicks_sku": row.get("internal_hicks_sku"),
                "asin": row.get("asin"),
                "fulfilment_channel": row.get("fulfilment_channel"),
                "available_qty": avail,
                "reserved_qty": reserved,
                "inbound_qty": inbound,
                "avg_daily_sales_30d": velocity,
                "estimated_doi_days": safe_float(doi) if doi is not None else None,
                "stockout_risk_level": risk,
                "suggested_replenishment_qty": suggested_reorder_qty,
                "replenishment_note": "Advisory only — purchase orders are never auto-placed.",
            }
            items.append(item)
            if risk in {"CRITICAL", "HIGH"}:
                stockout_alerts.append(item)
            if risk == "NO_SALES" and avail > 0:
                slow_moving.append(item)

        return {
            "target_cover_days": target_cover_days,
            "summary": {
                "total_skus": len(items),
                "total_available_units": sum(i["available_qty"] for i in items),
                "total_reserved_units": sum(i["reserved_qty"] for i in items),
                "total_inbound_units": sum(i["inbound_qty"] for i in items),
                "stockout_risk_count": len(stockout_alerts),
                "slow_moving_count": len(slow_moving),
            },
            "items": items,
            "stockout_alerts": stockout_alerts,
            "slow_moving_products": slow_moving,
        }

    def get_returns_intelligence(self, window: DateWindow) -> Dict[str, Any]:
        """Module 6: Returns quantities, reasons, refund values, SKU risks & monthly trends."""
        returns_rows = self.storage.get_analytics_data(
            "RETURNS", start_date=window.start_date, end_date=window.end_date
        )
        refund_rows = self.storage.get_analytics_data(
            "REFUNDS", start_date=window.start_date, end_date=window.end_date
        )
        sales_rows = self.storage.get_analytics_data(
            "DAILY_SALES", start_date=window.start_date, end_date=window.end_date
        )

        sold_by_sku: Dict[str, int] = {}
        for s in sales_rows:
            sku = str(s.get("seller_sku") or "")
            if sku and sku != "__ALL__":
                sold_by_sku[sku] = sold_by_sku.get(sku, 0) + safe_int(s.get("ordered_units"), 0)

        reasons_map: Dict[str, int] = {}
        ret_by_sku: Dict[str, int] = {}
        monthly_map: Dict[str, Dict[str, Any]] = {}

        for r in returns_rows:
            qty = safe_int(r.get("quantity"), 0)
            reason = str(r.get("return_reason") or "UNSPECIFIED")
            sku = str(r.get("seller_sku") or "UNKNOWN")
            month_key = str(r.get("return_date_ist") or "")[:7]
            reasons_map[reason] = reasons_map.get(reason, 0) + qty
            ret_by_sku[sku] = ret_by_sku.get(sku, 0) + qty
            if month_key:
                m_entry = monthly_map.setdefault(
                    month_key, {"month": month_key, "return_qty": 0, "refund_value_inr": 0.0}
                )
                m_entry["return_qty"] += qty

        refund_by_sku: Dict[str, float] = {}
        total_refund_value = 0.0
        for rf in refund_rows:
            amt = safe_float(rf.get("principal_refund_inr"), 0.0)
            sku = str(rf.get("seller_sku") or "UNKNOWN")
            month_key = str(rf.get("posted_date_ist") or "")[:7]
            total_refund_value += amt
            refund_by_sku[sku] = refund_by_sku.get(sku, 0.0) + amt
            if month_key:
                m_entry = monthly_map.setdefault(
                    month_key, {"month": month_key, "return_qty": 0, "refund_value_inr": 0.0}
                )
                m_entry["refund_value_inr"] = round(m_entry["refund_value_inr"] + amt, 2)

        total_ret_qty = sum(ret_by_sku.values())
        total_sold = sum(sold_by_sku.values())
        overall_rate = round((total_ret_qty / total_sold) * 100.0, 2) if total_sold > 0 else 0.0

        sku_trends: List[Dict[str, Any]] = []
        for sku in sorted(set(ret_by_sku.keys()) | set(refund_by_sku.keys())):
            r_qty = ret_by_sku.get(sku, 0)
            s_qty = sold_by_sku.get(sku, 0)
            rate = round((r_qty / s_qty) * 100.0, 2) if s_qty > 0 else None
            sku_trends.append(
                {
                    "seller_sku": sku,
                    "return_qty": r_qty,
                    "ordered_units": s_qty,
                    "return_rate_pct": rate,
                    "refund_value_inr": round(refund_by_sku.get(sku, 0.0), 2),
                    "high_risk": bool(rate is not None and rate >= 10.0 and s_qty >= 5),
                }
            )
        sku_trends.sort(key=lambda x: x["return_qty"], reverse=True)

        return {
            "window": {
                "preset": window.preset,
                "start_date": window.start_date,
                "end_date": window.end_date,
            },
            "summary": {
                "total_return_qty": total_ret_qty,
                "overall_return_rate_pct": overall_rate,
                "total_refund_value_inr": round(total_refund_value, 2),
                "high_risk_sku_count": sum(1 for x in sku_trends if x["high_risk"]),
            },
            "by_reason": [
                {"reason": k, "quantity": v}
                for k, v in sorted(reasons_map.items(), key=lambda kv: kv[1], reverse=True)
            ],
            "by_sku": sku_trends,
            "high_risk_products": [x for x in sku_trends if x["high_risk"]],
            "monthly_analysis": sorted(monthly_map.values(), key=lambda x: x["month"]),
        }

    def get_settlement_reconciliation(
        self,
        window: DateWindow,
        settlement_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Module 7: Compare order sales, refunds, fees, actual payouts, and unmatched gaps."""
        settlements = self.storage.get_records("SETTLEMENTS")
        details = self.storage.get_records(
            "SETTLEMENT_DETAILS",
            filters={"settlement_id": settlement_id} if settlement_id else None,
        )
        orders_in_window = self.storage.get_analytics_data(
            "ORDERS", start_date=window.start_date, end_date=window.end_date
        )

        # Orders vs Settled comparison
        order_sales_total = round(
            sum(
                safe_float(o.get("order_total_amount"), 0.0)
                for o in orders_in_window
                if o.get("order_status") != "Canceled"
            ),
            2,
        )

        total_settled_gross = round(
            sum(safe_float(s.get("gross_sales_amount_inr"), 0.0) for s in settlements), 2
        )
        total_settled_refunds = round(
            sum(safe_float(s.get("total_refunds_inr"), 0.0) for s in settlements), 2
        )
        total_fees = round(
            sum(
                safe_float(s.get("total_commission_inr"), 0.0)
                + safe_float(s.get("total_fulfilment_fees_inr"), 0.0)
                + safe_float(s.get("total_other_fees_inr"), 0.0)
                for s in settlements
            ),
            2,
        )
        total_net_payout = round(
            sum(safe_float(s.get("net_settlement_amount_inr"), 0.0) for s in settlements), 2
        )
        variances = [s for s in settlements if s.get("reconciliation_status") == "VARIANCE_FOUND"]

        return {
            "window": {
                "preset": window.preset,
                "start_date": window.start_date,
                "end_date": window.end_date,
            },
            "comparison": {
                "window_order_sales_inr": order_sales_total,
                "settled_gross_sales_inr": total_settled_gross,
                "settled_refunds_inr": total_settled_refunds,
                "settled_fees_inr": total_fees,
                "actual_net_settlement_inr": total_net_payout,
                "unmatched_sales_difference_inr": round(order_sales_total - total_settled_gross, 2),
                "variance_settlements_count": len(variances),
            },
            "settlements": settlements,
            "transactions": details[:500],
            "transactions_total_count": len(details),
        }

    def get_advertising_intelligence(self, window: DateWindow) -> Dict[str, Any]:
        """Module 8: Separate Amazon Ads API status; never invents unavailable ad metrics."""
        ad_rows = self.storage.get_analytics_data(
            "ADVERTISING", start_date=window.start_date, end_date=window.end_date
        )
        if not ad_rows and not self.ads_client.is_connected:
            return {
                "connected": False,
                "status": self.ads_client.status(),
                "summary": None,
                "campaigns": [],
            }

        impressions = sum(safe_int(r.get("impressions"), 0) for r in ad_rows)
        clicks = sum(safe_int(r.get("clicks"), 0) for r in ad_rows)
        spend = round(sum(safe_float(r.get("spend_inr"), 0.0) for r in ad_rows), 2)
        attr_sales = round(
            sum(safe_float(r.get("attributed_sales_14d_inr"), 0.0) for r in ad_rows), 2
        )
        return {
            "connected": True,
            "summary": {
                "impressions": impressions,
                "clicks": clicks,
                "spend_inr": spend,
                "attributed_sales_14d_inr": attr_sales,
                "cpc_inr": round(spend / clicks, 2) if clicks > 0 else 0.0,
                "ctr_pct": round((clicks / impressions) * 100.0, 2) if impressions > 0 else 0.0,
                "acos_pct": round((spend / attr_sales) * 100.0, 2) if attr_sales > 0 else None,
                "roas": round(attr_sales / spend, 2) if spend > 0 else None,
            },
            "campaigns": ad_rows,
        }
