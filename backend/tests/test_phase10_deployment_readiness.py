"""Phase 10 Deployment Readiness & Full End-to-End Backend Lifecycle Tests."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from pydantic import SecretStr
import yaml

from app.api.automation import get_job_runner
from app.core.config import Settings, get_settings
from app.core.security import hash_password
from app.integrations.google_sheets.adapter import GoogleSheetsStorageAdapter
from app.integrations.google_sheets.bootstrap import bootstrap_spreadsheet
from app.integrations.google_sheets.client import GoogleSheetsClient
from app.jobs.runner import JOB_REGISTRY, AutomationJobRunner
from app.main import create_app
from app.services.sales_aggregator import DailySalesAggregator
from app.services.time_utils import IST_TZ
from app.storage.factory import get_storage_adapter
from tests.test_phase2_google_sheets import FakeGoogleSheetsService

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_render_yaml_and_github_workflows_and_env_example():
    render_cfg = yaml.safe_load((REPO_ROOT / "render.yaml").read_text(encoding="utf-8"))
    services = render_cfg["services"]
    web_services = [s for s in services if s["type"] == "web"]
    cron_services = [s for s in services if s["type"] == "cron"]

    assert len(web_services) == 1
    web = web_services[0]
    assert web["healthCheckPath"] == "/health"
    assert web["rootDir"] == "backend"

    # Verify all cron commands reference valid JOB_REGISTRY names
    assert len(cron_services) == len(JOB_REGISTRY)
    cron_jobs_covered = set()
    for cron in cron_services:
        cmd = cron["startCommand"]
        assert cmd.startswith("python -m app.jobs.run_job ")
        job_name = cmd.split()[-1]
        assert job_name in JOB_REGISTRY
        cron_jobs_covered.add(job_name)
    assert cron_jobs_covered == set(JOB_REGISTRY.keys())

    # Workflows parse & enforce secret scan
    deploy_wf_text = (REPO_ROOT / ".github" / "workflows" / "deploy-frontend.yml").read_text(
        encoding="utf-8"
    )
    deploy_wf = yaml.safe_load(deploy_wf_text)
    assert "build_and_verify" in deploy_wf["jobs"]
    assert "deploy" in deploy_wf["jobs"]
    assert "npx tsc -b" in deploy_wf_text
    assert "npm run lint" in deploy_wf_text
    assert "npm run build" in deploy_wf_text
    assert "AMAZON_LWA_CLIENT_SECRET" in deploy_wf_text  # in grep secret scan

    ci_wf = yaml.safe_load(
        (REPO_ROOT / ".github" / "workflows" / "ci-backend.yml").read_text(encoding="utf-8")
    )
    assert "pytest" in ci_wf["jobs"]

    # .env.example placeholders
    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    for req_var in (
        "AMAZON_LWA_CLIENT_ID=",
        "AMAZON_LWA_CLIENT_SECRET=",
        "AMAZON_LWA_REFRESH_TOKEN=",
        "AMAZON_SP_API_ENDPOINT=https://sellingpartnerapi-eu.amazon.com",
        "AMAZON_MARKETPLACE_ID=A21TJRUUN4KGV",
        "GOOGLE_SERVICE_ACCOUNT_JSON=",
        "GOOGLE_SPREADSHEET_ID=",
        "APP_SECRET_KEY=",
        "FRONTEND_ORIGIN=",
    ):
        assert req_var in env_example

    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "Amazon Seller SP API Keys.txt" in gitignore
    assert ".env" in gitignore


def test_full_end_to_end_backend_portal_lifecycle_and_historical_retention():
    fake_sheets = FakeGoogleSheetsService()
    client_gs = GoogleSheetsClient("TEST_SHEET", fake_sheets)
    bootstrap_spreadsheet(client_gs)
    storage = GoogleSheetsStorageAdapter(client_gs)

    today_ist = datetime.now(IST_TZ).date()
    yesterday_ist = (today_ist - timedelta(days=1)).isoformat()
    historical_ist = (today_ist - timedelta(days=45)).isoformat()

    # Seed historical DAILY_SNAPSHOT from 45 days ago -> must never be overwritten!
    storage.insert_records(
        "DAILY_SNAPSHOT",
        [
            {
                "snapshot_date_ist": historical_ist,
                "ordered_sales_inr": 9999.0,
                "shipped_sales_inr": 9999.0,
                "units_ordered": 30,
                "order_count": 25,
                "aov_inr": 399.96,
                "returns_units": 0,
                "refunds_inr": 0.0,
                "return_rate_pct": 0.0,
                "net_settlement_inr": 8500.0,
                "active_sku_count": 2,
                "low_stock_sku_count": 0,
                "source_updated_at": f"{historical_ist}T23:59:00Z",
            }
        ],
    )

    storage.insert_records(
        "SKU_MASTER",
        [
            {
                "master_record_id": "SKU_AMAZON_IN_AMZ-DT-01",
                "internal_hicks_sku": "HICKS-DT-01",
                "channel": "AMAZON_IN",
                "channel_sku": "AMZ-DT-01",
                "asin": "B00DT01",
                "product_name": "Hicks Digital Thermometer",
                "category": "Thermometers",
                "landed_cost_inr": 100.0,
                "cost_source": "MANUAL_ADMIN",
                "product_status": "ACTIVE",
                "mapping_status": "MAPPED",
                "source_updated_at": f"{yesterday_ist}T00:00:00Z",
            }
        ],
    )

    storage.insert_records(
        "ORDER_ITEMS",
        [
            {
                "order_item_uid": "408-E2E-1__1",
                "amazon_order_id": "408-E2E-1",
                "order_item_id": "1",
                "purchase_date_ist": yesterday_ist,
                "order_status": "Shipped",
                "seller_sku": "AMZ-DT-01",
                "asin": "B00DT01",
                "internal_hicks_sku": "HICKS-DT-01",
                "quantity_ordered": 12,
                "quantity_shipped": 12,
                "item_price_amount": 3600.0,
                "promotion_discount_amount": 0.0,
                "currency": "INR",
                "source_updated_at": f"{yesterday_ist}T12:00:00Z",
            }
        ],
    )

    # Aggregate DAILY_SALES + run daily_snapshot
    agg = DailySalesAggregator(storage).rebuild_daily_sales(
        start_date=yesterday_ist, end_date=yesterday_ist
    )
    assert agg.inserted_count == 1

    runner = AutomationJobRunner(storage=storage)
    runner.run_job("daily_snapshot", trigger_source="CRON", triggered_by="e2e_test")

    # Historical snapshot preserved alongside yesterday's new snapshot
    all_snapshots = storage.get_records("DAILY_SNAPSHOT")
    assert len(all_snapshots) == 2
    assert storage.get_record_by_id("DAILY_SNAPSHOT", historical_ist)["ordered_sales_inr"] == 9999.0
    assert storage.get_record_by_id("DAILY_SNAPSHOT", yesterday_ist)["ordered_sales_inr"] == 3600.0

    # Exercise full FastAPI surface
    test_settings = Settings(
        APP_SECRET_KEY=SecretStr("test-jwt-signing-secret-phase10-min-32-bytes"),
        ADMIN_EMAIL="admin@hicksindia.local",
        ADMIN_PASSWORD_HASH=SecretStr(hash_password("AdminPass!123")),
    )
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_storage_adapter] = lambda: storage
    app.dependency_overrides[get_job_runner] = lambda: runner
    client = TestClient(app)

    assert client.get("/health").status_code == 200
    assert client.get("/api/v1/system/connectivity").status_code == 200

    token = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@hicksindia.local", "password": "AdminPass!123"},
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    for path in (
        "/api/v1/auth/me",
        "/api/v1/analytics/overview?preset=last_7_days",
        "/api/v1/analytics/sales?preset=last_7_days",
        "/api/v1/analytics/products?preset=last_7_days",
        "/api/v1/analytics/profitability?preset=last_7_days",
        "/api/v1/analytics/inventory",
        "/api/v1/analytics/returns?preset=last_7_days",
        "/api/v1/analytics/settlements?preset=last_7_days",
        "/api/v1/analytics/advertising",
        "/api/v1/analytics/alerts",
        "/api/v1/admin/sku-master",
        "/api/v1/admin/profitability-assumptions",
        "/api/v1/automation/status",
        "/api/v1/intelligence/briefing",
        "/api/v1/intelligence/briefing/export?format=pdf",
        "/api/v1/intelligence/briefing/export?format=xlsx",
    ):
        resp = client.get(path, headers=headers)
        assert resp.status_code == 200, f"GET {path} failed with {resp.status_code}"

    ask = client.post(
        "/api/v1/intelligence/ask",
        headers=headers,
        json={"question": "Which SKUs generated the highest sales?", "preset": "last_7_days"},
    )
    assert ask.status_code == 200
    assert "AMZ-DT-01" in ask.json()["answer"]
