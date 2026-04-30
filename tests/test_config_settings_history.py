"""
Tests for config.py settings_history.jsonl logging.

Spec (from /plan-eng-review R3):
- First load_config() writes a single _bootstrap synthesis entry.
- Subsequent load_config() calls don't duplicate the bootstrap.
- save_config() with no field changes appends no new events.
- save_config() with N field changes appends N events.
- config.json overwrite is atomic (.tmp + os.replace).
- Settings file errors must NOT break load_config (defensive).
"""
from __future__ import annotations

import json

import pytest

import config
from config import Goals


@pytest.fixture
def isolated_paths(tmp_path, monkeypatch):
    """
    Redirect config + settings_history to a temp dir for each test.
    The module-level constants are computed at import time, so we patch them.
    """
    config_file = tmp_path / "config.json"
    history_file = tmp_path / "settings_history.jsonl"
    capsule_dir = tmp_path / "capsules"
    capsule_dir.mkdir()
    monkeypatch.setattr(config, "CONFIG_FILE", config_file)
    monkeypatch.setattr(config, "SETTINGS_HISTORY_FILE", history_file)
    monkeypatch.setattr(config, "CAPSULE_DIR", capsule_dir)
    yield {"config": config_file, "history": history_file, "capsule": capsule_dir}


def _read_history(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def test_first_load_writes_bootstrap_entry(isolated_paths):
    """No prior config → load_config bootstraps history with the default Goals snapshot."""
    config.load_config()

    events = _read_history(isolated_paths["history"])
    assert len(events) == 1
    assert events[0]["field"] == "_bootstrap"
    assert "ts" in events[0]
    assert events[0]["new"]["tokens"] == 1_000_000
    assert events[0]["new"]["focus_min"] == 120
    assert events[0]["new"]["tool_calls"] == 50
    assert events[0]["new"]["lang"] == "en"
    assert events[0]["new"]["enabled_agents"] == ["claude_code"]


def test_subsequent_loads_do_not_duplicate_bootstrap(isolated_paths):
    config.load_config()
    config.load_config()
    config.load_config()

    events = _read_history(isolated_paths["history"])
    assert len(events) == 1  # Only one bootstrap, ever
    assert events[0]["field"] == "_bootstrap"


def test_save_with_no_changes_writes_no_new_events(isolated_paths):
    """Saving the exact same goals back appends nothing beyond bootstrap."""
    g = config.load_config()
    config.save_config(g)

    events = _read_history(isolated_paths["history"])
    assert len(events) == 1  # Bootstrap only
    assert events[0]["field"] == "_bootstrap"


def test_save_with_one_field_change_writes_one_event(isolated_paths):
    g = config.load_config()
    new_g = Goals(
        tokens=2_000_000,  # changed
        focus_min=g.focus_min,
        tool_calls=g.tool_calls,
        lang=g.lang,
        enabled_agents=list(g.enabled_agents),
    )
    config.save_config(new_g)

    events = _read_history(isolated_paths["history"])
    assert len(events) == 2  # bootstrap + 1 change
    change = events[1]
    assert change["field"] == "tokens"
    assert change["old"] == 1_000_000
    assert change["new"] == 2_000_000
    assert "ts" in change


def test_save_with_multiple_field_changes_writes_one_event_per_field(isolated_paths):
    config.load_config()
    new_g = Goals(
        tokens=2_000_000,
        focus_min=180,
        tool_calls=50,
        lang="zh",
        enabled_agents=["claude_code", "codex"],
    )
    config.save_config(new_g)

    events = _read_history(isolated_paths["history"])
    # bootstrap + tokens + focus_min + lang + enabled_agents = 5
    assert len(events) == 5

    fields_changed = {e["field"] for e in events[1:]}
    assert fields_changed == {"tokens", "focus_min", "lang", "enabled_agents"}


def test_save_persists_to_config_json(isolated_paths):
    new_g = Goals(
        tokens=2_500_000,
        focus_min=200,
        tool_calls=75,
        lang="zh",
        enabled_agents=["claude_code", "codex"],
    )
    config.load_config()  # bootstrap
    config.save_config(new_g)

    saved = json.loads(isolated_paths["config"].read_text())
    assert saved["tokens"] == 2_500_000
    assert saved["focus_min"] == 200
    assert saved["lang"] == "zh"
    assert saved["enabled_agents"] == ["claude_code", "codex"]


def test_atomic_write_leaves_no_tmp_file_after_success(isolated_paths):
    config.load_config()
    config.save_config(Goals(tokens=999_999))

    config_dir = isolated_paths["config"].parent
    leftover_tmps = list(config_dir.glob("*.tmp"))
    assert leftover_tmps == [], f"unexpected .tmp files: {leftover_tmps}"


def test_save_round_trip_loads_back_correctly(isolated_paths):
    config.load_config()
    g1 = Goals(
        tokens=3_000_000, focus_min=150, tool_calls=80,
        lang="zh", enabled_agents=["claude_code", "gemini"],
    )
    config.save_config(g1)

    g2 = config.load_config()
    assert g2.tokens == 3_000_000
    assert g2.focus_min == 150
    assert g2.tool_calls == 80
    assert g2.lang == "zh"
    assert g2.enabled_agents == ["claude_code", "gemini"]


def test_corrupted_history_jsonl_does_not_break_load(isolated_paths):
    """A malformed trailing line in settings_history.jsonl must not crash load_config."""
    # Pre-populate bootstrap normally
    config.load_config()
    # Append a corrupted line (simulates power-loss mid-write)
    with open(isolated_paths["history"], "a", encoding="utf-8") as f:
        f.write("{this is not json\n")

    # load_config still works; it doesn't read history at all
    g = config.load_config()
    assert g.tokens == 1_000_000  # default

    # New saves still work and skip past the bad line
    new_g = Goals(tokens=999)
    config.save_config(new_g)
    # Append + flush wrote a line; we don't try to repair the bad one
    raw = isolated_paths["history"].read_text()
    assert "999" in raw  # new event written
    assert "{this is not json" in raw  # corrupt line preserved (writer is append-only)


def test_history_events_have_local_tz_offset(isolated_paths):
    config.load_config()
    config.save_config(Goals(tokens=999_999))

    events = _read_history(isolated_paths["history"])
    bootstrap_ts = events[0]["ts"]
    change_ts = events[1]["ts"]
    # ISO 8601 with offset: should have either +HH:MM, -HH:MM, or +00:00
    # We accept any non-Z offset (Z would be UTC, fine too) — just verify
    # there is timezone info, not a naive timestamp.
    for ts in (bootstrap_ts, change_ts):
        assert "+" in ts or "-" in ts[10:] or ts.endswith("Z"), \
            f"timestamp lacks tz info: {ts}"


def test_enabled_agents_list_change_detected(isolated_paths):
    """Order changes don't matter, but content changes do."""
    config.load_config()  # bootstrap with default ["claude_code"]
    # Same content, different list identity — should NOT log
    config.save_config(Goals(enabled_agents=["claude_code"]))
    events = _read_history(isolated_paths["history"])
    assert len(events) == 1  # only bootstrap

    # Real change
    config.save_config(Goals(enabled_agents=["claude_code", "codex"]))
    events = _read_history(isolated_paths["history"])
    assert len(events) == 2
    assert events[1]["field"] == "enabled_agents"
    assert events[1]["old"] == ["claude_code"]
    assert events[1]["new"] == ["claude_code", "codex"]
