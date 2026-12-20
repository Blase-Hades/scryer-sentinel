from dataclasses import replace

from scryer_sentinel.cleaner import QueueCleaner
from scryer_sentinel.state import StateStore
from tests.conftest import queue_item_payload


def _blocked_orphan(**overrides):
    payload = queue_item_payload(
        downloadClientItemId="gone01",
        titleName="Example Movie",
        displayState="IMPORT_BLOCKED",
        trackedState="IMPORT_BLOCKED",
        importErrorMessage="destination exists with identical contents (1000 bytes)",
        seedingState="GOAL_MET",
        sizeBytes=1000,
    )
    payload.update(overrides)
    return payload


def _run(config, clients, fake_session, blocked):
    qbit, scryer = clients
    fake_session.torrents = []
    fake_session.queue_items = [blocked]
    fake_session.blocked_items = [blocked]
    store = StateStore(config.state_path)
    cleaner = QueueCleaner(config, qbit, scryer, store, clock=lambda: 10.0)
    return cleaner.run_once()


def _ignore_called(fake_session) -> bool:
    return any(
        "ignoreTrackedDownload" in str((call.json_body or {}).get("query") or "")
        for call in fake_session.calls
        if call.url.endswith("/graphql")
    )


def test_orphaned_import_blocked_cleared_when_enabled_and_file_verified(
    config, clients, fake_session, tmp_path
):
    media = tmp_path / "data"
    media.mkdir()
    (media / "Example Movie.mkv").write_bytes(b"x" * 1000)
    live = replace(
        config,
        dry_run=False,
        clean_orphaned_import_blocked=True,
        media_root=str(media),
    )

    result = _run(live, clients, fake_session, _blocked_orphan())

    assert result.import_blocked_actions == 1
    assert result.errors == 0
    assert _ignore_called(fake_session)
    assert fake_session.delete_payloads() == []


def test_orphaned_import_blocked_dry_run_logs_without_mutation(
    config, clients, fake_session, tmp_path, caplog
):
    import logging

    media = tmp_path / "data"
    media.mkdir()
    (media / "Example Movie.mkv").write_bytes(b"x" * 1000)
    dry = replace(
        config,
        dry_run=True,
        clean_orphaned_import_blocked=True,
        media_root=str(media),
    )
    with caplog.at_level(logging.INFO, logger="scryer_sentinel"):
        result = _run(dry, clients, fake_session, _blocked_orphan())

    assert result.import_blocked_actions == 1
    assert _ignore_called(fake_session) is False
    assert fake_session.mutation_calls() == []


def test_orphaned_import_blocked_skipped_when_disabled(config, clients, fake_session, tmp_path):
    media = tmp_path / "data"
    media.mkdir()
    (media / "Example Movie.mkv").write_bytes(b"x" * 1000)
    live = replace(
        config,
        dry_run=False,
        clean_orphaned_import_blocked=False,
        media_root=str(media),
    )

    result = _run(live, clients, fake_session, _blocked_orphan())

    assert result.import_blocked_actions == 0
    assert _ignore_called(fake_session) is False


def test_orphaned_import_blocked_skipped_when_media_root_unmounted(
    config, clients, fake_session
):
    live = replace(
        config,
        dry_run=False,
        clean_orphaned_import_blocked=True,
        media_root="",
    )

    result = _run(live, clients, fake_session, _blocked_orphan())

    assert result.import_blocked_actions == 0
    assert _ignore_called(fake_session) is False


def test_orphaned_import_blocked_skipped_when_media_root_missing_directory(
    config, clients, fake_session, tmp_path
):
    live = replace(
        config,
        dry_run=False,
        clean_orphaned_import_blocked=True,
        media_root=str(tmp_path / "not-mounted"),
    )

    result = _run(live, clients, fake_session, _blocked_orphan())

    assert result.import_blocked_actions == 0
    assert _ignore_called(fake_session) is False


def test_orphaned_import_blocked_skipped_when_file_missing(
    config, clients, fake_session, tmp_path
):
    media = tmp_path / "data"
    media.mkdir()
    live = replace(
        config,
        dry_run=False,
        clean_orphaned_import_blocked=True,
        media_root=str(media),
    )

    result = _run(live, clients, fake_session, _blocked_orphan())

    assert result.import_blocked_actions == 0
    assert _ignore_called(fake_session) is False


def test_orphaned_import_blocked_skipped_when_file_empty(
    config, clients, fake_session, tmp_path
):
    media = tmp_path / "data"
    media.mkdir()
    (media / "Example Movie.mkv").write_bytes(b"")
    live = replace(
        config,
        dry_run=False,
        clean_orphaned_import_blocked=True,
        media_root=str(media),
    )

    result = _run(live, clients, fake_session, _blocked_orphan(importErrorMessage="destination exists with identical contents"))

    assert result.import_blocked_actions == 0
    assert _ignore_called(fake_session) is False
