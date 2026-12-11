"""Headless CLI entrypoint for Render Cron Jobs (`python -m app.jobs.run_job <job_name>`)."""

from __future__ import annotations

import argparse
import json
import sys

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.integrations.amazon.factory import get_sp_api_client
from app.jobs.runner import JOB_REGISTRY, AutomationJobRunner
from app.storage.factory import get_storage_adapter


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a HICKS Command Centre sync job.")
    parser.add_argument(
        "job_name",
        choices=list(JOB_REGISTRY.keys()),
        help="Registered job name to execute.",
    )
    parser.add_argument(
        "--trigger-source",
        default="CRON",
        help="Trigger source marker for SYNC_LOGS (default: CRON).",
    )
    args = parser.parse_args()

    settings = get_settings()
    configure_logging(settings.LOG_LEVEL)
    storage = get_storage_adapter()
    sp_client = get_sp_api_client()
    runner = AutomationJobRunner(storage=storage, sp_client=sp_client)

    result = runner.run_job(
        job_name=args.job_name,
        trigger_source=args.trigger_source,
        triggered_by="render_cron",
    )
    print(json.dumps(result, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
