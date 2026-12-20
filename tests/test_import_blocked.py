from scryer_sentinel.media import (
    parse_identical_content_reason,
    reasons_include_identical_content,
    verify_library_file,
)
from scryer_sentinel.qbittorrent import Torrent, seed_goal_met
from tests.conftest import torrent_payload


def test_parse_identical_content_reason_with_size():
    parsed = parse_identical_content_reason(
        "destination exists with identical contents (123456 bytes)"
    )
    assert parsed.matched is True
    assert parsed.size_bytes == 123456


def test_parse_identical_content_reason_without_size():
    parsed = parse_identical_content_reason("Destination exists with identical contents")
    assert parsed.matched is True
    assert parsed.size_bytes is None


def test_unrelated_block_reason_is_ignored():
    parsed = parse_identical_content_reason("insufficient disk space")
    assert parsed.matched is False


def test_reasons_scan_all_status_messages():
    match = reasons_include_identical_content(
        ["queued", "destination exists with identical contents (42 bytes)"]
    )
    assert match.matched is True
    assert match.size_bytes == 42


def test_file_size_verification(tmp_path):
    media = tmp_path / "media"
    movie_dir = media / "Example Movie (2024)"
    movie_dir.mkdir(parents=True)
    target = movie_dir / "Example.Movie.2024.mkv"
    target.write_bytes(b"x" * 2048)

    skipped = verify_library_file("", 2048, torrent_name="Example.Movie.2024")
    assert skipped.checked is False
    assert skipped.ok is True

    matched = verify_library_file(str(media), 2048, torrent_name="Example.Movie.2024")
    assert matched.ok is True
    assert matched.size_matches is True

    mismatched = verify_library_file(str(media), 99, torrent_name="Example.Movie.2024")
    assert mismatched.ok is False
    assert mismatched.size_matches is False


def test_seed_goal_stopped_state_counts_as_met():
    torrent = Torrent.from_api(torrent_payload(state="stoppedUP", progress=1.0, ratio=0.1))
    assert seed_goal_met(torrent) is True
    paused = Torrent.from_api(torrent_payload(state="pausedUP", progress=1.0, ratio=0.1))
    assert seed_goal_met(paused) is True


def test_seed_goal_ratio_limit():
    unmet = Torrent.from_api(
        torrent_payload(state="uploading", progress=1.0, ratio=0.2, ratio_limit=1.0)
    )
    met = Torrent.from_api(
        torrent_payload(state="uploading", progress=1.0, ratio=1.5, ratio_limit=1.0)
    )
    assert seed_goal_met(unmet) is False
    assert seed_goal_met(met) is True
