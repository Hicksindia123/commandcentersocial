"""Phase 8 Automation Centre & Scheduled Job Runner verification tests."""

from __future__ import annotations

import gzip
from datetime import datetime, timedelta, timezone

import httpx
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.api.automation import get_job_runner
from app.core.config import Settings, get_settings
from app.core.security import hash_password
from app.integrations.amazon.client import AmazonSPAPIClient
from app.integrations.amazon.lwa import LWATokenManager
from app.integrations.amazon.reports import AmazonReportsEngine
from app.integrations.google_sheets.adapter import GoogleSheetsStorageAdapter
from app.integrations.google_sheets.bootstrap import bootstrap_spreadsheet
from app.integrations.google_sheets.client import GoogleSheetsClient
from app.jobs.runner import JOB_REGISTRY, AutomationJobRunner
from app.main import create_app
from app.services.time_utils import IST_TZ
from app.storage.factory import get_storage_adapter
from tests.test_phase2_google_sheets import FakeGoogleSheetsService


def _make_storage() -> GoogleSheetsStorageAdapter:
    fake = FakeGoogleSheetsService()
    client = GoogleSheetsClient("TEST_SHEET", fake)
    bootstrap_spreadsheet(client)
    return GoogleSheetsStorageAdapter(client)


def test_job_registry_daily_snapshot_and_automation_status():
    storage = _make_storage()
    yesterday_ist = (datetime.now(IST_TZ).date() - timedelta(days=1)).isoformat()

    storage.insert_records(
        "SKU_MASTER",
        [
            {
                "master_record_id": "SKU_AMAZON_IN_AMZ-DT-01",
                "internal_hicks_sku": "HICKS-DT-01",
                "channel": "AMAZON_IN",
                "channel_sku": "AMZ-DT-01",
                "product_name": "Hicks Digital Thermometer",
                "landed_cost_inr": 100.0,
                "cost_source": "MANUAL_ADMIN",
                "product_status": "ACTIVE",
                "mapping_status": "MAPPED",
                "source_updated_at": f"{yesterday_ist}T00:00:00Z",
            }
        ],
    )
    storage.insert_records(
        "DAILY_SALES",
        [
            {
                "daily_sales_uid": f"{yesterday_ist}__AMZ-DT-01",
                "date_ist": yesterday_ist,
                "seller_sku": "AMZ-DT-01",
                "ordered_units": 10,
                "shipped_units": 10,
                "order_count": 8,
                "ordered_product_sales_inr": 3000.0,
                "shipped_product_sales_inr": 3000.0,
                "discount_amount_inr": 0.0,
                "refund_units": 0,
                "refund_amount_inr": 0.0,
                "asp_inr": 300.0,
                "data_source": "ORDERS_AGG",
                "source_updated_at": f"{yesterday_ist}T20:00:00Z",
            }
        ],
    )
    # Seed one historical FAILED run & one stale run
    stale_ts = (datetime.now(timezone.utc) - timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    storage.insert_records(
        "SYNC_LOGS",
        [
            {
                "sync_log_id": "old_failed_1",
                "job_name": "orders_sync_api",
                "trigger_source": "CRON",
                "triggered_by": "render_cron",
                "started_at_utc": stale_ts,
                "finished_at_utc": stale_ts,
                "status": "FAILED",
                "records_fetched": 0,
                "records_inserted": 0,
                "records_updated": 0,
                "error_message": "Simulated transient 503",
                "source_updated_at": stale_ts,
                "last_updated_at": stale_ts,
            }
        ],
    )

    assert len(JOB_REGISTRY) == 8
    runner = AutomationJobRunner(storage=storage)

    snap_res = runner.run_job("daily_snapshot", trigger_source="CRON", triggered_by="render_cron")
    assert snap_res["status"] == "SUCCESS"
    snap_row = storage.get_record_by_id("DAILY_SNAPSHOT", yesterday_ist)
    assert snap_row is not None
    assert snap_row["ordered_sales_inr"] == 3000.0
    assert snap_row["active_sku_count"] == 1

    status = runner.get_automation_status()
    assert status["summary"]["total_jobs"] == 8
    assert status["summary"]["fresh_jobs"] == 1
    assert status["summary"]["failed_runs_count"] == 1
    jobs_map = {j["job_name"]: j for j in status["jobs"]}
    assert jobs_map["daily_snapshot"]["freshness_status"] == "FRESH"
    assert jobs_map["orders_sync_api"]["last_run_status"] == "FAILED"


def test_automation_api_rbac_manual_trigger_and_report_retry():
    storage = _make_storage()

    sample_tsv = "sku\tasin1\titem-name\tstatus\nAMZ-NEW\tB00NEW\tNew Product\tActive\n"
    gz = gzip.compress(sample_tsv.encode("utf-8"))

    def sp_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "api.amazon.com" in url:
            return httpx.Response(200, json={"access_token": "Atza|AUTO", "expires_in": 3600})
        if request.method == "POST" and url.endswith("/reports/2021-06-30/reports"):
            return httpx.Response(202, json={"reportId": "RPT_RETRY_NEW"})
        if url.endswith("/reports/2021-06-30/reports/RPT_RETRY_NEW"):
            return httpx.Response(200, json={"processingStatus": "DONE", "reportDocumentId": "DOC_RETRY_NEW"})
        if url.endswith("/reports/2021-06-30/documents/DOC_RETRY_NEW"):
            return httpx.Response(200, json={"url": "https://s3.fake/retry.gz", "compressionAlgorithm": "GZIP"})
        return httpx.Response(404)

    sp_http = httpx.Client(transport=httpx.MockTransport(sp_handler))
    dl_http = httpx.Client(transport=httpx.MockTransport(lambda _r: httpx.Response(200, content=gz)))
    mgr = LWATokenManager("cid", "csec", "Atzr|ref", http_client=sp_http)
    sp = AmazonSPAPIClient(mgr, http_client=sp_http, sleeper=lambda _s: None)
    engine = AmazonReportsEngine(sp, storage, download_client=dl_http, sleeper=lambda _s: None)
    runner = AutomationJobRunner(storage=storage, sp_client=sp, reports_engine=engine)

    # Seed a failed REPORT_JOBS entry to recover
    storage.insert_records(
        "REPORT_JOBS",
        [
            {
                "report_job_uid": "GET_MERCHANT_LISTINGS_ALL_DATA__FAILED_1",
                "report_type": "GET_MERCHANT_LISTINGS_ALL_DATA",
                "amazon_report_id": "FAILED_1",
                "amazon_processing_status": "FATAL",
                "local_pipeline_status": "FAILED",
                "retry_count": 1,
                "source_updated_at": "2026-12-11T00:00:00Z",
            }
        ],
    )

    test_settings = Settings(
        APP_SECRET_KEY=SecretStr("test-jwt-signing-secret-phase8-min-32-bytes"),
        ADMIN_EMAIL="admin@hicksindia.local",
        ADMIN_PASSWORD_HASH=SecretStr(hash_password("AdminPass!123")),
        VIEWER_EMAIL="management@hicksindia.local",
        VIEWER_PASSWORD_HASH=SecretStr(hash_password("ViewerPass!123")),
    )

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_storage_adapter] = lambda: storage
    app.dependency_overrides[get_job_runner] = lambda: runner
    client = TestClient(app)

    v_token = client.post(
        "/api/v1/auth/login",
        json={"email": "management@hicksindia.local", "password": "ViewerPass!123"},
    ).json()["access_token"]
    a_token = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@hicksindia.local", "password": "AdminPass!123"},
    ).json()["access_token"]

    v_headers = {"Authorization": f"Bearer {v_token}"}
    a_headers = {"Authorization": f"Bearer {a_token}"}

    # Viewer can read status, cannot run jobs or retry reports
    assert client.get("/api/v1/automation/status", headers=v_headers).status_code == 200
    assert (
        client.post("/api/v1/automation/jobs/daily_snapshot/run", headers=v_headers).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/automation/reports/GET_MERCHANT_LISTINGS_ALL_DATA__FAILED_1/retry",
            headers=v_headers,
        ).status_code
        == 403
    )

    # Admin can run jobs and retry failed reports
    run_resp = client.post("/api/v1/automation/jobs/daily_snapshot/run", headers=a_headers)
    assert run_resp.status_code == 200
    assert run_resp.json()["status"] == "SUCCESS"

    retry_resp = client.post(
        "/api/v1/automation/reports/GET_MERCHANT_LISTINGS_ALL_DATA__FAILED_1/retry",
        headers=a_headers,
    )
    assert retry_resp.status_code == 200
    assert retry_resp.json()["status"] == "WRITTEN"
    assert retry_resp.json()["rows_parsed"] == 1
