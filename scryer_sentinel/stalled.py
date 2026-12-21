"""Stuck-state classification for qBittorrent torrents."""

from __future__ import annotations

from scryer_sentinel.qbittorrent import Torrent

META_DL = "meta_dl"
STALLED_DL = "stalled_dl"


def classify_stuck(torrent: Torrent, min_speed_bytes_per_sec: int) -> str | None:
    """Return the stuck class for a torrent, or None when it is healthy."""
    state = torrent.state
    # Force-started metadata fetches stay in forcedMetaDL and never flip to metaDL.
    if state in {"metaDL", "forcedMetaDL"}:
        return META_DL
    if state == "stalledDL":
        return STALLED_DL
    if state in {"downloading", "forcedDL"}:
        if torrent.progress <= 0:
            return STALLED_DL
        # Force-started downloads stay in forcedDL even at 0 B/s; qBittorrent does
        # not transition them to stalledDL. Treat zero speed as stalled regardless
        # of partial progress so the stalled timeout still applies.
        if state == "forcedDL" and torrent.dlspeed <= 0:
            return STALLED_DL
        # A configured floor of 0 means "strictly below 0", which a download
        # speed cannot be. Operators raise the floor to catch near-zero speeds.
        if min_speed_bytes_per_sec > 0 and torrent.dlspeed < min_speed_bytes_per_sec:
            return STALLED_DL
    return None


def timeout_seconds(kind: str, meta_dl_minutes: int, stalled_dl_minutes: int) -> int:
    if kind == META_DL:
        return meta_dl_minutes * 60
    return stalled_dl_minutes * 60
