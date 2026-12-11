"""Admin-only routes for SKU Master mapping, Landed Costs, and Profitability Assumptions."""

from __future__ import annotations

import json
import uuid
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from app.analytics.profitability_engine import _load_profitability_assumptions
from app.core.security import AuthenticatedUser, require_role
from app.services.sync_helpers import write_sync_log
from app.services.time_utils import utc_now_iso
from app.storage.factory import get_storage_adapter
from app.storage.interface import StorageAdapter

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])
_require_admin = require_role("admin")


class SkuMasterUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    internal_hicks_sku: Optional[str] = Field(default=None, max_length=120)
    product_name: Optional[str] = Field(default=None, max_length=300)
    category: Optional[str] = Field(default=None, max_length=120)
    brand: Optional[str] = Field(default=None, max_length=120)
    landed_cost_inr: Optional[float] = Field(default=None, ge=0.0)
    packaging_cost_inr: Optional[float] = Field(default=None, ge=0.0)
    other_unit_cost_inr: Optional[float] = Field(default=None, ge=0.0)
    product_status: Optional[str] = Field(
        default=None, pattern="^(ACTIVE|INACTIVE|DISCONTINUED)$"
    )
    channel_mappings: Optional[Dict[str, Any]] = None


class ProfitabilityAssumptionsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fallback_marketplace_fee_pct: float = Field(ge=0.0, le=60.0)
    fallback_fulfilment_per_unit_inr: float = Field(ge=0.0, le=5000.0)
    target_inventory_cover_days: float = Field(ge=7.0, le=180.0)


@router.get("/sku-master")
def list_sku_master(
    mapping_status: Optional[str] = Query(default=None, pattern="^(MAPPED|UNMAPPED)$"),
    channel: Optional[str] = Query(default=None),
    _admin: AuthenticatedUser = Depends(_require_admin),
    storage: StorageAdapter = Depends(get_storage_adapter),
) -> Dict[str, Any]:
    """List SKU Master rows (filterable to UNMAPPED for the Exception Queue)."""
    filters: Dict[str, Any] = {}
    if mapping_status:
        filters["mapping_status"] = mapping_status
    if channel:
        filters["channel"] = channel
    rows = storage.get_records("SKU_MASTER", filters=filters or None)
    unmapped_count = sum(1 for r in rows if r.get("mapping_status") == "UNMAPPED")
    return {"count": len(rows), "unmapped_count": unmapped_count, "items": rows}


@router.put("/sku-master/{master_record_id}")
def update_sku_master(
    master_record_id: str,
    payload: SkuMasterUpdateRequest,
    admin: AuthenticatedUser = Depends(_require_admin),
    storage: StorageAdapter = Depends(get_storage_adapter),
) -> Dict[str, Any]:
    """Manually map an internal_hicks_sku, set landed costs, or add Flipkart/Zepto mappings."""
    existing = storage.get_record_by_id("SKU_MASTER", master_record_id)
    if not existing:
        raise HTTPException(status_code=404, detail="SKU Master record not found.")

    now_ts = utc_now_iso()
    updated = dict(existing)

    if payload.internal_hicks_sku is not None:
        cleaned_sku = payload.internal_hicks_sku.strip()
        updated["internal_hicks_sku"] = cleaned_sku or None
        updated["mapping_status"] = "MAPPED" if cleaned_sku else "UNMAPPED"

    if payload.product_name is not None:
        updated["product_name"] = payload.product_name.strip()
    if payload.category is not None:
        updated["category"] = payload.category.strip() or None
    if payload.brand is not None:
        updated["brand"] = payload.brand.strip() or None

    if payload.landed_cost_inr is not None:
        updated["landed_cost_inr"] = round(payload.landed_cost_inr, 2)
        updated["cost_source"] = "MANUAL_ADMIN"
    if payload.packaging_cost_inr is not None:
        updated["packaging_cost_inr"] = round(payload.packaging_cost_inr, 2)
    if payload.other_unit_cost_inr is not None:
        updated["other_unit_cost_inr"] = round(payload.other_unit_cost_inr, 2)
    if payload.product_status is not None:
        updated["product_status"] = payload.product_status

    if payload.channel_mappings is not None:
        try:
            current_map = json.loads(updated.get("channel_mappings_json") or "{}")
        except ValueError:
            current_map = {}
        current_map.update(payload.channel_mappings)
        updated["channel_mappings_json"] = json.dumps(current_map, separators=(",", ":"))

    updated["source_updated_at"] = now_ts
    updated["last_updated_at"] = now_ts
    storage.update_records("SKU_MASTER", [updated])

    write_sync_log(
        storage=storage,
        sync_log_id=f"audit_sku_{uuid.uuid4().hex[:12]}",
        job_name="admin_sku_master_update",
        trigger_source="MANUAL_API",
        triggered_by=admin.email,
        started_at=now_ts,
        status="SUCCESS",
        records_fetched=1,
        records_inserted=0,
        records_updated=1,
        checkpoint_after=master_record_id,
    )
    return updated


@router.get("/profitability-assumptions")
def get_profitability_assumptions(
    _admin: AuthenticatedUser = Depends(_require_admin),
    storage: StorageAdapter = Depends(get_storage_adapter),
) -> Dict[str, Any]:
    return {
        "assumptions": _load_profitability_assumptions(storage),
        "note": "Fallback assumptions apply only when actual settlement fees are not yet settled.",
    }


@router.put("/profitability-assumptions")
def update_profitability_assumptions(
    payload: ProfitabilityAssumptionsRequest,
    admin: AuthenticatedUser = Depends(_require_admin),
    storage: StorageAdapter = Depends(get_storage_adapter),
) -> Dict[str, Any]:
    now_ts = utc_now_iso()
    rows = [
        {
            "config_key": "assumption:fallback_marketplace_fee_pct",
            "config_group": "PROFITABILITY",
            "config_value": str(round(payload.fallback_marketplace_fee_pct, 2)),
            "value_type": "FLOAT",
            "description": "Fallback marketplace referral fee % for unsettled orders",
            "updated_by": admin.email,
            "source_updated_at": now_ts,
            "last_updated_at": now_ts,
        },
        {
            "config_key": "assumption:fallback_fulfilment_per_unit_inr",
            "config_group": "PROFITABILITY",
            "config_value": str(round(payload.fallback_fulfilment_per_unit_inr, 2)),
            "value_type": "FLOAT",
            "description": "Fallback fulfilment fee per unit (INR) for unsettled orders",
            "updated_by": admin.email,
            "source_updated_at": now_ts,
            "last_updated_at": now_ts,
        },
        {
            "config_key": "assumption:target_inventory_cover_days",
            "config_group": "PROFITABILITY",
            "config_value": str(round(payload.target_inventory_cover_days, 1)),
            "value_type": "FLOAT",
            "description": "Target days of inventory cover for replenishment suggestions",
            "updated_by": admin.email,
            "source_updated_at": now_ts,
            "last_updated_at": now_ts,
        },
    ]
    storage.upsert_records("CONFIG", rows)

    write_sync_log(
        storage=storage,
        sync_log_id=f"audit_cfg_{uuid.uuid4().hex[:12]}",
        job_name="admin_profitability_assumptions_update",
        trigger_source="MANUAL_API",
        triggered_by=admin.email,
        started_at=now_ts,
        status="SUCCESS",
        records_fetched=len(rows),
        records_inserted=0,
        records_updated=len(rows),
    )
    return {"updated": True, "assumptions": payload.model_dump()}
