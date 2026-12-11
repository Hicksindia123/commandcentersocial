"""Authenticated Management Analytics API routes (Modules 1-8 & Alerts)."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict

from app.analytics.date_ranges import DateWindow, resolve_date_window
from app.analytics.kpi_engine import AnalyticsEngine
from app.core.security import AuthenticatedUser, get_current_user
from app.services.time_utils import utc_now_iso
from app.storage.factory import get_storage_adapter
from app.storage.interface import StorageAdapter

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])


def _resolve_window_or_422(
    preset: str, start_date: Optional[str], end_date: Optional[str]
) -> DateWindow:
    try:
        return resolve_date_window(preset=preset, custom_start=start_date, custom_end=end_date)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc


@router.get("/overview")
def get_overview(
    preset: str = Query(default="last_30_days"),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    _user: AuthenticatedUser = Depends(get_current_user),
    storage: StorageAdapter = Depends(get_storage_adapter),
) -> Dict[str, Any]:
    window = _resolve_window_or_422(preset, start_date, end_date)
    return AnalyticsEngine(storage).get_executive_overview(window)


@router.get("/sales")
def get_sales(
    preset: str = Query(default="last_30_days"),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    granularity: str = Query(default="daily", pattern="^(daily|weekly|monthly|yearly)$"),
    _user: AuthenticatedUser = Depends(get_current_user),
    storage: StorageAdapter = Depends(get_storage_adapter),
) -> Dict[str, Any]:
    window = _resolve_window_or_422(preset, start_date, end_date)
    return AnalyticsEngine(storage).get_sales_intelligence(window, granularity=granularity)


@router.get("/products")
def get_products(
    preset: str = Query(default="last_30_days"),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    _user: AuthenticatedUser = Depends(get_current_user),
    storage: StorageAdapter = Depends(get_storage_adapter),
) -> Dict[str, Any]:
    window = _resolve_window_or_422(preset, start_date, end_date)
    return AnalyticsEngine(storage).get_product_intelligence(window)


@router.get("/profitability")
def get_profitability(
    preset: str = Query(default="last_30_days"),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    _user: AuthenticatedUser = Depends(get_current_user),
    storage: StorageAdapter = Depends(get_storage_adapter),
) -> Dict[str, Any]:
    window = _resolve_window_or_422(preset, start_date, end_date)
    return AnalyticsEngine(storage).profitability.compute_profitability(window)


@router.get("/inventory")
def get_inventory(
    _user: AuthenticatedUser = Depends(get_current_user),
    storage: StorageAdapter = Depends(get_storage_adapter),
) -> Dict[str, Any]:
    return AnalyticsEngine(storage).get_inventory_intelligence()


@router.get("/returns")
def get_returns(
    preset: str = Query(default="last_30_days"),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    _user: AuthenticatedUser = Depends(get_current_user),
    storage: StorageAdapter = Depends(get_storage_adapter),
) -> Dict[str, Any]:
    window = _resolve_window_or_422(preset, start_date, end_date)
    return AnalyticsEngine(storage).get_returns_intelligence(window)


@router.get("/settlements")
def get_settlements(
    preset: str = Query(default="last_30_days"),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    settlement_id: Optional[str] = Query(default=None),
    _user: AuthenticatedUser = Depends(get_current_user),
    storage: StorageAdapter = Depends(get_storage_adapter),
) -> Dict[str, Any]:
    window = _resolve_window_or_422(preset, start_date, end_date)
    return AnalyticsEngine(storage).get_settlement_reconciliation(
        window, settlement_id=settlement_id
    )


@router.get("/advertising")
def get_advertising(
    preset: str = Query(default="last_30_days"),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    _user: AuthenticatedUser = Depends(get_current_user),
    storage: StorageAdapter = Depends(get_storage_adapter),
) -> Dict[str, Any]:
    window = _resolve_window_or_422(preset, start_date, end_date)
    return AnalyticsEngine(storage).get_advertising_intelligence(window)


@router.get("/alerts")
def get_alerts(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    _user: AuthenticatedUser = Depends(get_current_user),
    storage: StorageAdapter = Depends(get_storage_adapter),
) -> Dict[str, Any]:
    filters = {"status": status_filter} if status_filter else None
    rows = storage.get_records("ALERTS", filters=filters)
    rows_sorted = sorted(rows, key=lambda r: str(r.get("last_updated_at") or ""), reverse=True)
    return {"count": len(rows_sorted), "items": rows_sorted}


class AlertStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str


@router.patch("/alerts/{alert_id}")
def update_alert_status(
    alert_id: str,
    body: AlertStatusUpdate,
    _user: AuthenticatedUser = Depends(get_current_user),
    storage: StorageAdapter = Depends(get_storage_adapter),
) -> Dict[str, Any]:
    if body.status not in {"OPEN", "ACKNOWLEDGED", "RESOLVED"}:
        raise HTTPException(status_code=422, detail="Invalid alert status.")
    existing = storage.get_record_by_id("ALERTS", alert_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Alert not found.")
    existing["status"] = body.status
    existing["last_updated_at"] = utc_now_iso()
    storage.update_records("ALERTS", [existing])
    return existing
