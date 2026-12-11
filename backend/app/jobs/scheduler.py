"""Optional in-process APScheduler wiring (enabled via SCHEDULER_ENABLED=true)."""

from __future__ import annotations

import logging
from typing import Optional

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from app.integrations.amazon.factory import get_sp_api_client
from app.jobs.runner import JOB_REGISTRY, AutomationJobRunner
from app.storage.factory import get_storage_adapter

logger = logging.getLogger("hicks_command_centre.scheduler")


def start_background_scheduler() -> Optional[BackgroundScheduler]:
    """Start background scheduler for all registered sync jobs."""
    scheduler = BackgroundScheduler(timezone="UTC")
    storage = get_storage_adapter()
    sp_client = get_sp_api_client()
    runner = AutomationJobRunner(storage=storage, sp_client=sp_client)

    for spec in JOB_REGISTRY.values():
        trigger = CronTrigger.from_crontab(spec.cron_expression, timezone="UTC")
        scheduler.add_job(
            runner.run_job,
            trigger=trigger,
            kwargs={
                "job_name": spec.job_name,
                "trigger_source": "CRON",
                "triggered_by": "apscheduler",
            },
            id=spec.job_name,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )

    scheduler.start()
    logger.info("Started APScheduler with %d registered jobs.", len(JOB_REGISTRY))
    return scheduler
