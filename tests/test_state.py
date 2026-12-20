from scryer_sentinel.state import StateStore


def test_state_persists_across_reloads(tmp_path):
    path = tmp_path / "state.json"
    store = StateStore(str(path))
    store.observe_stuck("ABC", "stalled_dl", 0.1, now=1000.0)
    store.save()

    reloaded = StateStore(str(path))
    reloaded.load()
    record = reloaded.get("abc")
    assert record is not None
    assert record.kind == "stalled_dl"
    assert record.first_seen_stuck == 1000.0
    assert record.last_progress == 0.1


def test_progress_advance_resets_timer(tmp_path):
    store = StateStore(str(tmp_path / "state.json"))
    first = store.observe_stuck("abc", "stalled_dl", 0.10, now=1000.0)
    later = store.observe_stuck("abc", "stalled_dl", 0.10, now=1600.0)
    assert later.first_seen_stuck == first.first_seen_stuck

    reset = store.observe_stuck("abc", "stalled_dl", 0.25, now=1700.0)
    assert reset.first_seen_stuck == 1700.0
    assert reset.last_progress == 0.25


def test_kind_change_resets_timer(tmp_path):
    store = StateStore(str(tmp_path / "state.json"))
    store.observe_stuck("abc", "meta_dl", 0.0, now=1000.0)
    changed = store.observe_stuck("abc", "stalled_dl", 0.0, now=1300.0)
    assert changed.first_seen_stuck == 1300.0
    assert changed.kind == "stalled_dl"


def test_prune_missing_hashes(tmp_path):
    store = StateStore(str(tmp_path / "state.json"))
    store.observe_stuck("keep", "meta_dl", 0.0, now=1.0)
    store.observe_stuck("drop", "meta_dl", 0.0, now=1.0)
    store.prune_missing({"keep"})
    assert store.get("keep") is not None
    assert store.get("drop") is None
