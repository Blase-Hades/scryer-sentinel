from dataclasses import replace

from scryer_sentinel.cleaner import QueueCleaner
from scryer_sentinel.inspect_schema import inspect_schema
from scryer_sentinel.state import StateStore
from tests.conftest import queue_item_payload, torrent_payload


def _live(config):
    return replace(config, dry_run=False)


def test_tracked_stall_uses_scryer_blocklist_and_search(config, clients, fake_session):
    qbit, scryer = clients
    live = _live(config)
    fake_session.torrents = [torrent_payload(hash="dead01", state="metaDL")]
    fake_session.queue_items = [queue_item_payload(downloadClientItemId="dead01")]
    store = StateStore(live.state_path)
    clock = {"now": 100.0}
    cleaner = QueueCleaner(live, qbit, scryer, store, clock=lambda: clock["now"])
    cleaner.run_once()
    clock["now"] = 100.0 + 31 * 60
    result = cleaner.run_once()

    assert result.stalled_actions == 1
    queries = [
        str((call.json_body or {}).get("query") or "")
        for call in fake_session.calls
        if call.url.endswith("/graphql")
    ]
    joined = "\n".join(queries)
    assert "markTrackedDownloadFailed" in joined
    assert "deleteDownload" in joined
    assert "triggerAcquisitionSearch" in joined
    assert fake_session.delete_payloads() == []


def test_untracked_stall_deletes_from_qbittorrent(config, clients, fake_session):
    qbit, scryer = clients
    live = _live(config)
    fake_session.torrents = [torrent_payload(hash="orphan1", state="stalledDL", progress=0.0)]
    fake_session.queue_items = []
    store = StateStore(live.state_path)
    clock = {"now": 100.0}
    cleaner = QueueCleaner(live, qbit, scryer, store, clock=lambda: clock["now"])
    cleaner.run_once()
    clock["now"] = 100.0 + 61 * 60
    cleaner.run_once()

    payloads = fake_session.delete_payloads()
    assert payloads == [{"hashes": "orphan1", "deleteFiles": "true"}]


def test_import_blocked_live_cleanup_keeps_files(config, clients, fake_session, tmp_path):
    qbit, scryer = clients
    media = tmp_path / "media"
    media.mkdir()
    (media / "Example.Movie.2024.mkv").write_bytes(b"x" * 1000)
    live = replace(config, dry_run=False, media_root=str(media))
    fake_session.torrents = [
        torrent_payload(
            hash="done01",
            name="Example.Movie.2024",
            state="pausedUP",
            progress=1.0,
            completion_on=10,
        )
    ]
    blocked = queue_item_payload(
        downloadClientItemId="done01",
        displayState="IMPORT_BLOCKED",
        trackedState="IMPORT_BLOCKED",
        importErrorMessage="destination exists with identical contents (1000 bytes)",
        seedingState="GOAL_MET",
    )
    fake_session.queue_items = [blocked]
    fake_session.blocked_items = [blocked]
    store = StateStore(live.state_path)
    cleaner = QueueCleaner(live, qbit, scryer, store, clock=lambda: 50.0)
    result = cleaner.run_once()

    assert result.import_blocked_actions == 1
    assert fake_session.delete_payloads() == [{"hashes": "done01", "deleteFiles": "false"}]
    queries = [
        str((call.json_body or {}).get("query") or "")
        for call in fake_session.calls
        if call.url.endswith("/graphql")
    ]
    assert any("ignoreTrackedDownload" in query for query in queries)


def test_inspect_reports_compatible_schema(clients, fake_session):
    _qbit, scryer = clients
    report = inspect_schema(scryer)
    assert report.compatible is True
    assert report.query_root == "QueryRoot"
    assert report.mutation_root == "MutationRoot"
    rendered = report.render()
    assert "downloadQueuePage" in rendered
    assert "markTrackedDownloadFailed" in rendered
    assert "0.23.3" in rendered
    assert "QueryRoot" in rendered
    assert "__typename" in rendered
    queries = [
        str((call.json_body or {}).get("query") or "")
        for call in fake_session.calls
        if call.url.endswith("/graphql")
    ]
    joined = "\n".join(queries)
    assert "__schema" in joined
    assert 'name: "Query"' not in joined
    assert 'name: "Mutation"' not in joined


def test_logs_do_not_include_secrets(config, clients, fake_session, caplog):
    import logging

    from scryer_sentinel.logging_setup import setup_logging

    logger = setup_logging("INFO", config.secrets)
    logger.propagate = True
    qbit, scryer = clients
    fake_session.torrents = []
    store = StateStore(config.state_path)
    cleaner = QueueCleaner(config, qbit, scryer, store, clock=lambda: 1.0)
    with caplog.at_level(logging.INFO, logger="scryer_sentinel"):
        cleaner.run_once()
        logger.info("password=%s api_key=%s", config.qbit_password, config.scryer_api_key)
    combined = caplog.text
    assert "secret-password" not in combined
    assert "ska_secret_key" not in combined
    assert "session-cookie-value" not in combined
