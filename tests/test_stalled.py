from scryer_sentinel.qbittorrent import Torrent
from scryer_sentinel.stalled import META_DL, STALLED_DL, classify_stuck, timeout_seconds
from tests.conftest import torrent_payload


def _torrent(**overrides) -> Torrent:
    return Torrent.from_api(torrent_payload(**overrides))


def test_metadl_classification():
    torrent = _torrent(state="metaDL", progress=0.0)
    assert classify_stuck(torrent, min_speed_bytes_per_sec=0) == META_DL


def test_stalleddl_classification():
    torrent = _torrent(state="stalledDL", progress=0.4, dlspeed=0)
    assert classify_stuck(torrent, min_speed_bytes_per_sec=0) == STALLED_DL


def test_downloading_zero_progress_is_stalled():
    torrent = _torrent(state="downloading", progress=0.0, dlspeed=5000)
    assert classify_stuck(torrent, min_speed_bytes_per_sec=0) == STALLED_DL


def test_downloading_below_min_speed_is_stalled():
    torrent = _torrent(state="downloading", progress=0.2, dlspeed=10)
    assert classify_stuck(torrent, min_speed_bytes_per_sec=50) == STALLED_DL


def test_healthy_download_is_not_stuck():
    torrent = _torrent(state="downloading", progress=0.4, dlspeed=5000)
    assert classify_stuck(torrent, min_speed_bytes_per_sec=0) is None


def test_timeouts_differ_for_meta_and_stalled():
    assert timeout_seconds(META_DL, 30, 60) == 1800
    assert timeout_seconds(STALLED_DL, 30, 60) == 3600


def test_meta_timeout_fires_before_stalled_timeout(config, clients, fake_session):
    from scryer_sentinel.cleaner import QueueCleaner
    from scryer_sentinel.state import StateStore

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
