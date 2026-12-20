from scryer_sentinel.cleaner import QueueCleaner
from scryer_sentinel.state import StateStore
from tests.conftest import queue_item_payload, torrent_payload


def test_dry_run_makes_zero_mutation_http_calls(config, clients, fake_session):
    qbit, scryer = clients
    fake_session.torrents = [
        torrent_payload(hash="dead01", state="stalledDL", progress=0.1, category="movie"),
        torrent_payload(
            hash="done01",
            name="Example.Movie.2024",
            state="stoppedUP",
            progress=1.0,
            category="movie",
            completion_on=1,
        ),
    ]
    fake_session.queue_items = [
        queue_item_payload(downloadClientItemId="dead01", titleId="title-dead"),
        queue_item_payload(
            downloadClientItemId="done01",
            titleId="title-done",
            displayState="IMPORT_BLOCKED",
            trackedState="IMPORT_BLOCKED",
            importErrorMessage="destination exists with identical contents (1000 bytes)",
            seedingState="GOAL_MET",
        ),
    ]
    fake_session.blocked_items = [fake_session.queue_items[1]]

    store = StateStore(config.state_path)
    clock = {"now": 5_000.0}
    cleaner = QueueCleaner(config, qbit, scryer, store, clock=lambda: clock["now"])
    cleaner.run_once()
    clock["now"] = 5_000.0 + 61 * 60
    result = cleaner.run_once()

    assert config.dry_run is True
    assert result.stalled_actions == 1
    assert result.import_blocked_actions == 1
    assert fake_session.mutation_calls() == []
    assert fake_session.delete_payloads() == []
    for call in fake_session.calls:
        if call.method == "POST" and call.url.endswith("/graphql"):
            query = str((call.json_body or {}).get("query") or "")
            assert "mutation" not in query
