"""Read-only AI Business Intelligence query engine grounded in backend analytics."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from app.analytics.date_ranges import DateWindow, resolve_date_window
from app.analytics.kpi_engine import AnalyticsEngine
from app.storage.interface import StorageAdapter

_FORBIDDEN_WRITE_PATTERN = re.compile(
    r"\b(insert|update|delete|drop|alter|truncate|exec|execute|upsert|overwrite|"
    r"change\s+price|modify\s+listing|place\s+purchase\s+order|place\s+order)\b",
    re.IGNORECASE,
)


class ReadOnlyAIBusinessIntelligence:
    """Answers management questions strictly from verified backend analytics (read-only)."""

    def __init__(self, storage: StorageAdapter) -> None:
        self.storage = storage
        self.analytics = AnalyticsEngine(storage)

    @staticmethod
    def classify_intent(question: str) -> str:
        q = question.strip().lower()
        if _FORBIDDEN_WRITE_PATTERN.search(q):
            return "write_rejected"
        if ("this month" in q and "last month" in q) or "month against last" in q or "mtd vs" in q:
            return "mtd_vs_last_month"
        if "decline" in q and ("why" in q or "sales" in q):
            return "sales_decline"
        if "declining" in q or "poor" in q or "underperform" in q:
            return "declining_products"
        if ("highest" in q or "top" in q or "best" in q) and ("sku" in q or "sales" in q or "product" in q):
            return "top_skus"
        if "return" in q:
            return "high_returns"
        if "out of stock" in q or "stockout" in q or "run out" in q or "inventory" in q:
            return "stockout_risk"
        if "profit" in q or "margin" in q or "contribution" in q:
            return "profitability"
        if "attention" in q or "action" in q or "risk" in q:
            return "needs_attention"
        return "executive_summary"

    def _collect_limitations(
        self,
        overview: Dict[str, Any],
        prof: Dict[str, Any],
    ) -> List[str]:
        limits: List[str] = []
        freshness = overview.get("freshness") or {}
        last_sync = freshness.get("last_successful_sync_utc")
        if not last_sync:
            limits.append("No completed SP-API sync logged yet; figures reflect currently stored sheets only.")
        else:
            limits.append(f"Data freshness: last successful backend sync at {last_sync} (UTC).")

        missing_cogs = (prof.get("summary") or {}).get("skus_missing_landed_cost", 0)
        if missing_cogs > 0:
            limits.append(
                f"{missing_cogs} SKU(s) are missing manual landed costs in SKU_MASTER and are excluded from contribution profit."
            )

        if not (overview.get("kpis") or {}).get("ads_connected"):
            limits.append(
                "Amazon Advertising API is not connected; advertising spend/ACOS are excluded from profitability."
            )
        return limits

    def ask(
        self,
        question: str,
        preset: str = "last_30_days",
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Answer a management question using live backend analytics with explicit citations."""
        cleaned_q = (question or "").strip()
        if not cleaned_q:
            raise ValueError("Question cannot be empty.")

        intent = self.classify_intent(cleaned_q)
        if intent == "write_rejected":
            return {
                "question": cleaned_q,
                "intent": "write_rejected",
                "read_only_guaranteed": True,
                "reporting_period": None,
                "answer": (
                    "Rejected: AI Business Intelligence is strictly read-only. "
                    "It cannot execute SQL, mutate Google Sheets, change Amazon prices/listings, or place orders."
                ),
                "metrics": {},
                "supporting_items": [],
                "data_limitations": ["Read-only security policy enforced."],
            }

        window: DateWindow = resolve_date_window(
            preset=preset, custom_start=start_date, custom_end=end_date
        )
        overview = self.analytics.get_executive_overview(window)
        prof = self.analytics.profitability.compute_profitability(window)
        limitations = self._collect_limitations(overview, prof)
        period_meta = {
            "preset": window.preset,
            "start_date": window.start_date,
            "end_date": window.end_date,
            "comparison_start_date": window.prev_start_date,
            "comparison_end_date": window.prev_end_date,
        }

        if intent == "sales_decline":
            products = self.analytics.get_product_intelligence(window)["items"]
            inv = self.analytics.get_inventory_intelligence()
            stockout_skus = {i["seller_sku"] for i in inv["stockout_alerts"]}
            declining = sorted(
                [p for p in products if (p.get("sales_growth_pct") or 0.0) < 0],
                key=lambda x: x.get("sales_growth_pct") or 0.0,
            )[:5]
            kpis = overview["kpis"]
            growth = kpis["sales_growth_pct"]
            stocked_out_decliners = [p["seller_sku"] for p in declining if p["seller_sku"] in stockout_skus]

            if growth is not None and growth < 0:
                reason_bits = [
                    f"Ordered sales declined {abs(growth):.1f}% vs {window.prev_start_date}..{window.prev_end_date} "
                    f"(current: INR {kpis['total_ordered_sales_inr']:,.2f}, units: {kpis['units_ordered']})."
                ]
            else:
                reason_bits = [
                    f"Overall sales did not decline in {window.start_date}..{window.end_date} "
                    f"(growth={growth if growth is not None else 'N/A'}%, sales=INR {kpis['total_ordered_sales_inr']:,.2f})."
                ]
            if declining:
                names = ", ".join(
                    f"{p['seller_sku']} ({p['sales_growth_pct']}%)" for p in declining[:3]
                )
                reason_bits.append(f"Top declining SKUs: {names}.")
            if stocked_out_decliners:
                reason_bits.append(
                    f"Stockout risk overlaps on: {', '.join(stocked_out_decliners)}."
                )

            return {
                "question": cleaned_q,
                "intent": intent,
                "read_only_guaranteed": True,
                "reporting_period": period_meta,
                "answer": " ".join(reason_bits),
                "metrics": {
                    "total_ordered_sales_inr": kpis["total_ordered_sales_inr"],
                    "sales_growth_pct": growth,
                    "units_ordered": kpis["units_ordered"],
                    "return_rate_pct": kpis["return_rate_pct"],
                },
                "supporting_items": declining,
                "data_limitations": limitations,
            }

        if intent == "top_skus":
            sales_intel = self.analytics.get_sales_intelligence(window)
            top_skus = sales_intel["by_sku"][:10]
            top_desc = (
                ", ".join(
                    f"{s['seller_sku']} (INR {s['ordered_sales_inr']:,.2f}, {s['revenue_share_pct']}% share)"
                    for s in top_skus[:3]
                )
                if top_skus
                else "No SKU sales recorded in this period."
            )
            return {
                "question": cleaned_q,
                "intent": intent,
                "read_only_guaranteed": True,
                "reporting_period": period_meta,
                "answer": f"Top revenue-generating SKUs ({window.start_date} to {window.end_date}): {top_desc}.",
                "metrics": {
                    "total_ordered_sales_inr": sales_intel["total_ordered_sales_inr"],
                    "top_sku_count": len(top_skus),
                },
                "supporting_items": top_skus,
                "data_limitations": limitations,
            }

        if intent == "high_returns":
            ret = self.analytics.get_returns_intelligence(window)
            high_risk = ret["high_risk_products"]
            top_reasons = ret["by_reason"][:3]
            return {
                "question": cleaned_q,
                "intent": intent,
                "read_only_guaranteed": True,
                "reporting_period": period_meta,
                "answer": (
                    f"Returned {ret['summary']['total_return_qty']} units "
                    f"(overall rate {ret['summary']['overall_return_rate_pct']}%, "
                    f"refund value INR {ret['summary']['total_refund_value_inr']:,.2f}). "
                    f"High-risk SKUs (>=10% return rate): {len(high_risk)}."
                ),
                "metrics": ret["summary"],
                "supporting_items": high_risk if high_risk else ret["by_sku"][:5],
                "data_limitations": limitations + [f"Top return reasons: {top_reasons}"],
            }

        if intent == "stockout_risk":
            inv = self.analytics.get_inventory_intelligence()
            alerts = sorted(
                inv["stockout_alerts"],
                key=lambda x: x["estimated_doi_days"] if x["estimated_doi_days"] is not None else 999,
            )
            desc = (
                ", ".join(
                    f"{a['seller_sku']} ({a['stockout_risk_level']}, {a['estimated_doi_days']}d DOI, qty {a['available_qty']})"
                    for a in alerts[:5]
                )
                if alerts
                else "No SKUs currently in CRITICAL or HIGH stockout risk."
            )
            return {
                "question": cleaned_q,
                "intent": intent,
                "read_only_guaranteed": True,
                "reporting_period": period_meta,
                "answer": f"Inventory stockout risk summary: {desc}.",
                "metrics": inv["summary"],
                "supporting_items": alerts,
                "data_limitations": limitations,
            }

        if intent == "declining_products":
            products = self.analytics.get_product_intelligence(window)["items"]
            declining = sorted(
                [
                    p
                    for p in products
                    if "DECLINING" in p["classifications"] or (p.get("sales_growth_pct") or 0) < 0
                ],
                key=lambda x: x.get("sales_growth_pct") or 0.0,
            )
            return {
                "question": cleaned_q,
                "intent": intent,
                "read_only_guaranteed": True,
                "reporting_period": period_meta,
                "answer": (
                    f"Found {len(declining)} SKU(s) with negative sales growth in "
                    f"{window.start_date} to {window.end_date}."
                ),
                "metrics": {"declining_sku_count": len(declining)},
                "supporting_items": declining[:10],
                "data_limitations": limitations,
            }

        if intent == "profitability":
            s = prof["summary"]
            return {
                "question": cleaned_q,
                "intent": intent,
                "read_only_guaranteed": True,
                "reporting_period": period_meta,
                "answer": (
                    f"Net Revenue (actual) is INR {s['net_revenue_inr']:,.2f}. "
                    f"Estimated Contribution Profit is "
                    + (
                        f"INR {s['estimated_contribution_inr']:,.2f} ({s['estimated_margin_pct']}% margin)"
                        if s["estimated_contribution_inr"] is not None
                        else "unavailable until manual landed costs are entered"
                    )
                    + f" across {s['skus_with_landed_cost']} costed SKU(s)."
                ),
                "metrics": s,
                "supporting_items": prof["items"][:10],
                "data_limitations": limitations + [s["disclaimer"]],
            }

        if intent == "needs_attention":
            products = self.analytics.get_product_intelligence(window)["items"]
            attention = [p for p in products if "NEEDS_ATTENTION" in p["classifications"]]
            unmapped = self.storage.get_records(
                "SKU_MASTER", filters={"channel": "AMAZON_IN", "mapping_status": "UNMAPPED"}
            )
            return {
                "question": cleaned_q,
                "intent": intent,
                "read_only_guaranteed": True,
                "reporting_period": period_meta,
                "answer": (
                    f"{len(attention)} SKU(s) require management attention (declining, high-return, or zero-stock) "
                    f"and {len(unmapped)} SKU(s) remain unmapped in the SKU Master Exception Queue."
                ),
                "metrics": {
                    "attention_sku_count": len(attention),
                    "unmapped_sku_count": len(unmapped),
                },
                "supporting_items": attention[:10],
                "data_limitations": limitations,
            }

        if intent == "mtd_vs_last_month":
            mtd_win = resolve_date_window("mtd")
            prev_win = resolve_date_window("previous_month")
            mtd_ov = self.analytics.get_executive_overview(mtd_win)["kpis"]
            prev_ov = self.analytics.get_executive_overview(prev_win)["kpis"]
            prev_sales = prev_ov["total_ordered_sales_inr"]
            mtd_sales = mtd_ov["total_ordered_sales_inr"]
            pct_of_prev = round((mtd_sales / prev_sales) * 100.0, 1) if prev_sales > 0 else None
            return {
                "question": cleaned_q,
                "intent": intent,
                "read_only_guaranteed": True,
                "reporting_period": {
                    "mtd": f"{mtd_win.start_date} to {mtd_win.end_date}",
                    "previous_month": f"{prev_win.start_date} to {prev_win.end_date}",
                },
                "answer": (
                    f"Month-to-Date ({mtd_win.start_date}..{mtd_win.end_date}) ordered sales are "
                    f"INR {mtd_sales:,.2f} ({mtd_ov['units_ordered']} units, {mtd_ov['order_count']} orders) "
                    f"vs full Previous Month ({prev_win.start_date}..{prev_win.end_date}) sales of "
                    f"INR {prev_sales:,.2f}"
                    + (f" ({pct_of_prev}% achieved so far)." if pct_of_prev is not None else ".")
                ),
                "metrics": {
                    "mtd_sales_inr": mtd_sales,
                    "mtd_units": mtd_ov["units_ordered"],
                    "previous_month_sales_inr": prev_sales,
                    "previous_month_units": prev_ov["units_ordered"],
                    "pct_of_previous_month_achieved": pct_of_prev,
                },
                "supporting_items": [],
                "data_limitations": limitations,
            }

        # executive_summary fallback
        kpis = overview["kpis"]
        return {
            "question": cleaned_q,
            "intent": intent,
            "read_only_guaranteed": True,
            "reporting_period": period_meta,
            "answer": (
                f"Period {window.start_date} to {window.end_date}: Ordered Sales INR "
                f"{kpis['total_ordered_sales_inr']:,.2f}, Units {kpis['units_ordered']}, "
                f"Orders {kpis['order_count']}, Return Rate {kpis['return_rate_pct']}%, "
                f"Net Settlement INR {kpis['net_settlement_inr']:,.2f}."
            ),
            "metrics": kpis,
            "supporting_items": overview["best_performing_products"][:5],
            "data_limitations": limitations,
        }
