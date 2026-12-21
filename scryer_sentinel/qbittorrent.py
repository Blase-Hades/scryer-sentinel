"""qBittorrent Web API client."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Iterable
from urllib.parse import urljoin

import requests

logger = logging.getLogger("scryer_sentinel")

COMPLETED_STATES = {
    "uploading",
    "stalledUP",
    "queuedUP",
    "checkingUP",
    "forcedUP",
    "pausedUP",
    "stoppedUP",
}
STOPPED_SEED_STATES = {"pausedUP", "stoppedUP"}
DOWNLOADING_STATES = {"downloading", "forcedDL", "metaDL", "forcedMetaDL", "stalledDL"}


@dataclass(frozen=True)
class Torrent:
    hash: str
    name: str
    category: str
    state: str
    progress: float
    dlspeed: int
    num_seeds: int
    ratio: float
    seeding_time: int
    max_ratio: float
    max_seeding_time: int
    ratio_limit: float
    seeding_time_limit: int
    completion_on: int
    content_path: str
    save_path: str
    size: int

    @classmethod
    def from_api(cls, payload: dict[str, Any]) -> "Torrent":
        return cls(
            hash=str(payload.get("hash") or "").lower(),
            name=str(payload.get("name") or ""),
            category=str(payload.get("category") or ""),
            state=str(payload.get("state") or ""),
            progress=float(payload.get("progress") or 0.0),
            dlspeed=int(payload.get("dlspeed") or 0),
            num_seeds=int(payload.get("num_seeds") or 0),
            ratio=float(payload.get("ratio") or 0.0),
            seeding_time=int(payload.get("seeding_time") or 0),
            max_ratio=float(payload.get("max_ratio") if payload.get("max_ratio") is not None else -1),
            max_seeding_time=int(
                payload.get("max_seeding_time") if payload.get("max_seeding_time") is not None else -1
            ),
            ratio_limit=float(
                payload.get("ratio_limit") if payload.get("ratio_limit") is not None else -2
            ),
            seeding_time_limit=int(
                payload.get("seeding_time_limit")
                if payload.get("seeding_time_limit") is not None
                else -2
            ),
            completion_on=int(payload.get("completion_on") or 0),
            content_path=str(payload.get("content_path") or ""),
            save_path=str(payload.get("save_path") or ""),
            size=int(payload.get("size") or 0),
        )

    @property
    def is_completed(self) -> bool:
        return self.progress >= 0.999 or self.state in COMPLETED_STATES or self.completion_on > 0


class QBittorrentError(RuntimeError):
    pass


class QBittorrentClient:
    def __init__(
        self,
        base_url: str,
        username: str,
        password: str,
        timeout: float = 30.0,
        session: requests.Session | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.password = password
        self.timeout = timeout
        self.session = session or requests.Session()
        self._logged_in = False

    def _url(self, path: str) -> str:
        return urljoin(self.base_url + "/", path.lstrip("/"))

    def login(self) -> None:
        response = self.session.post(
            self._url("/api/v2/auth/login"),
            data={"username": self.username, "password": self.password},
            headers={"Referer": self.base_url},
            timeout=self.timeout,
        )
        body = (response.text or "").strip()
        if response.status_code in {401, 403} or body.lower() == "fails.":
            raise QBittorrentError("qBittorrent login failed")
        if response.status_code not in {200, 204}:
            raise QBittorrentError(f"qBittorrent login returned HTTP {response.status_code}")
        if not self.session.cookies:
            raise QBittorrentError("qBittorrent login did not return a session cookie")
        self._logged_in = True
        logger.info("Authenticated with qBittorrent at %s", self.base_url)

    def _ensure_login(self) -> None:
        if not self._logged_in:
            self.login()

    def list_torrents(self, categories: Iterable[str] | None = None) -> list[Torrent]:
        self._ensure_login()
        response = self.session.get(
            self._url("/api/v2/torrents/info"),
            headers={"Referer": self.base_url},
            timeout=self.timeout,
        )
        if response.status_code == 403:
            self._logged_in = False
            self.login()
            response = self.session.get(
                self._url("/api/v2/torrents/info"),
                headers={"Referer": self.base_url},
                timeout=self.timeout,
            )
        if response.status_code != 200:
            raise QBittorrentError(f"qBittorrent torrent list returned HTTP {response.status_code}")
        payload = response.json()
        if not isinstance(payload, list):
            raise QBittorrentError("qBittorrent torrent list was not a JSON array")
        torrents = [Torrent.from_api(item) for item in payload if isinstance(item, dict)]
        if categories is None:
            return torrents
        allowed = {category.lower() for category in categories}
        return [torrent for torrent in torrents if torrent.category.lower() in allowed]

    def delete_torrent(self, torrent_hash: str, delete_files: bool) -> None:
        self._ensure_login()
        response = self.session.post(
            self._url("/api/v2/torrents/delete"),
            data={"hashes": torrent_hash, "deleteFiles": "true" if delete_files else "false"},
            headers={"Referer": self.base_url},
            timeout=self.timeout,
        )
        if response.status_code != 200:
            raise QBittorrentError(
                f"qBittorrent delete for {torrent_hash} returned HTTP {response.status_code}"
            )


def effective_ratio_limit(torrent: Torrent) -> float:
    if torrent.ratio_limit >= 0:
        return torrent.ratio_limit
    return torrent.max_ratio


def effective_seeding_time_limit(torrent: Torrent) -> int:
    if torrent.seeding_time_limit >= 0:
        return torrent.seeding_time_limit
    return torrent.max_seeding_time


def seed_goal_met(torrent: Torrent) -> bool:
    """Return True when qBittorrent's share limits are discharged or seeding has stopped."""
    if torrent.state in STOPPED_SEED_STATES:
        return True
    ratio_limit = effective_ratio_limit(torrent)
    time_limit = effective_seeding_time_limit(torrent)
    ratio_ok = ratio_limit >= 0 and torrent.ratio >= ratio_limit
    time_ok = time_limit >= 0 and torrent.seeding_time >= time_limit
    if ratio_limit < 0 and time_limit < 0:
        return False
    return ratio_ok or time_ok
