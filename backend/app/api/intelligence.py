"""AI Business Intelligence & Daily Management Briefing API routes."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from app.core.security import AuthenticatedUser, get_current_user
from app.intelligence.ai_assistant import ReadOnlyAIBusinessIntelligence
from app.intelligence.briefing import DailyBriefingService
from app.storage.factory import get_storage_adapter
from app.storage.interface import StorageAdapter

router = APIRouter(prefix="/api/v1/intelligence", tags=["intelligence"])


class AskQuestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=2, max_length=500)
    preset: str = Field(default="last_30_days")
    start_date: Optional[str] = None
    end_date: Optional[str] = None


@router.post("/ask")
def ask_ai_bi(
    payload: AskQuestionRequest,
    _user: AuthenticatedUser = Depends(get_current_user),
    storage: StorageAdapter = Depends(get_storage_adapter),
) -> Dict[str, Any]:
    """Read-only AI BI query grounded in backend analytics."""
    try:
        return ReadOnlyAIBusinessIntelligence(storage).ask(
            question=payload.question,
            preset=payload.preset,
            start_date=payload.start_date,
            end_date=payload.end_date,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/briefing")
def get_daily_briefing(
    _user: AuthenticatedUser = Depends(get_current_user),
    storage: StorageAdapter = Depends(get_storage_adapter),
) -> Dict[str, Any]:
    """Generate Daily Management Briefing JSON."""
    return DailyBriefingService(storage).generate_briefing()


@router.get("/briefing/export")
def export_daily_briefing(
    format: str = Query(default="pdf", pattern="^(pdf|xlsx)$"),
    _user: AuthenticatedUser = Depends(get_current_user),
    storage: StorageAdapter = Depends(get_storage_adapter),
) -> Response:
    """Export Daily Management Briefing as downloadable PDF or Excel (.xlsx)."""
    svc = DailyBriefingService(storage)
    briefing = svc.generate_briefing()
    date_tag = briefing["briefing_date_ist"]

    if format == "xlsx":
        content = svc.export_excel(briefing)
        return Response(
            content=content,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f'attachment; filename="hicks-daily-briefing-{date_tag}.xlsx"'
            },
        )

    content = svc.export_pdf(briefing)
    return Response(
        content=content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="hicks-daily-briefing-{date_tag}.pdf"'
        },
    )
