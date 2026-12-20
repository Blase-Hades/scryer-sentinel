from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs

import pytest
import requests

from scryer_sentinel.config import Config
from scryer_sentinel.qbittorrent import QBittorrentClient
from scryer_sentinel.scryer import ScryerClient


@dataclass
class RecordedCall:
    method: str
    url: str
    data: Any = None
    json_body: Any = None
    headers: dict[str, str] = field(default_factory=dict)


class FakeResponse:
    def __init__(
        self,
        status_code: int = 200,
        payload: Any = None,
        text: str | None = None,
        cookies: dict[str, str] | None = None,
    ) -> None:
        self.status_code = status_code
        self._payload = payload
        if text is not None:
            self.text = text
        elif payload is None:
            self.text = ""
        else:
            self.text = json.dumps(payload)
        self.cookies = cookies or {}

    def json(self) -> Any:
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class FakeSession(requests.Session):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[RecordedCall] = []
        self.torrents: list[dict[str, Any]] = []
        self.queue_items: list[dict[str, Any]] = []
        self.blocked_items: list[dict[str, Any]] = []
        self.schema_queries = [
            "downloadQueuePage",
            "downloadQueue",
            "downloadImport",
            "scryerVersion",
            "titleReleaseBlocklist",
        ]
        self.schema_mutations = [
            "deleteDownload",
            "markTrackedDownloadFailed",
            "triggerAcquisitionSearch",
            "queueBestRelease",
            "ignoreTrackedDownload",
        ]
        self.schema_fields = [
            "downloadClientItemId",
            "displayState",
            "importErrorMessage",
            "attentionReason",
            "trackedState",
            "clientId",
            "clientType",
            "titleId",
            "seedingState",
            "trackedStatusMessages",
            "sizeBytes",
        ]
        self.login_ok = True
        self.query_root_name = "QueryRoot"
        self.mutation_root_name = "MutationRoot"

    def request(self, method, url, **kwargs):  # type: ignore[override]
        raise AssertionError("tests should use get/post helpers")

    def get(self, url, **kwargs):  # type: ignore[override]
        self.calls.append(
            RecordedCall("GET", url, data=kwargs.get("data"), headers=kwargs.get("headers") or {})
        )
        if url.endswith("/api/v2/torrents/info"):
            return FakeResponse(200, self.torrents)
        return FakeResponse(404, {"error": "not found"})

    def post(self, url, **kwargs):  # type: ignore[override]
        data = kwargs.get("data")
        json_body = kwargs.get("json")
        self.calls.append(
            RecordedCall(
                "POST",
                url,
                data=data,
                json_body=json_body,
                headers=kwargs.get("headers") or {},
            )
        )
        if url.endswith("/api/v2/auth/login"):
            if not self.login_ok:
                return FakeResponse(200, text="Fails.")
            self.cookies.set("SID", "session-cookie-value")
            return FakeResponse(200, text="Ok.")
        if url.endswith("/api/v2/torrents/delete"):
            return FakeResponse(200, text="")
        if url.endswith("/graphql"):
            return self._graphql(json_body or {})
        return FakeResponse(404, {"error": "not found"})

    def _graphql(self, body: dict[str, Any]) -> FakeResponse:
        query = body.get("query") or ""
        variables = body.get("variables") or {}
        if "__schema" in query:
            return FakeResponse(
                200,
                {
                    "data": {
                        "__schema": {
                            "queryType": {"name": self.query_root_name},
                            "mutationType": {"name": self.mutation_root_name},
                        }
                    }
                },
            )
        if "__type" in query:
            requested_query = str(variables.get("queryType") or "")
            requested_mutation = str(variables.get("mutationType") or "")
            query_fields = (
                [{"name": name} for name in self.schema_queries]
                if requested_query == self.query_root_name
                else []
            )
            mutation_fields = (
                [{"name": name} for name in self.schema_mutations]
                if requested_mutation == self.mutation_root_name
                else []
            )
            return FakeResponse(
                200,
                {
                    "data": {
                        "queryType": {
                            "name": requested_query,
                            "fields": query_fields,
                        },
                        "mutationType": {
                            "name": requested_mutation,
                            "fields": mutation_fields,
                        },
                        "queueItem": {"fields": [{"name": name} for name in self.schema_fields]},
                    }
                },
            )
        if "scryerVersion" in query and "download" not in query:
            return FakeResponse(200, {"data": {"scryerVersion": "0.23.3"}})
        if "downloadQueuePage" in query:
            return FakeResponse(
                200,
                {
                    "data": {
                        "downloadQueuePage": {
                            "items": self.queue_items,
                            "hasMore": False,
                            "totalCount": len(self.queue_items),
                        }
                    }
                },
            )
        if "downloadImport" in query:
            return FakeResponse(
                200,
                {
                    "data": {
                        "downloadImport": {
                            "items": self.blocked_items,
                            "hasMore": False,
                            "totalCount": len(self.blocked_items),
                        }
                    }
                },
            )
        if "mutation" in query:
            return FakeResponse(
                200,
                {
                    "data": {
                        "markTrackedDownloadFailed": {
                            "kind": "MARK_FAILED",
                            "downloadClientItemId": "x",
                            "removed": False,
                        },
                        "deleteDownload": {
                            "kind": "DELETE",
                            "downloadClientItemId": "x",
                            "removed": True,
                        },
                        "triggerAcquisitionSearch": {"id": "job-1", "state": "RUNNING"},
                        "queueBestRelease": {"__typename": "QueueDownloadPayload"},
                        "ignoreTrackedDownload": {
                            "kind": "IGNORE",
                            "downloadClientItemId": "x",
                            "removed": False,
                        },
                    }
                },
            )
        return FakeResponse(200, {"errors": [{"message": f"unexpected query {variables}"}]})

    def mutation_calls(self) -> list[RecordedCall]:
        mutations = []
        for call in self.calls:
            if call.url.endswith("/api/v2/torrents/delete"):
                mutations.append(call)
            if call.url.endswith("/graphql") and isinstance(call.json_body, dict):
                query = str(call.json_body.get("query") or "")
                if "mutation" in query:
                    mutations.append(call)
        return mutations

    def delete_payloads(self) -> list[dict[str, str]]:
        payloads = []
        for call in self.calls:
            if call.url.endswith("/api/v2/torrents/delete"):
                raw = call.data or {}
                if isinstance(raw, dict):
                    payloads.append({str(k): str(v) for k, v in raw.items()})
                else:
                    parsed = parse_qs(str(raw))
                    payloads.append({key: values[0] for key, values in parsed.items()})
        return payloads


def torrent_payload(**overrides: Any) -> dict[str, Any]:
    payload = {
        "hash": "abc123",
        "name": "Example.Movie.2024",
        "category": "movie",
        "state": "stalledDL",
        "progress": 0.0,
        "dlspeed": 0,
        "num_seeds": 0,
        "ratio": 0.0,
        "seeding_time": 0,
        "max_ratio": -1,
        "max_seeding_time": -1,
        "ratio_limit": -2,
        "seeding_time_limit": -2,
        "completion_on": 0,
        "content_path": "/downloads/Example.Movie.2024",
        "save_path": "/downloads",
        "size": 1000,
    }
    payload.update(overrides)
    return payload


def queue_item_payload(**overrides: Any) -> dict[str, Any]:
    payload = {
        "id": "qi-1",
        "titleId": "title-1",
        "episodeId": None,
        "titleName": "Example Movie",
        "clientId": "client-1",
        "clientType": "qbittorrent",
        "downloadClientItemId": "abc123",
        "state": "DOWNLOADING",
        "displayState": "DOWNLOADING",
        "progressPercent": 0,
        "attentionReason": None,
        "attentionReasonCode": None,
        "importStatus": None,
        "importErrorMessage": None,
        "trackedState": "DOWNLOADING",
        "trackedStatus": None,
        "trackedStatusMessages": [],
        "seedingState": "NONE",
        "sizeBytes": 1000,
    }
    payload.update(overrides)
    return payload


@pytest.fixture
def fake_session() -> FakeSession:
    return FakeSession()


@pytest.fixture
def config(tmp_path) -> Config:
    return Config(
        dry_run=True,
        poll_interval_seconds=300,
        qbit_url="http://qbittorrent:8080",
        qbit_username="admin",
        qbit_password="secret-password",
        scryer_url="http://scryer:8080",
        scryer_api_key="ska_secret_key",
        state_path=str(tmp_path / "state.json"),
        media_root="",
    )


@pytest.fixture
def clients(config: Config, fake_session: FakeSession):
    qbit = QBittorrentClient(
        config.qbit_url,
        config.qbit_username,
        config.qbit_password,
        session=fake_session,
    )
    scryer = ScryerClient(
        config.scryer_url,
        config.scryer_api_key,
        session=fake_session,
    )
    return qbit, scryer
