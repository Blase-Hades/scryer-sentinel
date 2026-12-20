"""Persisted first-seen-stuck timers for stalled torrents."""

from __future__ import annotations

import json
import logging
import os
import tempfile
from dataclasses import asdict, dataclass
from typing import Any

logger = logging.getLogger("scryer_sentinel")


@dataclass
class StuckRecord:
    kind: str
    first_seen_stuck: float
    last_progress: float
    last_seen: float

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "StuckRecord":
        return cls(
            kind=str(payload.get("kind") or ""),
            first_seen_stuck=float(payload.get("first_seen_stuck") or 0.0),
            last_progress=float(payload.get("last_progress") or 0.0),
            last_seen=float(payload.get("last_seen") or 0.0),
        )


class StateStore:
    """JSON state file that survives container restarts."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.torrents: dict[str, StuckRecord] = {}

    def load(self) -> None:
        if not os.path.exists(self.path):
            self.torrents = {}
            return
        try:
            with open(self.path, encoding="utf-8") as handle:
                payload = json.load(handle)
        except (OSError, json.JSONDecodeError) as exc:
            logger.error("Unable to read state file %s: %s", self.path, exc)
            self.torrents = {}
            return
        records = payload.get("torrents") if isinstance(payload, dict) else None
        loaded: dict[str, StuckRecord] = {}
        if isinstance(records, dict):
            for torrent_hash, record in records.items():
                if isinstance(record, dict):
                    loaded[str(torrent_hash).lower()] = StuckRecord.from_dict(record)
        self.torrents = loaded

    def save(self) -> None:
        directory = os.path.dirname(self.path) or "."
        os.makedirs(directory, exist_ok=True)
        payload = {
            "version": 1,
            "torrents": {key: asdict(record) for key, record in sorted(self.torrents.items())},
        }
        fd, tmp_path = tempfile.mkstemp(prefix=".state-", suffix=".json", dir=directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2, sort_keys=True)
                handle.write("\n")
            os.replace(tmp_path, self.path)
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise

    def get(self, torrent_hash: str) -> StuckRecord | None:
        return self.torrents.get(torrent_hash.lower())

    def observe_stuck(
        self,
        torrent_hash: str,
        kind: str,
        progress: float,
        now: float,
    ) -> StuckRecord:
        key = torrent_hash.lower()
        existing = self.torrents.get(key)
        if existing is None or existing.kind != kind or progress > existing.last_progress:
            record = StuckRecord(
                kind=kind,
                first_seen_stuck=now,
                last_progress=progress,
                last_seen=now,
            )
        else:
            record = StuckRecord(
                kind=existing.kind,
                first_seen_stuck=existing.first_seen_stuck,
                last_progress=max(existing.last_progress, progress),
                last_seen=now,
            )
        self.torrents[key] = record
        return record

    def clear(self, torrent_hash: str) -> None:
        self.torrents.pop(torrent_hash.lower(), None)

    def prune_missing(self, active_hashes: set[str]) -> None:
        normalized = {item.lower() for item in active_hashes}
        for torrent_hash in list(self.torrents):
            if torrent_hash not in normalized:
                self.torrents.pop(torrent_hash, None)
