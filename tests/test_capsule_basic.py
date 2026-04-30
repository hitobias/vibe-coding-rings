"""
Basic capsule.py tests: write/read/list/atomicity/corruption.
"""
from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

import pytest

import capsule
import config
import data_collector
from config import Goals


@pytest.fixture
def isolated_paths(tmp_path, monkeypatch):
    """Redirect CAPSULE_DIR + SETTINGS_HISTORY_FILE + CONFIG_FILE to tmp."""
    config_file = tmp_path / "config.json"
    history_file = tmp_path / "settings_history.jsonl"
    capsule_dir = tmp_path / "capsules"
    capsule_dir.mkdir()
    monkeypatch.setattr(config, "CONFIG_FILE", config_file)
    monkeypatch.setattr(config, "SETTINGS_HISTORY_FILE", history_file)
    monkeypatch.setattr(config, "CAPSULE_DIR", capsule_dir)
    monkeypatch.setattr(capsule, "CAPSULE_DIR", capsule_dir)
    monkeypatch.setattr(capsule, "SETTINGS_HISTORY_FILE", history_file)
    yield {"config": config_file, "history": history_file, "capsule": capsule_dir}


@pytest.fixture(autouse=True)
def clear_collector_caches():
    data_collector._cache.clear()
    data_collector._immutable_cache.clear()
    data_collector._immutable_agent_cache.clear()
    yield
    data_collector._cache.clear()
    data_collector._immutable_cache.clear()
    data_collector._immutable_agent_cache.clear()


def _utc_now(year, month, day):
    tz = datetime.now().astimezone().tzinfo
    return datetime(year, month, day, 12, 0, 0, tzinfo=tz)


def test_period_id_from_date():
    assert capsule.period_id_from_date(date(2026, 4, 15)) == "2026-04"
    assert capsule.period_id_from_date(date(2026, 12, 31)) == "2026-12"


def test_period_bounds():
    s, e = capsule.period_bounds("2026-04")
    assert s == date(2026, 4, 1)
    assert e == date(2026, 4, 30)
    s, e = capsule.period_bounds("2026-02")
    assert s == date(2026, 2, 1)
    assert e == date(2026, 2, 28)
    s, e = capsule.period_bounds("2024-02")  # leap
    assert e == date(2024, 2, 29)
    s, e = capsule.period_bounds("2026-12")
    assert e == date(2026, 12, 31)


def test_prev_period_id():
    assert capsule.prev_period_id("2026-05") == "2026-04"
    assert capsule.prev_period_id("2026-01") == "2025-12"


def test_current_period_id_uses_local_today():
    now = _utc_now(2026, 4, 15)
    assert capsule.current_period_id(now=now) == "2026-04"


def test_read_snapshot_missing_returns_none(isolated_paths):
    assert capsule.read_snapshot("2025-01") is None


def test_read_snapshot_corrupted_returns_none(isolated_paths):
    # Write a non-JSON file for a valid period_id name
    (isolated_paths["capsule"] / "2025-01.json").write_text("{not json")
    assert capsule.read_snapshot("2025-01") is None


def test_read_snapshot_wrong_period_id_returns_none(isolated_paths):
    """Snapshot file claims a different period.id than the filename — treat as corrupt."""
    bad = {
        "period": {"id": "2099-99", "kind": "month"},
        "totals": {"tokens": 0, "focus_min": 0, "tool_calls": 0},
    }
    (isolated_paths["capsule"] / "2025-01.json").write_text(json.dumps(bad))
    assert capsule.read_snapshot("2025-01") is None


def test_list_snapshots_empty(isolated_paths):
    assert capsule.list_snapshots() == []


def test_list_snapshots_descending(isolated_paths):
    # Pre-populate three valid snapshots
    for pid in ("2026-01", "2026-04", "2025-12"):
        snap = {
            "period": {"id": pid, "kind": "month"},
            "totals": {"tokens": 0, "focus_min": 0, "tool_calls": 0},
        }
        (isolated_paths["capsule"] / f"{pid}.json").write_text(json.dumps(snap))
    result = capsule.list_snapshots()
    assert result == ["2026-04", "2026-01", "2025-12"]


def test_list_snapshots_skips_corrupted_and_misnamed(isolated_paths):
    # Valid
    snap = {"period": {"id": "2026-04"}, "totals": {}}
    (isolated_paths["capsule"] / "2026-04.json").write_text(json.dumps(snap))
    # Corrupt (parses but mismatches filename)
    bad = {"period": {"id": "wrong"}}
    (isolated_paths["capsule"] / "2026-03.json").write_text(json.dumps(bad))
    # Garbage file with valid name
    (isolated_paths["capsule"] / "2026-02.json").write_text("not json")
    # Wrong filename pattern
    (isolated_paths["capsule"] / "random.json").write_text(json.dumps(snap))

    result = capsule.list_snapshots()
    assert result == ["2026-04"]


def test_atomic_write_no_leftover_tmp(isolated_paths):
    snap = {
        "period": {"id": "2026-04", "kind": "month"},
        "totals": {"tokens": 100},
    }
    capsule._atomic_write_json(isolated_paths["capsule"] / "2026-04.json", snap)
    assert (isolated_paths["capsule"] / "2026-04.json").exists()
    assert not list(isolated_paths["capsule"].glob("*.tmp"))


def test_update_snapshot_note(isolated_paths):
    snap = {
        "period": {"id": "2026-04", "kind": "month"},
        "totals": {"tokens": 100},
    }
    (isolated_paths["capsule"] / "2026-04.json").write_text(json.dumps(snap))

    updated = capsule.update_snapshot_note("2026-04", "shipped vibes this month")
    assert updated is not None
    assert updated["user_note"]["text"] == "shipped vibes this month"
    assert updated["user_note"]["edited_at"] is not None

    # Persisted
    on_disk = json.loads((isolated_paths["capsule"] / "2026-04.json").read_text())
    assert on_disk["user_note"]["text"] == "shipped vibes this month"


def test_update_snapshot_note_caps_at_5000_chars(isolated_paths):
    snap = {"period": {"id": "2026-04"}, "totals": {}}
    (isolated_paths["capsule"] / "2026-04.json").write_text(json.dumps(snap))
    long_text = "x" * 6000
    updated = capsule.update_snapshot_note("2026-04", long_text)
    assert updated is not None
    assert len(updated["user_note"]["text"]) == 5000


def test_update_snapshot_note_missing_returns_none(isolated_paths):
    assert capsule.update_snapshot_note("2099-12", "anything") is None
