"""Modular Scryer GraphQL client with fallbacks for missing or renamed fields."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import requests

logger = logging.getLogger("scryer_sentinel")

QUEUE_ITEM_FIELDS = """
id
titleId
episodeId
titleName
clientId
clientType
downloadClientItemId
state
displayState
progressPercent
attentionReason
attentionReasonCode
importStatus
importErrorMessage
trackedState
trackedStatus
trackedStatusMessages
seedingState
sizeBytes
"""

DOWNLOAD_QUEUE_PAGE_QUERY = f"""
query DownloadQueuePage(
  $limit: Int!
  $offset: Int!
  $scryerSubmittedOnly: Boolean!
  $sortKey: DownloadQueueSortKeyValue!
  $sortDirection: SortDirectionValue!
) {{
  downloadQueuePage(
    limit: $limit
    offset: $offset
    scryerSubmittedOnly: $scryerSubmittedOnly
    sortKey: $sortKey
    sortDirection: $sortDirection
  ) {{
    items {{
      {QUEUE_ITEM_FIELDS}
    }}
    hasMore
    totalCount
  }}
}}
"""

DOWNLOAD_QUEUE_QUERY = f"""
query DownloadQueue($includeAllActivity: Boolean, $includeImportActivity: Boolean) {{
  downloadQueue(
    includeAllActivity: $includeAllActivity
    includeImportActivity: $includeImportActivity
  ) {{
    {QUEUE_ITEM_FIELDS}
  }}
}}
"""

DOWNLOAD_IMPORT_QUERY = f"""
query DownloadImport($limit: Int, $offset: Int, $filter: DownloadImportFilterValue) {{
  downloadImport(limit: $limit, offset: $offset, filter: $filter) {{
    items {{
      {QUEUE_ITEM_FIELDS}
    }}
    hasMore
    totalCount
  }}
}}
"""

MARK_FAILED_MUTATION = """
mutation MarkTrackedDownloadFailed($input: MarkTrackedDownloadFailedInput!) {
  markTrackedDownloadFailed(input: $input) {
    kind
    downloadClientItemId
    removed
  }
}
"""

DELETE_DOWNLOAD_MUTATION = """
mutation DeleteDownload($input: DeleteDownloadInput!) {
  deleteDownload(input: $input) {
    kind
    downloadClientItemId
    removed
  }
}
"""

TRIGGER_SEARCH_MUTATION = """
mutation TriggerAcquisitionSearch($input: TriggerAcquisitionSearchInput!) {
  triggerAcquisitionSearch(input: $input) {
    id
    state
  }
}
"""

QUEUE_BEST_RELEASE_MUTATION = """
mutation QueueBestRelease($input: QueueBestReleaseInput!) {
  queueBestRelease(input: $input) {
    __typename
  }
}
"""

IGNORE_TRACKED_MUTATION = """
mutation IgnoreTrackedDownload($input: IgnoreTrackedDownloadInput!) {
  ignoreTrackedDownload(input: $input) {
    kind
    downloadClientItemId
    removed
  }
}
"""

VERSION_QUERY = """
query ScryerVersion {
  scryerVersion
}
"""


class ScryerError(RuntimeError):
    pass


@dataclass
class ScryerQueueItem:
    id: str
    title_id: str | None
    episode_id: str | None
    title_name: str
    client_id: str | None
    client_type: str
    download_client_item_id: str
    state: str
    display_state: str
    progress_percent: int
    attention_reason: str | None
    attention_reason_code: str | None
    import_status: str | None
    import_error_message: str | None
    tracked_state: str | None
    tracked_status: str | None
    tracked_status_messages: list[str] = field(default_factory=list)
    seeding_state: str | None = None
    size_bytes: int | None = None

    @classmethod
    def from_graphql(cls, payload: dict[str, Any]) -> "ScryerQueueItem":
        messages = payload.get("trackedStatusMessages") or []
        if not isinstance(messages, list):
            messages = [str(messages)]
        size = payload.get("sizeBytes")
        return cls(
            id=str(payload.get("id") or ""),
            title_id=_optional_str(payload.get("titleId")),
            episode_id=_optional_str(payload.get("episodeId")),
            title_name=str(payload.get("titleName") or ""),
            client_id=_optional_str(payload.get("clientId")),
            client_type=str(payload.get("clientType") or "qbittorrent"),
            download_client_item_id=str(payload.get("downloadClientItemId") or "").lower(),
            state=str(payload.get("state") or ""),
            display_state=str(payload.get("displayState") or ""),
            progress_percent=int(payload.get("progressPercent") or 0),
            attention_reason=_optional_str(payload.get("attentionReason")),
            attention_reason_code=_optional_str(payload.get("attentionReasonCode")),
            import_status=_optional_str(payload.get("importStatus")),
            import_error_message=_optional_str(payload.get("importErrorMessage")),
            tracked_state=_optional_str(payload.get("trackedState")),
            tracked_status=_optional_str(payload.get("trackedStatus")),
            tracked_status_messages=[str(item) for item in messages],
            seeding_state=_optional_str(payload.get("seedingState")),
            size_bytes=int(size) if size is not None else None,
        )

    def block_reasons(self) -> list[str]:
        reasons = [
            self.import_error_message,
            self.attention_reason,
            self.tracked_status,
            *self.tracked_status_messages,
        ]
        return [reason for reason in reasons if reason]


def _optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


class ScryerClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        api_key_header: str = "Authorization",
        timeout: float = 30.0,
        session: requests.Session | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.api_key_header = api_key_header or "Authorization"
        self.timeout = timeout
        self.session = session or requests.Session()

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        header_name = self.api_key_header.strip()
        if header_name.lower() == "authorization":
            headers["Authorization"] = f"Bearer {self.api_key}"
        elif header_name.lower() in {"both", "all"}:
            headers["Authorization"] = f"Bearer {self.api_key}"
            headers["X-Api-Key"] = self.api_key
        else:
            headers[header_name] = self.api_key
        return headers

    def execute(
        self,
        query: str,
        variables: dict[str, Any] | None = None,
        *,
        operation: str,
    ) -> dict[str, Any]:
        url = f"{self.base_url}/graphql"
        try:
            response = self.session.post(
                url,
                json={"query": query, "variables": variables or {}},
                headers=self._headers(),
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise ScryerError(f"Scryer {operation} request failed: {exc}") from exc
        if response.status_code == 401:
            raise ScryerError(f"Scryer {operation} was unauthorized; check SCRYER_API_KEY")
        if response.status_code != 200:
            raise ScryerError(f"Scryer {operation} returned HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise ScryerError(f"Scryer {operation} returned non-JSON content") from exc
        errors = payload.get("errors") if isinstance(payload, dict) else None
        if errors:
            messages = "; ".join(
                str(error.get("message") or error) for error in errors if isinstance(error, dict)
            ) or str(errors)
            raise ScryerError(f"Scryer {operation} GraphQL error: {messages}")
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            raise ScryerError(f"Scryer {operation} returned no data")
        return data

    def version(self) -> str | None:
        try:
            data = self.execute(VERSION_QUERY, operation="scryerVersion")
        except ScryerError as exc:
            logger.warning("Unable to read Scryer version: %s", exc)
            return None
        version = data.get("scryerVersion")
        return str(version) if version is not None else None

    def list_queue_items(self) -> list[ScryerQueueItem]:
        try:
            return self._list_queue_page()
        except ScryerError as exc:
            logger.warning(
                "downloadQueuePage failed (%s); falling back to downloadQueue",
                exc,
            )
        try:
            data = self.execute(
                DOWNLOAD_QUEUE_QUERY,
                {"includeAllActivity": True, "includeImportActivity": True},
                operation="downloadQueue",
            )
        except ScryerError as exc:
            logger.error("Unable to list Scryer downloads: %s", exc)
            return []
        items = data.get("downloadQueue") or []
        return [ScryerQueueItem.from_graphql(item) for item in items if isinstance(item, dict)]

    def _list_queue_page(self) -> list[ScryerQueueItem]:
        items: list[ScryerQueueItem] = []
        offset = 0
        limit = 200
        while True:
            data = self.execute(
                DOWNLOAD_QUEUE_PAGE_QUERY,
                {
                    "limit": limit,
                    "offset": offset,
                    "scryerSubmittedOnly": False,
                    "sortKey": "STATUS",
                    "sortDirection": "ASC",
                },
                operation="downloadQueuePage",
            )
            page = data.get("downloadQueuePage") or {}
            batch = page.get("items") or []
            items.extend(
                ScryerQueueItem.from_graphql(item) for item in batch if isinstance(item, dict)
            )
            if not page.get("hasMore"):
                break
            offset += limit
            if offset > 5000:
                logger.warning("Stopped paging Scryer download queue after 5000 items")
                break
        return items

    def list_blocked_imports(self) -> list[ScryerQueueItem]:
        try:
            return self._list_blocked_import_pages()
        except ScryerError as exc:
            logger.warning(
                "downloadImport failed (%s); falling back to queue items in IMPORT_BLOCKED",
                exc,
            )
        blocked = []
        for item in self.list_queue_items():
            if item.display_state == "IMPORT_BLOCKED" or item.tracked_state == "IMPORT_BLOCKED":
                blocked.append(item)
        return blocked

    def _list_blocked_import_pages(self) -> list[ScryerQueueItem]:
        items: list[ScryerQueueItem] = []
        offset = 0
        limit = 100
        while True:
            data = self.execute(
                DOWNLOAD_IMPORT_QUERY,
                {"limit": limit, "offset": offset, "filter": "BLOCKED"},
                operation="downloadImport",
            )
            page = data.get("downloadImport") or {}
            batch = page.get("items") or []
            items.extend(
                ScryerQueueItem.from_graphql(item) for item in batch if isinstance(item, dict)
            )
            if not page.get("hasMore"):
                break
            offset += limit
            if offset > 5000:
                logger.warning("Stopped paging Scryer blocked imports after 5000 items")
                break
        return items

    def find_tracked(self, torrent_hash: str, items: list[ScryerQueueItem]) -> ScryerQueueItem | None:
        needle = torrent_hash.lower()
        for item in items:
            if item.download_client_item_id == needle:
                return item
        return None

    def mark_failed(self, item: ScryerQueueItem, skip_reacquire: bool) -> None:
        self.execute(
            MARK_FAILED_MUTATION,
            {
                "input": {
                    "clientId": item.client_id,
                    "clientType": item.client_type or "qbittorrent",
                    "downloadClientItemId": item.download_client_item_id,
                    "skipReacquire": skip_reacquire,
                }
            },
            operation="markTrackedDownloadFailed",
        )

    def delete_download(self, item: ScryerQueueItem) -> None:
        self.execute(
            DELETE_DOWNLOAD_MUTATION,
            {
                "input": {
                    "clientId": item.client_id,
                    "clientType": item.client_type or "qbittorrent",
                    "downloadClientItemId": item.download_client_item_id,
                    "isHistory": False,
                }
            },
            operation="deleteDownload",
        )

    def trigger_search(self, item: ScryerQueueItem) -> None:
        if not item.title_id:
            logger.warning(
                "Cannot trigger a fresh search for %s: Scryer item has no titleId",
                item.download_client_item_id,
            )
            return
        try:
            self.execute(
                TRIGGER_SEARCH_MUTATION,
                {"input": {"titleId": item.title_id}},
                operation="triggerAcquisitionSearch",
            )
            return
        except ScryerError as exc:
            logger.warning(
                "triggerAcquisitionSearch failed for title %s (%s); trying queueBestRelease",
                item.title_id,
                exc,
            )
        self.execute(
            QUEUE_BEST_RELEASE_MUTATION,
            {"input": {"titleId": item.title_id, "scope": {"title": True}}},
            operation="queueBestRelease",
        )

    def ignore_tracked(self, item: ScryerQueueItem) -> None:
        self.execute(
            IGNORE_TRACKED_MUTATION,
            {
                "input": {
                    "clientId": item.client_id,
                    "clientType": item.client_type or "qbittorrent",
                    "downloadClientItemId": item.download_client_item_id,
                }
            },
            operation="ignoreTrackedDownload",
        )
