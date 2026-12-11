"""Reusable Amazon SP-API Reports Processing Engine (Reports API v2021-06-30)."""

from __future__ import annotations

import csv
import gzip
import io
import json
import logging
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

import httpx

from app.integrations.amazon.client import AmazonSPAPIClient
from app.integrations.amazon.exceptions import AmazonSPAPIError
from app.storage.interface import StorageAdapter

logger = logging.getLogger("hicks_command_centre.amazon.reports")

SUPPORTED_REPORT_TYPES: Dict[str, Dict[str, str]] = {
    "GET_FLAT_FILE_ALL_ORDERS_DATA_BY_ORDER_DATE_GENERAL": {
        "format": "TSV",
        "target_tab": "ORDERS",
        "description": "All orders and order items by order date",
    },
    "GET_SALES_AND_TRAFFIC_REPORT": {
        "format": "JSON",
        "target_tab": "DAILY_SALES",
        "description": "Sales & traffic sessions/conversion report",
    },
    "GET_MERCHANT_LISTINGS_ALL_DATA": {
        "format": "TSV",
        "target_tab": "LISTINGS",
        "description": "All merchant listings catalog report",
    },
    "GET_FBA_MYI_UNSUPPRESSED_INVENTORY_DATA": {
        "format": "TSV",
        "target_tab": "INVENTORY",
        "description": "FBA Manage Inventory unsuppressed stock",
    },
    "GET_FBA_INVENTORY_PLANNING_DATA": {
        "format": "TSV",
        "target_tab": "INVENTORY",
        "description": "FBA inventory age and excess planning data",
    },
    "GET_FBA_FULFILLMENT_CUSTOMER_RETURNS_DATA": {
        "format": "TSV",
        "target_tab": "RETURNS",
        "description": "FBA customer returns with reasons & dispositions",
    },
    "GET_V2_SETTLEMENT_REPORT_DATA_FLAT_FILE_V2": {
        "format": "TSV",
        "target_tab": "SETTLEMENTS",
        "description": "V2 flat-file settlement statement & transaction lines",
    },
}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class ParsedReportResult:
    """Result returned after downloading and parsing an SP-API report document."""

    report_job_uid: str
    report_type: str
    amazon_report_id: str
    report_document_id: str
    format: str
    rows: List[Dict[str, Any]]
    raw_json_payload: Optional[Dict[str, Any]] = None


class AmazonReportsEngine:
    """Idempotent Reports API lifecycle engine backed by StorageAdapter."""

    def __init__(
        self,
        sp_client: AmazonSPAPIClient,
        storage: StorageAdapter,
        download_client: Optional[httpx.Client] = None,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self.sp_client = sp_client
        self.storage = storage
        self._download_client = download_client
        self._sleeper = sleeper

    @staticmethod
    def validate_report_type(report_type: str) -> Dict[str, str]:
        spec = SUPPORTED_REPORT_TYPES.get(report_type)
        if spec is None:
            raise AmazonSPAPIError(f"Unsupported SP-API report type: '{report_type}'")
        return spec

    def request_report(
        self,
        report_type: str,
        data_start_time: Optional[str] = None,
        data_end_time: Optional[str] = None,
        report_options: Optional[Dict[str, Any]] = None,
        deduplicate_pending: bool = True,
    ) -> Dict[str, Any]:
        """Request a report via SP-API (or reuse an active matching job) and persist REPORT_JOBS."""
        self.validate_report_type(report_type)

        if deduplicate_pending:
            existing = self.storage.get_records(
                "REPORT_JOBS",
                filters={"report_type": report_type},
            )
            for job in existing:
                if (
                    job.get("data_start_time_utc") == data_start_time
                    and job.get("data_end_time_utc") == data_end_time
                    and job.get("local_pipeline_status") in {"REQUESTED", "DOWNLOADED", "PARSED"}
                    and job.get("amazon_processing_status") in {"IN_QUEUE", "IN_PROGRESS", "DONE"}
                ):
                    logger.info(
                        "Reusing active REPORT_JOBS entry %s for %s",
                        job["report_job_uid"],
                        report_type,
                    )
                    return job

        body: Dict[str, Any] = {
            "reportType": report_type,
            "marketplaceIds": [self.sp_client.marketplace_id],
        }
        if data_start_time:
            body["dataStartTime"] = data_start_time
        if data_end_time:
            body["dataEndTime"] = data_end_time
        if report_options:
            body["reportOptions"] = report_options

        resp = self.sp_client.request(
            "POST",
            "/reports/2021-06-30/reports",
            json_body=body,
            rate_key="POST:/reports/2021-06-30/reports",
        )
        amazon_report_id = str(resp.get("reportId") or "").strip()
        if not amazon_report_id:
            raise AmazonSPAPIError(f"createReport did not return reportId for {report_type}")

        now_ts = _utc_now_iso()
        job = {
            "report_job_uid": f"{report_type}__{amazon_report_id}",
            "report_type": report_type,
            "amazon_report_id": amazon_report_id,
            "report_document_id": None,
            "data_start_time_utc": data_start_time,
            "data_end_time_utc": data_end_time,
            "amazon_processing_status": "IN_QUEUE",
            "local_pipeline_status": "REQUESTED",
            "retry_count": 0,
            "rows_parsed": 0,
            "rows_written": 0,
            "error_message": None,
            "source_updated_at": now_ts,
            "last_updated_at": now_ts,
        }
        self.storage.upsert_records("REPORT_JOBS", [job])
        return job

    def poll_report_until_done(
        self,
        report_job_uid: str,
        max_polls: int = 12,
        poll_interval_seconds: float = 5.0,
    ) -> Dict[str, Any]:
        """Poll getReport until DONE, FATAL, CANCELLED, or max_polls exhausted."""
        job = self.storage.get_record_by_id("REPORT_JOBS", report_job_uid)
        if not job:
            raise AmazonSPAPIError(f"REPORT_JOBS record '{report_job_uid}' not found.")

        amazon_report_id = job["amazon_report_id"]
        for poll_idx in range(max_polls):
            status_resp = self.sp_client.request(
                "GET",
                f"/reports/2021-06-30/reports/{amazon_report_id}",
                rate_key="GET:/reports/2021-06-30/reports/{id}",
            )
            proc_status = str(status_resp.get("processingStatus") or "IN_QUEUE")
            doc_id = status_resp.get("reportDocumentId")
            now_ts = _utc_now_iso()

            job["amazon_processing_status"] = proc_status
            if doc_id:
                job["report_document_id"] = str(doc_id)
            job["source_updated_at"] = now_ts
            job["last_updated_at"] = now_ts

            if proc_status == "DONE":
                self.storage.upsert_records("REPORT_JOBS", [job])
                return job

            if proc_status in {"CANCELLED", "FATAL"}:
                job["local_pipeline_status"] = "FAILED"
                job["error_message"] = f"Amazon report ended with status {proc_status}"
                self.storage.upsert_records("REPORT_JOBS", [job])
                raise AmazonSPAPIError(
                    f"Amazon report {amazon_report_id} failed with processingStatus={proc_status}"
                )

            self.storage.upsert_records("REPORT_JOBS", [job])
            if poll_idx < max_polls - 1:
                self._sleeper(poll_interval_seconds)

        raise AmazonSPAPIError(
            f"Amazon report {amazon_report_id} still {job['amazon_processing_status']} after {max_polls} polls."
        )

    def _download_document_bytes(self, download_url: str) -> bytes:
        """Download report document from Amazon pre-signed URL without sending LWA header."""
        try:
            if self._download_client is not None:
                resp = self._download_client.get(download_url)
            else:
                with httpx.Client(timeout=60.0, follow_redirects=True) as client:
                    resp = client.get(download_url)
        except httpx.HTTPError as exc:
            raise AmazonSPAPIError(f"Failed downloading report document: {exc}") from exc

        if resp.status_code != 200:
            raise AmazonSPAPIError(f"Report document download returned HTTP {resp.status_code}")
        return resp.content

    @staticmethod
    def decompress_and_decode(raw_bytes: bytes, compression_algorithm: Optional[str]) -> str:
        """Decompress GZIP payloads when indicated and decode cleanly to text."""
        data = raw_bytes
        is_gzip = (compression_algorithm or "").upper() == "GZIP" or raw_bytes[:2] == b"\x1f\x8b"
        if is_gzip:
            data = gzip.decompress(raw_bytes)

        for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
            try:
                return data.decode(encoding)
            except UnicodeDecodeError:
                continue
        return data.decode("utf-8", errors="replace")

    @staticmethod
    def parse_report_text(text: str, report_format: str) -> ParsedReportResult | Any:
        """Parse TSV, CSV, or JSON report text into normalized row dicts."""
        fmt = report_format.upper()
        if fmt == "JSON":
            stripped = text.strip()
            if not stripped:
                return {"rows": [], "raw": {}}
            try:
                parsed = json.loads(stripped)
            except ValueError:
                # Support JSON-lines fallback
                rows = [json.loads(line) for line in stripped.splitlines() if line.strip()]
                return {"rows": rows, "raw": {"records": rows}}
            if isinstance(parsed, list):
                return {"rows": parsed, "raw": {"records": parsed}}
            if isinstance(parsed, dict):
                rows = (
                    parsed.get("salesAndTrafficByAsin")
                    or parsed.get("salesAndTrafficByDate")
                    or parsed.get("records")
                    or []
                )
                return {"rows": rows, "raw": parsed}
            return {"rows": [], "raw": {}}

        delimiter = "\t" if fmt == "TSV" else ","
        stream = io.StringIO(text)
        reader = csv.DictReader(stream, delimiter=delimiter)
        rows = []
        for row in reader:
            cleaned = {
                str(k).strip(): (v.strip() if isinstance(v, str) else v)
                for k, v in row.items()
                if k is not None
            }
            if any(v not in (None, "") for v in cleaned.values()):
                rows.append(cleaned)
        return {"rows": rows, "raw": None}

    def fetch_and_parse_report(self, report_job_uid: str) -> ParsedReportResult:
        """Download, decompress, parse, and record PARSED state for a DONE report job."""
        job = self.storage.get_record_by_id("REPORT_JOBS", report_job_uid)
        if not job:
            raise AmazonSPAPIError(f"REPORT_JOBS record '{report_job_uid}' not found.")

        spec = self.validate_report_type(job["report_type"])
        doc_id = job.get("report_document_id")
        if not doc_id:
            raise AmazonSPAPIError(f"REPORT_JOBS '{report_job_uid}' has no report_document_id.")

        doc_meta = self.sp_client.request(
            "GET",
            f"/reports/2021-06-30/documents/{doc_id}",
            rate_key="GET:/reports/2021-06-30/documents/{id}",
        )
        if doc_meta.get("encryptionDetails"):
            raise AmazonSPAPIError(
                "Unexpected encrypted report document received; legacy AES decryption is deprecated."
            )
        download_url = str(doc_meta.get("url") or "").strip()
        if not download_url:
            raise AmazonSPAPIError(f"Report document '{doc_id}' missing download url.")

        raw_bytes = self._download_document_bytes(download_url)
        text = self.decompress_and_decode(raw_bytes, doc_meta.get("compressionAlgorithm"))
        parsed = self.parse_report_text(text, spec["format"])

        now_ts = _utc_now_iso()
        job["local_pipeline_status"] = "PARSED"
        job["rows_parsed"] = len(parsed["rows"])
        job["error_message"] = None
        job["last_updated_at"] = now_ts
        self.storage.upsert_records("REPORT_JOBS", [job])

        return ParsedReportResult(
            report_job_uid=report_job_uid,
            report_type=job["report_type"],
            amazon_report_id=str(job["amazon_report_id"]),
            report_document_id=str(doc_id),
            format=spec["format"],
            rows=parsed["rows"],
            raw_json_payload=parsed["raw"],
        )

    def mark_report_written(self, report_job_uid: str, rows_written: int) -> None:
        """Mark a REPORT_JOBS entry as WRITTEN after Google Sheets batch persistence."""
        job = self.storage.get_record_by_id("REPORT_JOBS", report_job_uid)
        if not job:
            return
        job["local_pipeline_status"] = "WRITTEN"
        job["rows_written"] = int(rows_written)
        job["last_updated_at"] = _utc_now_iso()
        self.storage.upsert_records("REPORT_JOBS", [job])

    def mark_report_failed(self, report_job_uid: str, error_message: str) -> None:
        """Record failure details and increment retry_count on REPORT_JOBS."""
        job = self.storage.get_record_by_id("REPORT_JOBS", report_job_uid)
        if not job:
            return
        job["local_pipeline_status"] = "FAILED"
        job["retry_count"] = int(job.get("retry_count") or 0) + 1
        job["error_message"] = error_message[:500]
        job["last_updated_at"] = _utc_now_iso()
        self.storage.upsert_records("REPORT_JOBS", [job])

    def run_report_pipeline(
        self,
        report_type: str,
        data_start_time: Optional[str] = None,
        data_end_time: Optional[str] = None,
        report_options: Optional[Dict[str, Any]] = None,
        max_polls: int = 12,
        poll_interval_seconds: float = 5.0,
    ) -> ParsedReportResult:
        """Execute full request -> poll -> download -> decompress -> parse flow."""
        job = self.request_report(
            report_type=report_type,
            data_start_time=data_start_time,
            data_end_time=data_end_time,
            report_options=report_options,
        )
        uid = job["report_job_uid"]
        try:
            self.poll_report_until_done(
                uid, max_polls=max_polls, poll_interval_seconds=poll_interval_seconds
            )
            return self.fetch_and_parse_report(uid)
        except Exception as exc:
            self.mark_report_failed(uid, str(exc))
            raise
