"""Daily Management Briefing generator with Excel (.xlsx) and PDF (.pdf) exports."""

from __future__ import annotations

import io
from datetime import date
from typing import Any, Dict, List, Optional

from fpdf import FPDF
from fpdf.enums import XPos, YPos
from openpyxl import Workbook
from openpyxl.styles import Font

from app.analytics.date_ranges import resolve_date_window
from app.analytics.kpi_engine import AnalyticsEngine
from app.services.time_utils import utc_now_iso
from app.storage.interface import StorageAdapter


def _ascii_safe(text: Any) -> str:
    """Sanitize text for core Helvetica PDF fonts without losing readability."""
    return (
        str(text or "")
        .replace("₹", "INR ")
        .replace("–", "-")
        .replace("—", "-")
        .encode("latin-1", errors="replace")
        .decode("latin-1")
    )


class DailyBriefingService:
    """Builds Daily Management Briefing and renders PDF / Excel exports."""

    def __init__(self, storage: StorageAdapter) -> None:
        self.storage = storage
        self.analytics = AnalyticsEngine(storage)

    def generate_briefing(self, reference_date: Optional[date] = None) -> Dict[str, Any]:
        """Generate structured executive briefing grounded in backend Google Sheets data."""
        y_win = resolve_date_window("yesterday", today_override=reference_date)
        mtd_win = resolve_date_window("mtd", today_override=reference_date)
        prev_m_win = resolve_date_window("previous_month", today_override=reference_date)

        y_ov = self.analytics.get_executive_overview(y_win)
        mtd_ov = self.analytics.get_executive_overview(mtd_win)
        prev_m_ov = self.analytics.get_executive_overview(prev_m_win)
        mtd_products = self.analytics.get_product_intelligence(mtd_win)["items"]
        inv = self.analytics.get_inventory_intelligence()
        ret = self.analytics.get_returns_intelligence(mtd_win)
        stl = self.analytics.get_settlement_reconciliation(mtd_win)
        unmapped = self.storage.get_records(
            "SKU_MASTER", filters={"channel": "AMAZON_IN", "mapping_status": "UNMAPPED"}
        )

        best_products = sorted(
            mtd_products, key=lambda x: x["ordered_sales_inr"], reverse=True
        )[:5]
        declining_products = sorted(
            [
                p
                for p in mtd_products
                if "DECLINING" in p["classifications"] or (p.get("sales_growth_pct") or 0.0) < 0
            ],
            key=lambda x: x.get("sales_growth_pct") or 0.0,
        )[:5]

        inventory_alerts = sorted(
            inv["stockout_alerts"],
            key=lambda x: x["estimated_doi_days"] if x["estimated_doi_days"] is not None else 999,
        )
        return_alerts = ret["high_risk_products"]
        settlement_issues = [
            s
            for s in stl["settlements"]
            if s.get("reconciliation_status") == "VARIANCE_FOUND"
        ]

        y_kpis = y_ov["kpis"]
        mtd_kpis = mtd_ov["kpis"]
        prev_kpis = prev_m_ov["kpis"]

        changes: List[str] = []
        if y_kpis["sales_growth_pct"] is not None:
            changes.append(
                f"Yesterday sales ({y_win.start_date}) changed {y_kpis['sales_growth_pct']:+.1f}% "
                f"vs prior day ({y_win.prev_start_date})."
            )
        if prev_kpis["total_ordered_sales_inr"] > 0:
            pace = (mtd_kpis["total_ordered_sales_inr"] / prev_kpis["total_ordered_sales_inr"]) * 100.0
            changes.append(
                f"MTD sales reached {pace:.1f}% of full previous month ({prev_m_win.start_date}..{prev_m_win.end_date})."
            )
        if inventory_alerts:
            changes.append(
                f"{len(inventory_alerts)} SKU(s) are currently in CRITICAL/HIGH stockout risk."
            )
        if return_alerts:
            changes.append(
                f"{len(return_alerts)} SKU(s) triggered high-return alerts (>=10% return rate)."
            )
        if settlement_issues:
            changes.append(
                f"{len(settlement_issues)} settlement statement(s) have reconciliation variances."
            )

        actions: List[str] = []
        for item in inventory_alerts[:3]:
            actions.append(
                f"[Inventory] Review replenishment for {item['seller_sku']} "
                f"(DOI {item['estimated_doi_days']}d, suggested advisory qty {item['suggested_replenishment_qty']})."
            )
        for item in return_alerts[:3]:
            actions.append(
                f"[Quality/Returns] Audit listing & QC for {item['seller_sku']} "
                f"(return rate {item['return_rate_pct']}%, refund INR {item['refund_value_inr']:,.2f})."
            )
        for st in settlement_issues[:2]:
            actions.append(
                f"[Finance] Reconcile settlement {st.get('settlement_id')} variance against transaction details."
            )
        if unmapped:
            actions.append(
                f"[SKU Master] Map {len(unmapped)} unmapped Seller SKU(s) and enter landed costs in Admin."
            )
        if not actions:
            actions.append("No urgent operational exceptions detected in current stored data.")

        return {
            "generated_at_utc": utc_now_iso(),
            "briefing_date_ist": y_win.end_date,
            "mtd_window": {"start_date": mtd_win.start_date, "end_date": mtd_win.end_date},
            "yesterday_sales": {
                "date_ist": y_win.start_date,
                "ordered_sales_inr": y_kpis["total_ordered_sales_inr"],
                "units_ordered": y_kpis["units_ordered"],
                "order_count": y_kpis["order_count"],
                "aov_inr": y_kpis["aov_inr"],
                "returns": y_kpis["total_returns"],
                "return_rate_pct": y_kpis["return_rate_pct"],
                "sales_growth_vs_prior_day_pct": y_kpis["sales_growth_pct"],
            },
            "month_to_date_sales": {
                "start_date": mtd_win.start_date,
                "end_date": mtd_win.end_date,
                "ordered_sales_inr": mtd_kpis["total_ordered_sales_inr"],
                "units_ordered": mtd_kpis["units_ordered"],
                "order_count": mtd_kpis["order_count"],
                "net_settlement_inr": mtd_kpis["net_settlement_inr"],
                "estimated_contribution_profit_inr": mtd_kpis["estimated_contribution_profit_inr"],
                "previous_month_sales_inr": prev_kpis["total_ordered_sales_inr"],
            },
            "best_performing_products": best_products,
            "declining_products": declining_products,
            "inventory_alerts": inventory_alerts,
            "return_alerts": return_alerts,
            "settlement_issues": settlement_issues,
            "important_business_changes": changes,
            "suggested_management_actions": actions,
            "freshness": mtd_ov["freshness"],
        }

    @staticmethod
    def export_excel(briefing: Dict[str, Any]) -> bytes:
        """Render Daily Management Briefing as an Excel (.xlsx) workbook."""
        wb = Workbook()

        # Sheet 1: Executive Summary
        ws = wb.active
        ws.title = "Executive Summary"
        ws.append(["HICKS AMAZON 360 COMMAND CENTRE - DAILY MANAGEMENT BRIEFING"])
        ws["A1"].font = Font(bold=True, size=13)
        ws.append(["Generated At (UTC)", briefing["generated_at_utc"]])
        ws.append(["Yesterday Business Date (IST)", briefing["yesterday_sales"]["date_ist"]])
        ws.append(
            [
                "MTD Window (IST)",
                f"{briefing['mtd_window']['start_date']} to {briefing['mtd_window']['end_date']}",
            ]
        )
        ws.append([])
        ws.append(["Section", "Metric", "Value"])
        for cell in ws[6]:
            cell.font = Font(bold=True)

        y = briefing["yesterday_sales"]
        m = briefing["month_to_date_sales"]
        rows = [
            ("Yesterday", "Ordered Sales (INR)", y["ordered_sales_inr"]),
            ("Yesterday", "Units Ordered", y["units_ordered"]),
            ("Yesterday", "Orders", y["order_count"]),
            ("Yesterday", "AOV (INR)", y["aov_inr"]),
            ("Yesterday", "Return Rate (%)", y["return_rate_pct"]),
            ("MTD", "Ordered Sales (INR)", m["ordered_sales_inr"]),
            ("MTD", "Units Ordered", m["units_ordered"]),
            ("MTD", "Orders", m["order_count"]),
            ("MTD", "Net Settlement (INR)", m["net_settlement_inr"]),
            (
                "MTD",
                "Est. Contribution Profit (INR, Estimated)",
                m["estimated_contribution_profit_inr"]
                if m["estimated_contribution_profit_inr"] is not None
                else "N/A",
            ),
            ("Previous Month", "Full Month Ordered Sales (INR)", m["previous_month_sales_inr"]),
        ]
        for r in rows:
            ws.append(list(r))

        ws.append([])
        ws.append(["Important Business Changes"])
        ws[ws.max_row][0].font = Font(bold=True)
        for chg in briefing["important_business_changes"]:
            ws.append([chg])

        ws.append([])
        ws.append(["Suggested Management Actions (Advisory)"])
        ws[ws.max_row][0].font = Font(bold=True)
        for act in briefing["suggested_management_actions"]:
            ws.append([act])

        # Sheet 2: Products
        ws_prod = wb.create_sheet("Products")
        ws_prod.append(
            ["Segment", "Seller SKU", "Product Name", "Units", "Sales (INR)", "Growth %", "Score"]
        )
        for cell in ws_prod[1]:
            cell.font = Font(bold=True)
        for p in briefing["best_performing_products"]:
            ws_prod.append(
                [
                    "BEST_PERFORMER",
                    p["seller_sku"],
                    p["product_name"],
                    p["units_sold"],
                    p["ordered_sales_inr"],
                    p.get("sales_growth_pct"),
                    p["performance_score"],
                ]
            )
        for p in briefing["declining_products"]:
            ws_prod.append(
                [
                    "DECLINING",
                    p["seller_sku"],
                    p["product_name"],
                    p["units_sold"],
                    p["ordered_sales_inr"],
                    p.get("sales_growth_pct"),
                    p["performance_score"],
                ]
            )

        # Sheet 3: Alerts & Settlement Issues
        ws_al = wb.create_sheet("Alerts & Settlements")
        ws_al.append(["Alert Type", "Entity", "Detail", "Metric", "Advisory Note"])
        for cell in ws_al[1]:
            cell.font = Font(bold=True)
        for inv in briefing["inventory_alerts"]:
            ws_al.append(
                [
                    "INVENTORY_STOCKOUT",
                    inv["seller_sku"],
                    f"Risk {inv['stockout_risk_level']} (Avail {inv['available_qty']})",
                    f"{inv['estimated_doi_days']}d DOI",
                    f"Advisory reorder qty {inv['suggested_replenishment_qty']}",
                ]
            )
        for ret in briefing["return_alerts"]:
            ws_al.append(
                [
                    "HIGH_RETURN_RATE",
                    ret["seller_sku"],
                    f"Returns {ret['return_qty']} / {ret['ordered_units']}",
                    f"{ret['return_rate_pct']}%",
                    f"Refund INR {ret['refund_value_inr']}",
                ]
            )
        for st in briefing["settlement_issues"]:
            ws_al.append(
                [
                    "SETTLEMENT_VARIANCE",
                    st.get("settlement_id"),
                    "Settlement reconciliation variance found",
                    st.get("net_settlement_amount_inr"),
                    "Inspect SETTLEMENT_DETAILS",
                ]
            )

        for sheet in wb.worksheets:
            for col in sheet.columns:
                max_len = max((len(str(c.value or "")) for c in col), default=12)
                sheet.column_dimensions[col[0].column_letter].width = min(52, max(14, max_len + 3))

        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    @staticmethod
    def export_pdf(briefing: Dict[str, Any]) -> bytes:
        """Render Daily Management Briefing as an executive PDF document."""
        pdf = FPDF()
        pdf.set_auto_page_break(auto=True, margin=14)
        pdf.add_page()

        def _line(text: str, bold: bool = False, size: int = 9, height: int = 5) -> None:
            pdf.set_x(pdf.l_margin)
            pdf.set_font("Helvetica", "B" if bold else "", size)
            pdf.multi_cell(pdf.epw, height, _ascii_safe(text), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

        _line("HICKS Amazon 360 Command Centre - Daily Briefing", bold=True, size=14, height=8)
        _line(
            f"Generated: {briefing['generated_at_utc']} | Yesterday IST: {briefing['yesterday_sales']['date_ist']} | "
            f"MTD: {briefing['mtd_window']['start_date']} to {briefing['mtd_window']['end_date']}",
            size=9,
            height=6,
        )
        pdf.ln(3)

        def _heading(title: str) -> None:
            pdf.ln(1)
            _line(title, bold=True, size=11, height=7)

        y = briefing["yesterday_sales"]
        m = briefing["month_to_date_sales"]
        _heading("1. Sales & Financial Summary")
        _line(
            f"Yesterday ({y['date_ist']}): Ordered Sales INR {y['ordered_sales_inr']:,.2f} | "
            f"Units {y['units_ordered']} | Orders {y['order_count']} | AOV INR {y['aov_inr']:,.2f} | "
            f"Returns {y['returns']} ({y['return_rate_pct']}%)"
        )
        _line(
            f"MTD ({m['start_date']}..{m['end_date']}): Ordered Sales INR {m['ordered_sales_inr']:,.2f} | "
            f"Units {m['units_ordered']} | Net Settlement INR {m['net_settlement_inr']:,.2f} | "
            f"Est. Contribution: "
            + (
                f"INR {m['estimated_contribution_profit_inr']:,.2f} (Estimated)"
                if m["estimated_contribution_profit_inr"] is not None
                else "N/A (Missing landed costs)"
            )
        )

        _heading("2. Best-Performing & Declining Products (MTD)")
        for p in briefing["best_performing_products"]:
            _line(
                f"[BEST] {p['seller_sku']} | {p['product_name'][:42]} | "
                f"Sales INR {p['ordered_sales_inr']:,.2f} | Units {p['units_sold']} | Score {p['performance_score']}"
            )
        for p in briefing["declining_products"]:
            _line(
                f"[DECLINING] {p['seller_sku']} | Growth {p.get('sales_growth_pct')}% | "
                f"Sales INR {p['ordered_sales_inr']:,.2f}"
            )

        _heading("3. Operational Alerts (Inventory, Returns, Settlements)")
        for inv in briefing["inventory_alerts"][:6]:
            _line(
                f"[STOCKOUT {inv['stockout_risk_level']}] {inv['seller_sku']} | Avail {inv['available_qty']} | "
                f"DOI {inv['estimated_doi_days']}d | Advisory Reorder {inv['suggested_replenishment_qty']}"
            )
        for ret in briefing["return_alerts"][:5]:
            _line(
                f"[HIGH RETURN] {ret['seller_sku']} | Rate {ret['return_rate_pct']}% | "
                f"Refund INR {ret['refund_value_inr']:,.2f}"
            )
        for st in briefing["settlement_issues"][:5]:
            _line(
                f"[SETTLEMENT VARIANCE] {st.get('settlement_id')} | Net INR {st.get('net_settlement_amount_inr')}"
            )
        if (
            not briefing["inventory_alerts"]
            and not briefing["return_alerts"]
            and not briefing["settlement_issues"]
        ):
            _line("No critical inventory, return, or settlement alerts.")

        _heading("4. Business Changes & Suggested Management Actions")
        for chg in briefing["important_business_changes"]:
            _line(f"- {chg}")
        for act in briefing["suggested_management_actions"]:
            _line(f"* {act}")

        return bytes(pdf.output())
