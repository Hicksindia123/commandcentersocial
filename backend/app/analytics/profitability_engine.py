"""SKU-wise Profitability Engine distinguishing Actuals, Manual Assumptions, and Estimates.

Formula (Section 9, Module 4):
  Net Revenue = Sales Revenue - Applicable Discounts - Refunds
  Estimated Contribution =
      Net Revenue
      - Product Cost (Manual Landed Cost * Net Units)
      - Marketplace Fees (Actual Settlement Commission/Closing Fees or explicit Admin Assumption)
      - Fulfilment Charges (Actual Settlement FBA/EasyShip Fees or explicit Admin Assumption)
      - Advertising Cost (From Advertising tab when Ads API connected, else 0 / disconnected)
      - Other Attributable Costs (Manual Packaging + Other Unit Costs * Net Units)

Never labels estimated contribution as actual profit.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.analytics.date_ranges import DateWindow
from app.services.sync_helpers import safe_float, safe_int
from app.storage.interface import StorageAdapter


def _load_profitability_assumptions(storage: StorageAdapter) -> Dict[str, float]:
    """Read optional admin-configured fallback fee assumptions from CONFIG."""
    rows = storage.get_records("CONFIG", filters={"config_group": "PROFITABILITY"})
    assumptions: Dict[str, float] = {
        "fallback_marketplace_fee_pct": 0.0,
        "fallback_fulfilment_per_unit_inr": 0.0,
        "target_inventory_cover_days": 30.0,
    }
    for r in rows:
        key = str(r.get("config_key") or "")
        if key == "assumption:fallback_marketplace_fee_pct":
            assumptions["fallback_marketplace_fee_pct"] = safe_float(r.get("config_value"), 0.0)
        elif key == "assumption:fallback_fulfilment_per_unit_inr":
            assumptions["fallback_fulfilment_per_unit_inr"] = safe_float(r.get("config_value"), 0.0)
        elif key == "assumption:target_inventory_cover_days":
            assumptions["target_inventory_cover_days"] = safe_float(r.get("config_value"), 30.0)
    return assumptions


class ProfitabilityEngine:
    """Computes transparent SKU-level and portfolio-level estimated profitability."""

    def __init__(self, storage: StorageAdapter) -> None:
        self.storage = storage

    def compute_profitability(self, window: DateWindow) -> Dict[str, Any]:
        """Compute SKU profitability breakdown for the specified IST DateWindow."""
        sales_rows = self.storage.get_analytics_data(
            "DAILY_SALES", start_date=window.start_date, end_date=window.end_date
        )
        sku_master_rows = self.storage.get_records("SKU_MASTER", filters={"channel": "AMAZON_IN"})
        settlement_lines = self.storage.get_analytics_data(
            "SETTLEMENT_DETAILS", start_date=window.start_date, end_date=window.end_date
        )
        ad_rows = self.storage.get_analytics_data(
            "ADVERTISING", start_date=window.start_date, end_date=window.end_date
        )
        assumptions = _load_profitability_assumptions(self.storage)

        master_by_sku: Dict[str, Dict[str, Any]] = {
            str(r.get("channel_sku") or "").strip(): r
            for r in sku_master_rows
            if r.get("channel_sku")
        }

        # Aggregate actual settlement fees by seller_sku
        actual_fees_by_sku: Dict[str, Dict[str, float]] = {}
        for line in settlement_lines:
            sku = str(line.get("seller_sku") or "").strip()
            if not sku:
                continue
            bucket = actual_fees_by_sku.setdefault(
                sku, {"marketplace_fees": 0.0, "fulfilment_charges": 0.0, "other_fees": 0.0}
            )
            amt = safe_float(line.get("amount_inr"), 0.0)
            amt_type = str(line.get("amount_type") or "").lower()
            desc = str(line.get("amount_description") or "").lower()
            if amt_type not in {"itemfees", "servicefee"} and "fee" not in desc and "commission" not in desc:
                continue
            cost_magnitude = -amt  # Settlement fees are typically negative charges -> positive cost
            if "commission" in desc or "referral" in desc or "closing" in desc:
                bucket["marketplace_fees"] += cost_magnitude
            elif "fba" in desc or "fulfill" in desc or "easyship" in desc:
                bucket["fulfilment_charges"] += cost_magnitude
            else:
                bucket["other_fees"] += cost_magnitude

        # Aggregate advertising spend by advertised_sku (only if Ads data exists)
        ad_spend_by_sku: Dict[str, float] = {}
        for ad in ad_rows:
            sku = str(ad.get("advertised_sku") or "").strip()
            if sku:
                ad_spend_by_sku[sku] = ad_spend_by_sku.get(sku, 0.0) + safe_float(
                    ad.get("spend_inr"), 0.0
                )

        # Aggregate sales & refunds per SKU
        sku_sales: Dict[str, Dict[str, Any]] = {}
        for row in sales_rows:
            sku = str(row.get("seller_sku") or "").strip()
            if not sku or sku == "__ALL__":
                continue
            entry = sku_sales.setdefault(
                sku,
                {
                    "seller_sku": sku,
                    "asin": row.get("asin"),
                    "ordered_units": 0,
                    "refund_units": 0,
                    "sales_revenue_inr": 0.0,
                    "discounts_inr": 0.0,
                    "refunds_inr": 0.0,
                },
            )
            entry["ordered_units"] += safe_int(row.get("ordered_units"), 0)
            entry["refund_units"] += safe_int(row.get("refund_units"), 0)
            entry["sales_revenue_inr"] += safe_float(row.get("ordered_product_sales_inr"), 0.0)
            entry["discounts_inr"] += safe_float(row.get("discount_amount_inr"), 0.0)
            entry["refunds_inr"] += safe_float(row.get("refund_amount_inr"), 0.0)

        sku_results: List[Dict[str, Any]] = []
        totals = {
            "sales_revenue_inr": 0.0,
            "discounts_inr": 0.0,
            "refunds_inr": 0.0,
            "net_revenue_inr": 0.0,
            "product_cost_inr": 0.0,
            "marketplace_fees_inr": 0.0,
            "fulfilment_charges_inr": 0.0,
            "advertising_cost_inr": 0.0,
            "other_attributable_costs_inr": 0.0,
            "estimated_contribution_inr": 0.0,
            "skus_with_landed_cost": 0,
            "skus_missing_landed_cost": 0,
            "revenue_covered_by_landed_cost_inr": 0.0,
        }

        for sku, s in sorted(sku_sales.items()):
            master = master_by_sku.get(sku, {})
            sales_rev = round(s["sales_revenue_inr"], 2)
            discounts = round(s["discounts_inr"], 2)
            refunds = round(s["refunds_inr"], 2)
            net_revenue = round(sales_rev - discounts - refunds, 2)
            net_units = max(0, s["ordered_units"] - s["refund_units"])

            # Manual cost assumptions from SKU_MASTER
            raw_landed = master.get("landed_cost_inr")
            has_landed_cost = raw_landed is not None and raw_landed != "" and master.get("cost_source") == "MANUAL_ADMIN"
            landed_unit_cost = safe_float(raw_landed, 0.0) if has_landed_cost else None
            pkg_unit = safe_float(master.get("packaging_cost_inr"), 0.0)
            other_unit = safe_float(master.get("other_unit_cost_inr"), 0.0)

            product_cost = round(net_units * landed_unit_cost, 2) if landed_unit_cost is not None else None
            other_attr_cost = round(net_units * (pkg_unit + other_unit), 2)

            # Actual settlement fees vs fallback assumptions
            settled = actual_fees_by_sku.get(sku)
            if settled is not None:
                marketplace_fees = round(settled["marketplace_fees"], 2)
                fulfilment_charges = round(settled["fulfilment_charges"], 2)
                other_attr_cost = round(other_attr_cost + settled["other_fees"], 2)
                fee_source = "ACTUAL_SETTLEMENT"
            elif (
                assumptions["fallback_marketplace_fee_pct"] > 0
                or assumptions["fallback_fulfilment_per_unit_inr"] > 0
            ):
                marketplace_fees = round(
                    sales_rev * (assumptions["fallback_marketplace_fee_pct"] / 100.0), 2
                )
                fulfilment_charges = round(
                    s["ordered_units"] * assumptions["fallback_fulfilment_per_unit_inr"], 2
                )
                fee_source = "ADMIN_ASSUMPTION"
            else:
                marketplace_fees = 0.0
                fulfilment_charges = 0.0
                fee_source = "UNSETTLED_PENDING"

            ad_cost = round(ad_spend_by_sku.get(sku, 0.0), 2)
            ad_source = "ADVERTISING_TAB" if sku in ad_spend_by_sku else "ADS_API_NOT_CONNECTED"

            est_contribution: Optional[float] = None
            est_margin_pct: Optional[float] = None
            if product_cost is not None:
                est_contribution = round(
                    net_revenue
                    - product_cost
                    - marketplace_fees
                    - fulfilment_charges
                    - ad_cost
                    - other_attr_cost,
                    2,
                )
                est_margin_pct = (
                    round((est_contribution / net_revenue) * 100.0, 2)
                    if net_revenue > 0
                    else 0.0
                )
                estimation_status = (
                    "ACTUAL_FEES_WITH_MANUAL_COGS"
                    if fee_source == "ACTUAL_SETTLEMENT"
                    else "ESTIMATED_WITH_MANUAL_COGS"
                )
                totals["skus_with_landed_cost"] += 1
                totals["product_cost_inr"] += product_cost
                totals["estimated_contribution_inr"] += est_contribution
                totals["revenue_covered_by_landed_cost_inr"] += net_revenue
            else:
                estimation_status = "MISSING_LANDED_COST"
                totals["skus_missing_landed_cost"] += 1

            totals["sales_revenue_inr"] += sales_rev
            totals["discounts_inr"] += discounts
            totals["refunds_inr"] += refunds
            totals["net_revenue_inr"] += net_revenue
            totals["marketplace_fees_inr"] += marketplace_fees
            totals["fulfilment_charges_inr"] += fulfilment_charges
            totals["advertising_cost_inr"] += ad_cost
            totals["other_attributable_costs_inr"] += other_attr_cost

            sku_results.append(
                {
                    "seller_sku": sku,
                    "internal_hicks_sku": master.get("internal_hicks_sku"),
                    "product_name": master.get("product_name") or sku,
                    "asin": s.get("asin") or master.get("asin"),
                    "ordered_units": s["ordered_units"],
                    "refund_units": s["refund_units"],
                    "net_units": net_units,
                    # Actual Data
                    "sales_revenue_inr": sales_rev,
                    "discounts_inr": discounts,
                    "refunds_inr": refunds,
                    "net_revenue_inr": net_revenue,
                    "marketplace_fees_inr": marketplace_fees,
                    "fulfilment_charges_inr": fulfilment_charges,
                    "advertising_cost_inr": ad_cost,
                    # Manual Assumptions
                    "landed_unit_cost_inr": landed_unit_cost,
                    "product_cost_inr": product_cost,
                    "other_attributable_costs_inr": other_attr_cost,
                    # Estimated Calculations (never actual profit)
                    "estimated_contribution_inr": est_contribution,
                    "estimated_margin_pct": est_margin_pct,
                    "is_estimated": True,
                    "estimation_status": estimation_status,
                    "data_lineage": {
                        "revenue_and_refunds": "ACTUAL_AMAZON_DATA",
                        "fees_source": fee_source,
                        "cogs_source": "MANUAL_ADMIN_ASSUMPTION" if has_landed_cost else "UNSET",
                        "ad_cost_source": ad_source,
                    },
                }
            )

        total_skus = totals["skus_with_landed_cost"] + totals["skus_missing_landed_cost"]
        cost_coverage_pct = (
            round((totals["skus_with_landed_cost"] / total_skus) * 100.0, 2)
            if total_skus > 0
            else 0.0
        )

        summary_est_contrib = (
            round(totals["estimated_contribution_inr"], 2)
            if totals["skus_with_landed_cost"] > 0
            else None
        )
        covered_rev = totals["revenue_covered_by_landed_cost_inr"]
        summary_est_margin = (
            round((summary_est_contrib / covered_rev) * 100.0, 2)
            if summary_est_contrib is not None and covered_rev > 0
            else None
        )

        return {
            "window": {
                "preset": window.preset,
                "start_date": window.start_date,
                "end_date": window.end_date,
            },
            "summary": {
                "sales_revenue_inr": round(totals["sales_revenue_inr"], 2),
                "discounts_inr": round(totals["discounts_inr"], 2),
                "refunds_inr": round(totals["refunds_inr"], 2),
                "net_revenue_inr": round(totals["net_revenue_inr"], 2),
                "product_cost_inr": round(totals["product_cost_inr"], 2),
                "marketplace_fees_inr": round(totals["marketplace_fees_inr"], 2),
                "fulfilment_charges_inr": round(totals["fulfilment_charges_inr"], 2),
                "advertising_cost_inr": round(totals["advertising_cost_inr"], 2),
                "other_attributable_costs_inr": round(totals["other_attributable_costs_inr"], 2),
                "estimated_contribution_inr": summary_est_contrib,
                "estimated_margin_pct": summary_est_margin,
                "cost_coverage_pct": cost_coverage_pct,
                "skus_with_landed_cost": totals["skus_with_landed_cost"],
                "skus_missing_landed_cost": totals["skus_missing_landed_cost"],
                "is_estimated": True,
                "disclaimer": (
                    "Estimated Contribution combines actual Amazon sales/settlement fees with "
                    "admin-entered manual landed cost assumptions and is not audited statutory profit."
                ),
            },
            "assumptions_applied": assumptions,
            "items": sorted(
                sku_results,
                key=lambda x: x["net_revenue_inr"],
                reverse=True,
            ),
        }
