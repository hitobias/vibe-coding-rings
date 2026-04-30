"""
Tests for effective_settings_at — the era-artifact correctness layer.

Codex CRITICAL finding (R3): if a capsule freezes settings at SNAPSHOT TIME
instead of PERIOD END time, it lies about the era. effective_settings_at
plays back settings_history.jsonl to the requested moment.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

import capsule
import config
from config import Goals


@pytest.fixture
def isolated_paths(tmp_path, monkeypatch):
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


def _local_iso(year, month, day, hour=12, minute=0):
    tz = datetime.now().astimezone().tzinfo
    return datetime(year, month, day, hour, minute, 0, tzinfo=tz).isoformat(timespec="seconds")


def _write_history(path, entries):
    path.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries))


def _at(year, month, day, hour=23, minute=59):
    tz = datetime.now().astimezone().tzinfo
    return datetime(year, month, day, hour, minute, 59, tzinfo=tz)


def test_effective_settings_with_no_history_falls_back_to_load_config(isolated_paths):
    """No history file → fall back to load_config (which is the default Goals)."""
    result = capsule.effective_settings_at(_at(2026, 4, 30))
    # load_config returns default Goals, which load_config also bootstraps
    assert result["tokens"] == 1_000_000
    assert result["lang"] == "en"


def test_effective_settings_with_only_bootstrap(isolated_paths):
    bootstrap = {
        "ts": _local_iso(2026, 4, 1, hour=10),
        "field": "_bootstrap",
        "new": {
            "tokens": 1_000_000, "focus_min": 120, "tool_calls": 50,
            "lang": "en", "enabled_agents": ["claude_code"],
        },
    }
    _write_history(isolated_paths["history"], [bootstrap])

    # Asking at end of April 2026
    r = capsule.effective_settings_at(_at(2026, 4, 30))
    assert r["tokens"] == 1_000_000
    assert r["enabled_agents"] == ["claude_code"]


def test_effective_settings_applies_changes_chronologically(isolated_paths):
    bootstrap = {
        "ts": _local_iso(2026, 4, 1, hour=10),
        "field": "_bootstrap",
        "new": {
            "tokens": 1_000_000, "focus_min": 120, "tool_calls": 50,
            "lang": "en", "enabled_agents": ["claude_code"],
        },
    }
    change1 = {
        "ts": _local_iso(2026, 4, 15, hour=12),
        "field": "tokens",
        "old": 1_000_000,
        "new": 2_000_000,
    }
    change2 = {
        "ts": _local_iso(2026, 4, 20, hour=8),
        "field": "lang",
        "old": "en",
        "new": "zh",
    }
    _write_history(isolated_paths["history"], [bootstrap, change1, change2])

    # End of April: both changes have happened
    r = capsule.effective_settings_at(_at(2026, 4, 30))
    assert r["tokens"] == 2_000_000
    assert r["lang"] == "zh"


def test_effective_settings_respects_cutoff(isolated_paths):
    """Asking for April-end should NOT see changes that happened in May."""
    bootstrap = {
        "ts": _local_iso(2026, 4, 1, hour=10),
        "field": "_bootstrap",
        "new": {
            "tokens": 1_000_000, "focus_min": 120, "tool_calls": 50,
            "lang": "en", "enabled_agents": ["claude_code"],
        },
    }
    may_change = {
        "ts": _local_iso(2026, 5, 5, hour=12),
        "field": "tokens",
        "old": 1_000_000,
        "new": 5_000_000,
    }
    _write_history(isolated_paths["history"], [bootstrap, may_change])

    # April end
    r_april = capsule.effective_settings_at(_at(2026, 4, 30))
    assert r_april["tokens"] == 1_000_000  # NOT 5M, because May change is after cutoff

    # May end (after the change)
    r_may = capsule.effective_settings_at(_at(2026, 5, 31))
    assert r_may["tokens"] == 5_000_000


def test_effective_settings_skips_corrupted_lines(isolated_paths):
    bootstrap = {
        "ts": _local_iso(2026, 4, 1, hour=10),
        "field": "_bootstrap",
        "new": {
            "tokens": 1_000_000, "focus_min": 120, "tool_calls": 50,
            "lang": "en", "enabled_agents": ["claude_code"],
        },
    }
    isolated_paths["history"].write_text(
        json.dumps(bootstrap) + "\n"
        + "{not json\n"
        + json.dumps({"ts": _local_iso(2026, 4, 15), "field": "tokens", "old": 1_000_000, "new": 3_000_000}) + "\n"
    )
    r = capsule.effective_settings_at(_at(2026, 4, 30))
    assert r["tokens"] == 3_000_000


def test_effective_settings_late_bootstrap_used_correctly(isolated_paths):
    """If bootstrap ts is later than cutoff, fall back to load_config."""
    late_bootstrap = {
        "ts": _local_iso(2027, 1, 1),
        "field": "_bootstrap",
        "new": {
            "tokens": 1_000_000, "focus_min": 120, "tool_calls": 50,
            "lang": "en", "enabled_agents": ["claude_code"],
        },
    }
    _write_history(isolated_paths["history"], [late_bootstrap])

    # Asking for a moment BEFORE bootstrap → fall back
    r = capsule.effective_settings_at(_at(2026, 4, 30))
    # Falls back to load_config (default Goals)
    assert r["tokens"] == 1_000_000


def test_era_artifact_promise_kept(isolated_paths):
    """
    The headline test: snapshot run in May 2026 for April 2026 must freeze
    APRIL settings, not MAY settings. This is the Codex CRITICAL fix.
    """
    bootstrap = {
        "ts": _local_iso(2026, 4, 1, hour=10),
        "field": "_bootstrap",
        "new": {
            "tokens": 1_000_000, "focus_min": 120, "tool_calls": 50,
            "lang": "en", "enabled_agents": ["claude_code", "codex"],
        },
    }
    # User changed lang to zh on April 22, before period_end
    apr_change = {
        "ts": _local_iso(2026, 4, 22, hour=14),
        "field": "lang",
        "old": "en",
        "new": "zh",
    }
    # User disabled codex on May 5 — happens AFTER April ended, but
    # snapshot might fire later in May
    may_change = {
        "ts": _local_iso(2026, 5, 5, hour=10),
        "field": "enabled_agents",
        "old": ["claude_code", "codex"],
        "new": ["claude_code"],
    }
    _write_history(isolated_paths["history"], [bootstrap, apr_change, may_change])

    # Snapshot fires May 15. effective_settings_at should be called with
    # April 30 23:59:59 — so it sees lang=zh (April change applied) but
    # enabled_agents=[claude_code, codex] (May change NOT yet applied).
    r_april_end = capsule.effective_settings_at(_at(2026, 4, 30))
    assert r_april_end["lang"] == "zh"
    assert r_april_end["enabled_agents"] == ["claude_code", "codex"]
