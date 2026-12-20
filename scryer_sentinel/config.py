"""Environment-driven configuration."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _env(name: str, default: str = "") -> str:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip()


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return int(raw.strip())


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return float(raw.strip())


def _split_csv(value: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in value.split(",") if part.strip())


@dataclass(frozen=True)
class Config:
    dry_run: bool = True
    poll_interval_seconds: int = 300
    qbit_url: str = "http://qbittorrent:8080"
    qbit_username: str = ""
    qbit_password: str = ""
    scryer_url: str = "http://scryer:8080"
    scryer_api_key: str = ""
    scryer_api_key_header: str = "Authorization"
    scryer_categories: tuple[str, ...] = ("movie", "series", "anime")
    meta_dl_timeout_minutes: int = 30
    stalled_dl_timeout_minutes: int = 60
    min_speed_bytes_per_sec: int = 0
    blocklist_and_research: bool = True
    require_seed_goal_met: bool = True
    import_blocked_delete_files: bool = False
    clean_orphaned_import_blocked: bool = False
    media_root: str = ""
    state_path: str = "/config/state.json"
    log_level: str = "INFO"
    request_timeout_seconds: float = 30.0

    @property
    def secrets(self) -> tuple[str, ...]:
        return tuple(value for value in (self.qbit_password, self.scryer_api_key) if value)

    @classmethod
    def from_env(cls) -> "Config":
        categories = _split_csv(_env("SCRYER_CATEGORIES", "movie,series,anime"))
        return cls(
            dry_run=_env_bool("DRY_RUN", True),
            poll_interval_seconds=_env_int("POLL_INTERVAL_SECONDS", 300),
            qbit_url=_env("QBIT_URL", "http://qbittorrent:8080").rstrip("/"),
            qbit_username=_env("QBIT_USERNAME", ""),
            qbit_password=_env("QBIT_PASSWORD", ""),
            scryer_url=_env("SCRYER_URL", "http://scryer:8080").rstrip("/"),
            scryer_api_key=_env("SCRYER_API_KEY", ""),
            scryer_api_key_header=_env("SCRYER_API_KEY_HEADER", "Authorization"),
            scryer_categories=categories or ("movie", "series", "anime"),
            meta_dl_timeout_minutes=_env_int("META_DL_TIMEOUT_MINUTES", 30),
            stalled_dl_timeout_minutes=_env_int("STALLED_DL_TIMEOUT_MINUTES", 60),
            min_speed_bytes_per_sec=_env_int("MIN_SPEED_BYTES_PER_SEC", 0),
            blocklist_and_research=_env_bool("BLOCKLIST_AND_RESEARCH", True),
            require_seed_goal_met=_env_bool("REQUIRE_SEED_GOAL_MET", True),
            import_blocked_delete_files=_env_bool("IMPORT_BLOCKED_DELETE_FILES", False),
            clean_orphaned_import_blocked=_env_bool("CLEAN_ORPHANED_IMPORT_BLOCKED", False),
            media_root=_env("MEDIA_ROOT", ""),
            state_path=_env("STATE_PATH", "/config/state.json"),
            log_level=_env("LOG_LEVEL", "INFO"),
            request_timeout_seconds=_env_float("REQUEST_TIMEOUT_SECONDS", 30.0),
        )
