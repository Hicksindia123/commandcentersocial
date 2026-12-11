"""Phase 1 Foundation & Architecture verification tests."""

import inspect
import logging

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.logging import SecretRedactionFilter, redact_sensitive_text
from app.main import create_app
from app.storage.interface import StorageAdapter
from app.storage.schemas import SHEET_SCHEMAS, validate_record_against_schema


EXPECTED_TABS = {
    "SKU_MASTER",
    "ORDERS",
    "ORDER_ITEMS",
    "DAILY_SALES",
    "INVENTORY",
    "RETURNS",
    "REFUNDS",
    "SETTLEMENTS",
    "SETTLEMENT_DETAILS",
    "LISTINGS",
    "ADVERTISING",
    "SYNC_LOGS",
    "REPORT_JOBS",
    "ALERTS",
    "DAILY_SNAPSHOT",
    "CONFIG",
}


def test_settings_mask_secrets_and_reject_wildcard_cors():
    settings = Settings(
        AMAZON_LWA_CLIENT_ID="amzn1.application-oa2-client.TEST_ID",
        AMAZON_LWA_CLIENT_SECRET="super-secret-client-value",
        AMAZON_LWA_REFRESH_TOKEN="Atzr|IwEBIFakeRefreshToken12345",
        APP_SECRET_KEY="super-secret-app-key",
        FRONTEND_ORIGIN="https://hicksindia.github.io, *, http://localhost:5173",
    )

    rendered = repr(settings)
    assert "super-secret-client-value" not in rendered
    assert "Atzr|IwEBIFakeRefreshToken12345" not in rendered
    assert "super-secret-app-key" not in rendered
    assert settings.cors_origins == ["https://hicksindia.github.io", "http://localhost:5173"]
    assert settings.AMAZON_MARKETPLACE_ID == "A21TJRUUN4KGV"
    assert settings.AMAZON_SP_API_ENDPOINT == "https://sellingpartnerapi-eu.amazon.com"


def test_log_redaction_filter_masks_tokens_and_keys():
    raw = (
        "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.secret.sig "
        "x-amz-access-token=Atza|SecretAccess123 "
        "refresh_token=Atzr|SecretRefresh456 "
        "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBg==\n-----END PRIVATE KEY-----"
    )
    sanitized = redact_sensitive_text(raw)
    assert "eyJhbGciOiJIUzI1NiJ9" not in sanitized
    assert "Atza|SecretAccess123" not in sanitized
    assert "Atzr|SecretRefresh456" not in sanitized
    assert "MIIEvQIBADANBg==" not in sanitized
    assert "[REDACTED]" in sanitized
    assert "[REDACTED_PRIVATE_KEY]" in sanitized

    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Token=%s",
        args=("Bearer mySecretJwtToken123",),
        exc_info=None,
    )
    assert SecretRedactionFilter().filter(record) is True
    assert "mySecretJwtToken123" not in str(record.args[0])


def test_all_16_google_sheet_schemas_are_defined_and_valid():
    assert set(SHEET_SCHEMAS.keys()) == EXPECTED_TABS
    for tab_name, schema in SHEET_SCHEMAS.items():
        assert schema.name == tab_name
        assert schema.primary_key in schema.columns
        assert "source_updated_at" in schema.columns
        assert "last_updated_at" in schema.columns
        assert len(schema.columns) == len(set(schema.columns)), f"Duplicate column in {tab_name}"

    errors = validate_record_against_schema(
        "CONFIG",
        {
            "config_key": "checkpoint:orders",
            "config_group": "CHECKPOINT",
            "config_value": "2026-12-11T00:00:00Z",
            "value_type": "TIMESTAMP",
            "updated_by": "system",
            "source_updated_at": "2026-12-11T00:00:00Z",
            "last_updated_at": "2026-12-11T00:00:00Z",
        },
    )
    assert errors == []

    bad_errors = validate_record_against_schema("CONFIG", {"unexpected_col": "x"})
    assert len(bad_errors) >= 2


def test_storage_adapter_contract_methods_exist():
    required_methods = {
        "get_records",
        "get_record_by_id",
        "insert_records",
        "update_records",
        "upsert_records",
        "get_sync_checkpoint",
        "update_sync_checkpoint",
        "get_analytics_data",
    }
    abstract_methods = set(StorageAdapter.__abstractmethods__)
    assert required_methods.issubset(abstract_methods)
    assert inspect.isabstract(StorageAdapter)


def test_health_endpoint_returns_non_secret_metadata():
    app = create_app()
    client = TestClient(app)
    response = client.get("/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["marketplace_id"] == "A21TJRUUN4KGV"
    assert payload["storage_backend"] == "google_sheets"
    assert payload["schema_tabs_count"] == 16
    assert "AMAZON_LWA_CLIENT_SECRET" not in payload
    assert "GOOGLE_SERVICE_ACCOUNT_JSON" not in payload
