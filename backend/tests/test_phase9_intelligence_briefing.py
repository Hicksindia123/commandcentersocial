"""Phase 9 AI Business Intelligence & Daily Management Briefing verification tests."""

from __future__ import annotations

import io
from datetime import datetime, timedelta

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pydantic import SecretStr

from app.core.config import Settings, get_settings
from app.core.security import hash_password
from app.integrations.google_sheets.adapter import GoogleSheetsStorageAdapter
from app.integrations.google_sheets.bootstrap import bootstrap_spreadsheet
from app.integrations.google_sheets.client import GoogleSheetsClient
from app.intelligence.ai_assistant import ReadOnlyAIBusinessIntelligence
from app.intelligence.briefing import DailyBriefingService
from app.main import create_app
from app.services.time_utils import IST_TZ
from app.storage.factory import get_storage_adapter
from tests.test_phase2_google_sheets import FakeGoogleSheetsService


def _seed_intelligence_storage() -> GoogleSheetsStorageAdapter:
    fake = FakeGoogleSheetsService()
    client = GoogleSheetsClient("TEST_SHEET", fake)
    bootstrap_spreadsheet(client)
    storage = GoogleSheetsStorageAdapter(client)

    today_ist = datetime.now(IST_TZ).date()
    y_str = (today_ist - timedelta(days=1)).isoformat()
    d2_str = (today_ist - timedelta(days=2)).isoformat()

    storage.insert_records(
        "SKU_MASTER",
        [
            {
                "master_record_id": "SKU_AMAZON_IN_AMZ-DT-01",
                "internal_hicks_sku": "HICKS-DT-01",
                "channel": "AMAZON_IN",
                "channel_sku": "AMZ-DT-01",
                "asin": "B00DT01",
                "product_name": "Hicks Digital Thermometer ₹ — Model",
                "landed_cost_inr": 100.0,
                "cost_source": "MANUAL_ADMIN",
                "product_status": "ACTIVE",
                "mapping_status": "MAPPED",
                "source_updated_at": f"{d2_str}T00:00:00Z",
            },
            {
                "master_record_id": "SKU_AMAZON_IN_AMZ-UNMAP-9",
                "channel": "AMAZON_IN",
                "channel_sku": "AMZ-UNMAP-9",
                "product_name": "Unmapped Test SKU",
                "cost_source": "UNSET",
                "product_status": "ACTIVE",
                "mapping_status": "UNMAPPED",
                "source_updated_at": f"{d2_str}T00:00:00Z",
            },
        ],
    )

    storage.insert_records(
        "DAILY_SALES",
        [
            {
                "daily_sales_uid": f"{d2_str}__AMZ-DT-01",
                "date_ist": d2_str,
                "seller_sku": "AMZ-DT-01",
                "ordered_units": 20,
                "shipped_units": 20,
                "order_count": 15,
                "ordered_product_sales_inr": 6000.0,
                "shipped_product_sales_inr": 6000.0,
                "discount_amount_inr": 0.0,
                "refund_units": 0,
                "refund_amount_inr": 0.0,
                "asp_inr": 300.0,
                "data_source": "ORDERS_AGG",
                "source_updated_at": f"{d2_str}T23:00:00Z",
            },
            {
                "daily_sales_uid": f"{y_str}__AMZ-DT-01",
                "date_ist": y_str,
                "seller_sku": "AMZ-DT-01",
                "ordered_units": 10,
                "shipped_units": 10,
                "order_count": 8,
                "ordered_product_sales_inr": 3000.0,
                "shipped_product_sales_inr": 3000.0,
                "discount_amount_inr": 0.0,
                "refund_units": 2,
                "refund_amount_inr": 600.0,
                "asp_inr": 300.0,
                "data_source": "ORDERS_AGG",
                "source_updated_at": f"{y_str}T23:00:00Z",
            },
        ],
    )

    storage.insert_records(
        "RETURNS",
        [
            {
                "return_uid": "RET_BI_1",
                "amazon_order_id": "408-BI-1",
                "return_date_utc": f"{y_str}T10:00:00Z",
                "return_date_ist": y_str,
                "seller_sku": "AMZ-DT-01",
                "quantity": 4,
                "return_reason": "DEFECTIVE",
                "source_updated_at": f"{y_str}T10:00:00Z",
            }
        ],
    )

    storage.insert_records(
        "INVENTORY",
        [
            {
                "inventory_uid": "AMZ-DT-01__AFN",
                "seller_sku": "AMZ-DT-01",
                "fulfilment_channel": "AFN",
                "available_qty": 8,
                "reserved_qty": 1,
                "inbound_working_qty": 0,
                "inbound_shipped_qty": 0,
                "inbound_receiving_qty": 0,
                "avg_daily_sales_30d": 2.0,
                "estimated_doi_days": 4.0,
                "stockout_risk_level": "CRITICAL",
                "source_updated_at": f"{y_str}T12:00:00Z",
            }
        ],
    )

    storage.insert_records(
        "SETTLEMENTS",
        [
            {
                "settlement_id": "SET_VAR_1",
                "settlement_start_date_utc": f"{d2_str}T00:00:00Z",
                "settlement_end_date_utc": f"{y_str}T23:59:59Z",
                "processing_status": "CLOSED",
                "net_settlement_amount_inr": 2500.0,
                "currency": "INR",
                "reconciliation_status": "VARIANCE_FOUND",
                "source_updated_at": f"{y_str}T23:59:59Z",
            }
        ],
    )

    return storage


def test_ai_bi_all_intents_and_read_only_guardrail():
    storage = _seed_intelligence_storage()
    ai = ReadOnlyAIBusinessIntelligence(storage)

    # Read-only guardrail rejects SQL / mutations without modifying sheets
    orders_before = len(storage.get_records("DAILY_SALES"))
    rej = ai.ask("DELETE FROM ORDERS; update price to 10 INR")
    assert rej["intent"] == "write_rejected"
    assert rej["read_only_guaranteed"] is True
    assert len(storage.get_records("DAILY_SALES")) == orders_before

    questions_and_intents = [
        ("Why did sales decline?", "sales_decline"),
        ("Which SKUs generated the highest sales?", "top_skus"),
        ("Which products have high return rates?", "high_returns"),
        ("Which SKUs may run out of stock?", "stockout_risk"),
        ("Which products have declining performance?", "declining_products"),
        ("What is estimated profitability?", "profitability"),
        ("Which products need management attention?", "needs_attention"),
        ("How is this month performing against last month?", "mtd_vs_last_month"),
    ]
    for q, expected_intent in questions_and_intents:
        resp = ai.ask(q, preset="last_7_days")
        assert resp["intent"] == expected_intent
        assert resp["read_only_guaranteed"] is True
        assert resp["reporting_period"] is not None
        assert len(resp["data_limitations"]) >= 1
        assert resp["answer"]


def test_daily_briefing_pdf_excel_exports_and_api_routes():
    storage = _seed_intelligence_storage()
    briefing_svc = DailyBriefingService(storage)
    briefing = briefing_svc.generate_briefing()

    assert briefing["yesterday_sales"]["ordered_sales_inr"] == 3000.0
    assert len(briefing["inventory_alerts"]) == 1
    assert len(briefing["return_alerts"]) == 1
    assert len(briefing["settlement_issues"]) == 1
    assert len(briefing["suggested_management_actions"]) >= 3

    xlsx_bytes = briefing_svc.export_excel(briefing)
    wb = load_workbook(io.BytesIO(xlsx_bytes))
    assert set(wb.sheetnames) == {"Executive Summary", "Products", "Alerts & Settlements"}

    pdf_bytes = briefing_svc.export_pdf(briefing)
    assert pdf_bytes.startswith(b"%PDF")
    assert len(pdf_bytes) > 500

    test_settings = Settings(
        APP_SECRET_KEY=SecretStr("test-jwt-signing-secret-phase9-min-32-bytes"),
        VIEWER_EMAIL="management@hicksindia.local",
        VIEWER_PASSWORD_HASH=SecretStr(hash_password("ViewerPass!123")),
    )
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_storage_adapter] = lambda: storage
    client = TestClient(app)

    assert client.post("/api/v1/intelligence/ask", json={"question": "Why?"}).status_code == 401

    token = client.post(
        "/api/v1/auth/login",
        json={"email": "management@hicksindia.local", "password": "ViewerPass!123"},
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    ask_resp = client.post(
        "/api/v1/intelligence/ask",
        headers=headers,
        json={"question": "Which SKUs may run out of stock?", "preset": "last_7_days"},
    )
    assert ask_resp.status_code == 200
    assert ask_resp.json()["intent"] == "stockout_risk"

    brief_resp = client.get("/api/v1/intelligence/briefing", headers=headers)
    assert brief_resp.status_code == 200
    assert brief_resp.json()["yesterday_sales"]["ordered_sales_inr"] == 3000.0

    pdf_resp = client.get("/api/v1/intelligence/briefing/export?format=pdf", headers=headers)
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"
    assert pdf_resp.content.startswith(b"%PDF")

    xlsx_resp = client.get("/api/v1/intelligence/briefing/export?format=xlsx", headers=headers)
    assert xlsx_resp.status_code == 200
    assert "spreadsheetml" in xlsx_resp.headers["content-type"]
