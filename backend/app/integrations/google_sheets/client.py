"""Low-level Google Sheets API v4 batch client with quota retry handling."""

from __future__ import annotations

import base64
import json
import logging
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, TypeVar

from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from tenacity import (
    RetryError,
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential_jitter,
)

from app.integrations.google_sheets.exceptions import (
    GoogleSheetsConfigError,
    GoogleSheetsError,
    GoogleSheetsQuotaError,
)

logger = logging.getLogger("hicks_command_centre.google_sheets")

SHEETS_READWRITE_SCOPE = "https://www.googleapis.com/auth/spreadsheets"
RETRYABLE_HTTP_STATUSES = {429, 500, 502, 503, 504}
DEFAULT_WRITE_CHUNK_SIZE = 500

T = TypeVar("T")


def _is_retryable_google_error(exc: BaseException) -> bool:
    """Return True for transient Google API quota (429) and 5xx errors."""
    if isinstance(exc, HttpError):
        status = getattr(exc.resp, "status", None)
        return status in RETRYABLE_HTTP_STATUSES
    return isinstance(exc, (TimeoutError, ConnectionError, OSError))


def parse_service_account_info(raw_json: str) -> Dict[str, Any]:
    """Parse service account JSON from plain JSON or base64-encoded JSON string."""
    cleaned = (raw_json or "").strip()
    if not cleaned:
        raise GoogleSheetsConfigError("GOOGLE_SERVICE_ACCOUNT_JSON is not configured.")

    decoded_text = cleaned
    if not cleaned.startswith("{"):
        try:
            decoded_text = base64.b64decode(cleaned).decode("utf-8")
        except Exception as exc:
            raise GoogleSheetsConfigError(
                "GOOGLE_SERVICE_ACCOUNT_JSON is neither valid JSON nor base64 JSON."
            ) from exc

    try:
        info = json.loads(decoded_text)
    except json.JSONDecodeError as exc:
        raise GoogleSheetsConfigError("GOOGLE_SERVICE_ACCOUNT_JSON contains invalid JSON.") from exc

    if not isinstance(info, dict) or not info.get("client_email") or not info.get("private_key"):
        raise GoogleSheetsConfigError(
            "Service account JSON must include 'client_email' and 'private_key'."
        )
    return info


def build_sheets_service(raw_json: str) -> Any:
    """Construct an authenticated Google Sheets API v4 service object."""
    info = parse_service_account_info(raw_json)
    credentials = service_account.Credentials.from_service_account_info(
        info, scopes=[SHEETS_READWRITE_SCOPE]
    )
    return build("sheets", "v4", credentials=credentials, cache_discovery=False)


def _chunked(items: Sequence[T], size: int) -> Iterable[Sequence[T]]:
    for idx in range(0, len(items), size):
        yield items[idx : idx + size]


def col_index_to_a1(index_zero_based: int) -> str:
    """Convert 0-based column index to A1 column letter (0 -> A, 25 -> Z, 26 -> AA)."""
    if index_zero_based < 0:
        raise ValueError("Column index must be non-negative.")
    result = []
    n = index_zero_based + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        result.append(chr(65 + rem))
    return "".join(reversed(result))


class GoogleSheetsClient:
    """Batch-first Google Sheets API wrapper with retry/quota protection."""

    def __init__(
        self,
        spreadsheet_id: str,
        service: Any,
        write_chunk_size: int = DEFAULT_WRITE_CHUNK_SIZE,
    ) -> None:
        if not spreadsheet_id or not spreadsheet_id.strip():
            raise GoogleSheetsConfigError("GOOGLE_SPREADSHEET_ID is not configured.")
        self.spreadsheet_id = spreadsheet_id.strip()
        self._service = service
        self._write_chunk_size = max(1, write_chunk_size)

    def _execute_with_retry(self, operation_name: str, fn: Callable[[], T]) -> T:
        """Run a Google API call with exponential backoff and jitter on quota/5xx errors."""

        @retry(
            retry=retry_if_exception(_is_retryable_google_error),
            wait=wait_exponential_jitter(initial=1.0, max=32.0),
            stop=stop_after_attempt(5),
            reraise=False,
        )
        def _wrapped() -> T:
            return fn()

        try:
            return _wrapped()
        except RetryError as exc:
            last_exc = exc.last_attempt.exception()
            if isinstance(last_exc, HttpError) and getattr(last_exc.resp, "status", None) == 429:
                raise GoogleSheetsQuotaError(
                    f"Google Sheets API quota exceeded during '{operation_name}' after retries."
                ) from last_exc
            raise GoogleSheetsError(
                f"Google Sheets operation '{operation_name}' failed after retries: {last_exc}"
            ) from last_exc
        except HttpError as exc:
            status = getattr(exc.resp, "status", None)
            if status == 429:
                raise GoogleSheetsQuotaError(
                    f"Google Sheets API quota exceeded during '{operation_name}'."
                ) from exc
            raise GoogleSheetsError(
                f"Google Sheets HTTP {status} during '{operation_name}': {exc}"
            ) from exc

    def get_spreadsheet_metadata(self) -> Dict[str, Any]:
        """Fetch spreadsheet title and tab properties without downloading cell values."""
        return self._execute_with_retry(
            "get_spreadsheet_metadata",
            lambda: (
                self._service.spreadsheets()
                .get(
                    spreadsheetId=self.spreadsheet_id,
                    fields="properties.title,sheets.properties(sheetId,title,gridProperties)",
                )
                .execute()
            ),
        )

    def batch_create_sheets(self, titles: List[str], frozen_header_rows: int = 1) -> Dict[str, Any]:
        """Create multiple missing worksheet tabs in one spreadsheets.batchUpdate call."""
        if not titles:
            return {}
        requests = [
            {
                "addSheet": {
                    "properties": {
                        "title": title,
                        "gridProperties": {"frozenRowCount": frozen_header_rows},
                    }
                }
            }
            for title in titles
        ]
        return self._execute_with_retry(
            "batch_create_sheets",
            lambda: (
                self._service.spreadsheets()
                .batchUpdate(spreadsheetId=self.spreadsheet_id, body={"requests": requests})
                .execute()
            ),
        )

    def batch_get_values(
        self,
        ranges: List[str],
        value_render_option: str = "UNFORMATTED_VALUE",
    ) -> Dict[str, List[List[Any]]]:
        """Fetch multiple A1 ranges in a single values.batchGet request."""
        if not ranges:
            return {}
        response = self._execute_with_retry(
            "batch_get_values",
            lambda: (
                self._service.spreadsheets()
                .values()
                .batchGet(
                    spreadsheetId=self.spreadsheet_id,
                    ranges=ranges,
                    valueRenderOption=value_render_option,
                )
                .execute()
            ),
        )
        value_ranges = response.get("valueRanges", [])
        mapped: Dict[str, List[List[Any]]] = {}
        for req_range, vr in zip(ranges, value_ranges):
            mapped[req_range] = vr.get("values", [])
        return mapped

    def batch_update_values(
        self,
        value_ranges: List[Dict[str, Any]],
        value_input_option: str = "USER_ENTERED",
    ) -> int:
        """Batch-update arbitrary cell ranges using chunked values.batchUpdate calls."""
        if not value_ranges:
            return 0
        updated_ranges = 0
        for chunk in _chunked(value_ranges, self._write_chunk_size):
            body = {
                "valueInputOption": value_input_option,
                "data": list(chunk),
            }
            resp = self._execute_with_retry(
                "batch_update_values",
                lambda b=body: (
                    self._service.spreadsheets()
                    .values()
                    .batchUpdate(spreadsheetId=self.spreadsheet_id, body=b)
                    .execute()
                ),
            )
            updated_ranges += int(resp.get("totalUpdatedRows", len(chunk)))
        return updated_ranges

    def append_values(
        self,
        range_a1: str,
        rows: List[List[Any]],
        value_input_option: str = "USER_ENTERED",
    ) -> int:
        """Append rows in chunks using values.append (INSERT_ROWS)."""
        if not rows:
            return 0
        appended = 0
        for chunk in _chunked(rows, self._write_chunk_size):
            body = {"values": list(chunk)}
            self._execute_with_retry(
                "append_values",
                lambda b=body: (
                    self._service.spreadsheets()
                    .values()
                    .append(
                        spreadsheetId=self.spreadsheet_id,
                        range=range_a1,
                        valueInputOption=value_input_option,
                        insertDataOption="INSERT_ROWS",
                        body=b,
                    )
                    .execute()
                ),
            )
            appended += len(chunk)
        return appended
