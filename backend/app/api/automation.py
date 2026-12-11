"""Automation Centre API routes for job status, manual runs, and report retries."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException

from app.core.security import AuthenticatedUser, get_current_user, require_role
from app.integrations.amazon.exceptions import AmazonSPAPIError
from app.integrations.amazon.factory import get_sp_api_client
from app.jobs.runner import JOB_REGISTRY, AutomationJobRunner
from app.storage.factory import get_storage_adapter
from app.storage.interface import StorageAdapter

router = APIRouter(prefix="/api/v1/automation", tags=["automation"])
_require_admin = require_role("admin")


def get_job_runner(
    storage: StorageAdapter = Depends(get_storage_adapter),
) -> AutomationJobRunner:
    return AutomationJobRunner(storage=storage, sp_client=get_sp_api_client())


@router.get("/status")
def get_automation_status(
    _user: AuthenticatedUser = Depends(get_current_user),
    runner: AutomationJobRunner = Depends(get_job_runner),
) -> Dict[str, Any]:
    """Return scheduled sync status, next run, failures, imported counts, and report jobs."""
    return runner.get_automation_status()


@router.post("/jobs/{job_name}/run")
def trigger_job_now(
    job_name: str,
    admin: AuthenticatedUser = Depends(_require_admin),
    runner: AutomationJobRunner = Depends(get_job_runner),
) -> Dict[str, Any]:
    """Manually trigger an Automation Centre job immediately (Admin only)."""
    if job_name not in JOB_REGISTRY:
        raise HTTPException(status_code=404, detail=f"Unknown job '{job_name}'.")
    try:
        return runner.run_job(
            job_name=job_name,
            trigger_source="MANUAL_API",
            triggered_by=admin.email,
        )
    except (AmazonSPAPIError, RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/reports/{report_job_uid}/retry")
def retry_report_job(
    report_job_uid: str,
    admin: AuthenticatedUser = Depends(_require_admin),
    runner: AutomationJobRunner = Depends(get_job_runner),
) -> Dict[str, Any]:
    """Retry or resume a failed/pending REPORT_JOBS entry (Admin only)."""
    try:
        return runner.retry_report_job(report_job_uid=report_job_uid, triggered_by=admin.email)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (AmazonSPAPIError, RuntimeError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
