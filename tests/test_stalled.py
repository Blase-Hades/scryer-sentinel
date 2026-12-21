from dataclasses import replace

from scryer_sentinel.cleaner import QueueCleaner
from scryer_sentinel.qbittorrent import Torrent
from scryer_sentinel.stalled import META_DL, STALLED_DL, classify_stuck, timeout_seconds
from scryer_sentinel.state import StateStore
from tests.conftest import torrent_payload


def _torrent(**overrides) -> Torrent:
    return Torrent.from_api(torrent_payload(**overrides))


def test_metadl_classification():
    torrent = _torrent(state="metaDL", progress=0.0)
    assert classify_stuck(torrent, min_speed_bytes_per_sec=0) == META_DL


def test_forced_metadl_classification():
    torrent = _torrent(state="forcedMetaDL", progress=0.0, dlspeed=0)
    assert classify_stuck(torrent, min_speed_bytes_per_sec=0) == META_DL


def test_stalleddl_classification():
    torrent = _torrent(state="stalledDL", progress=0.4, dlspeed=0)
    assert classify_stuck(torrent, min_speed_bytes_per_sec=0) == STALLED_DL


def test_downloading_zero_progress_is_stalled():
    torrent = _torrent(state="downloading", progress=0.0, dlspeed=5000)
    assert classify_stuck(torrent, min_speed_bytes_per_sec=0) == STALLED_DL


def test_forceddl_zero_progress_is_stalled():
    torrent = _torrent(state="forcedDL", progress=0.0, dlspeed=0)
    assert classify_stuck(torrent, min_speed_bytes_per_sec=0) == STALLED_DL


def test_forceddl_partial_progress_zero_speed_is_stalled():
    torrent = _torrent(state="forcedDL", progress=0.12, dlspeed=0)
    assert classify_stuck(torrent, min_speed_bytes_per_sec=0) == STALLED_DL


def test_forceddl_actively_downloading_is_not_stuck():
    torrent = _torrent(state="forcedDL", progress=0.12, dlspeed=5000)
    assert classify_stuck(torrent, min_speed_bytes_per_sec=0) is None


def test_downloading_partial_progress_zero_speed_is_not_stuck_by_default():
    # Normal downloads rely on qBittorrent transitioning to stalledDL.
    torrent = _torrent(state="downloading", progress=0.12, dlspeed=0)
    assert classify_stuck(torrent, min_speed_bytes_per_sec=0) is None


def test_downloading_below_min_speed_is_stalled():
    torrent = _torrent(state="downloading", progress=0.2, dlspeed=10)
    assert classify_stuck(torrent, min_speed_bytes_per_sec=50) == STALLED_DL


def test_forceddl_below_min_speed_is_stalled():
    torrent = _torrent(state="forcedDL", progress=0.2, dlspeed=10)
    assert classify_stuck(torrent, min_speed_bytes_per_sec=50) == STALLED_DL


def test_healthy_download_is_not_stuck():
    torrent = _torrent(state="downloading", progress=0.4, dlspeed=5000)
    assert classify_stuck(torrent, min_speed_bytes_per_sec=0) is None


def test_timeouts_differ_for_meta_and_stalled():
    assert timeout_seconds(META_DL, 30, 60) == 1800
    assert timeout_seconds(STALLED_DL, 30, 60) == 3600


def test_meta_timeout_fires_before_stalled_timeout(config, clients, fake_session):
    qbit, scryer = clients
    fake_session.torrents = [torrent_payload(state="metaDL", hash="meta1")]
    fake_session.queue_items = []
    store = StateStore(config.state_path)
    clock = {"now": 1_000.0}
    cleaner = QueueCleaner(config, qbit, scryer, store, clock=lambda: clock["now"])

    cleaner.run_once()
    clock["now"] = 1_000.0 + 31 * 60
    result = cleaner.run_once()
    assert result.stalled_actions == 1

    fake_session.torrents = [torrent_payload(state="stalledDL", hash="stall1", progress=0.2)]
    store = StateStore(config.state_path)
    cleaner = QueueCleaner(config, qbit, scryer, store, clock=lambda: clock["now"])
    clock["now"] = 10_000.0
    cleaner.run_once()
    clock["now"] = 10_000.0 + 31 * 60
    result = cleaner.run_once()
    assert result.stalled_actions == 0
    clock["now"] = 10_000.0 + 61 * 60
    result = cleaner.run_once()
    assert result.stalled_actions == 1


def test_forced_metadl_tracked_and_cleaned_after_meta_timeout(config, clients, fake_session):
    live = replace(config, dry_run=False)
    qbit, scryer = clients
    fake_session.torrents = [
        torrent_payload(state="forcedMetaDL", hash="fmeta1", progress=0.0, dlspeed=0)
    ]
    fake_session.queue_items = []
    store = StateStore(live.state_path)
    clock = {"now": 2_000.0}
    cleaner = QueueCleaner(live, qbit, scryer, store, clock=lambda: clock["now"])

    result = cleaner.run_once()
    assert result.stalled_actions == 0
    assert store.get("fmeta1") is not None
    assert store.get("fmeta1").kind == META_DL

    clock["now"] = 2_000.0 + 31 * 60
    result = cleaner.run_once()
    assert result.stalled_actions == 1
    assert store.get("fmeta1") is None
    assert any(
        call.url.endswith("/api/v2/torrents/delete") for call in fake_session.calls
    )


def test_forceddl_partial_progress_tracked_and_cleaned_after_stalled_timeout(
    config, clients, fake_session
):
    live = replace(config, dry_run=False)
    qbit, scryer = clients
    fake_session.torrents = [
        torrent_payload(state="forcedDL", hash="fdl1", progress=0.10, dlspeed=0)
    ]
    fake_session.queue_items = []
    store = StateStore(live.state_path)
    clock = {"now": 3_000.0}
    cleaner = QueueCleaner(live, qbit, scryer, store, clock=lambda: clock["now"])

    result = cleaner.run_once()
    assert result.stalled_actions == 0
    record = store.get("fdl1")
    assert record is not None
    assert record.kind == STALLED_DL
    assert record.last_progress == 0.10

    clock["now"] = 3_000.0 + 31 * 60
    result = cleaner.run_once()
    assert result.stalled_actions == 0
    assert store.get("fdl1").first_seen_stuck == 3_000.0

    clock["now"] = 3_000.0 + 61 * 60
    result = cleaner.run_once()
    assert result.stalled_actions == 1
    assert store.get("fdl1") is None
    assert any(
        call.url.endswith("/api/v2/torrents/delete") for call in fake_session.calls
    )


def test_forceddl_actively_downloading_is_not_tracked(config, clients, fake_session):
    qbit, scryer = clients
    fake_session.torrents = [
        torrent_payload(state="forcedDL", hash="fdl2", progress=0.10, dlspeed=8_000)
    ]
    fake_session.queue_items = []
    store = StateStore(config.state_path)
    clock = {"now": 4_000.0}
    cleaner = QueueCleaner(config, qbit, scryer, store, clock=lambda: clock["now"])

    result = cleaner.run_once()
    assert result.stalled_actions == 0
    assert store.get("fdl2") is None

    clock["now"] = 4_000.0 + 61 * 60
    result = cleaner.run_once()
    assert result.stalled_actions == 0
    assert store.get("fdl2") is None


def test_forceddl_resume_clears_stuck_timer(config, clients, fake_session):
    qbit, scryer = clients
    fake_session.torrents = [
        torrent_payload(state="forcedDL", hash="fdl3", progress=0.08, dlspeed=0)
    ]
    fake_session.queue_items = []
    store = StateStore(config.state_path)
    clock = {"now": 5_000.0}
    cleaner = QueueCleaner(config, qbit, scryer, store, clock=lambda: clock["now"])

    cleaner.run_once()
    assert store.get("fdl3") is not None
    first_seen = store.get("fdl3").first_seen_stuck

    # Resume downloading: should clear tracking entirely.
    clock["now"] = 5_000.0 + 20 * 60
    fake_session.torrents = [
        torrent_payload(state="forcedDL", hash="fdl3", progress=0.08, dlspeed=12_000)
    ]
    result = cleaner.run_once()
    assert result.stalled_actions == 0
    assert store.get("fdl3") is None

    # Stall again later: timer must restart, not inherit the old first_seen.
    clock["now"] = 5_000.0 + 25 * 60
    fake_session.torrents = [
        torrent_payload(state="forcedDL", hash="fdl3", progress=0.09, dlspeed=0)
    ]
    cleaner.run_once()
    resumed = store.get("fdl3")
    assert resumed is not None
    assert resumed.first_seen_stuck == clock["now"]
    assert resumed.first_seen_stuck != first_seen

    clock["now"] = resumed.first_seen_stuck + 31 * 60
    result = cleaner.run_once()
    assert result.stalled_actions == 0

    clock["now"] = resumed.first_seen_stuck + 61 * 60
    result = cleaner.run_once()
    assert result.stalled_actions == 1


def test_forceddl_progress_advance_resets_stuck_timer(config, clients, fake_session):
    qbit, scryer = clients
    fake_session.torrents = [
        torrent_payload(state="forcedDL", hash="fdl4", progress=0.08, dlspeed=0)
    ]
    fake_session.queue_items = []
    store = StateStore(config.state_path)
    clock = {"now": 6_000.0}
    cleaner = QueueCleaner(config, qbit, scryer, store, clock=lambda: clock["now"])

    cleaner.run_once()
    assert store.get("fdl4").first_seen_stuck == 6_000.0

    clock["now"] = 6_000.0 + 40 * 60
    fake_session.torrents = [
        torrent_payload(state="forcedDL", hash="fdl4", progress=0.11, dlspeed=0)
    ]
    cleaner.run_once()
    reset = store.get("fdl4")
    assert reset is not None
    assert reset.first_seen_stuck == clock["now"]
    assert reset.last_progress == 0.11

    clock["now"] = reset.first_seen_stuck + 61 * 60
    result = cleaner.run_once()
    assert result.stalled_actions == 1
