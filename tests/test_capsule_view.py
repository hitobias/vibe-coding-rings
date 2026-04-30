"""
Tests for build_current_view + write_snapshot view shape.
"""
from __future__ import annotations

import json
from datetime import date, datetime
from unittest.mock import patch

import pytest

import capsule
import config
import data_collector
from agent_providers import AgentProvider
from config import Goals


class FakeProvider(AgentProvider):
    def __init__(self, data=None, available=True):
        self.data = data or {}
        self.available = available

    def is_available(self):
        return self.available

    def collect_tokens_and_tools(self, target):
        d = self.data.get(target.isoformat(), {})
        return d.get("tokens", 0), d.get("tool_calls", 0)

    def collect_focus_minutes(self, target):
        return self.data.get(target.isoformat(), {}).get("focus_min", 0.0)

    def collect_hourly(self, target):
        return {"tokens": [0]*24, "tools": [0]*24, "focus": [0.0]*24}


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


@pytest.fixture(autouse=True)
def clear_caches():
    data_collector._cache.clear()
    data_collector._immutable_cache.clear()
    data_collector._immutable_agent_cache.clear()
    yield
    data_collector._cache.clear()
    data_collector._immutable_cache.clear()
    data_collector._immutable_agent_cache.clear()


@pytest.fixture
def patched_providers():
    fakes = {
        "claude_code": FakeProvider(),
        "codex": FakeProvider(),
        "gemini": FakeProvider(),
        "opencode": FakeProvider(),
    }
    with patch.object(data_collector, "_PROVIDERS", fakes):
        yield fakes


def _local_now(year, month, day):
    tz = datetime.now().astimezone().tzinfo
    return datetime(year, month, day, 12, 0, 0, tzinfo=tz)


def _local_iso(year, month, day, hour=12):
    tz = datetime.now().astimezone().tzinfo
    return datetime(year, month, day, hour, 0, 0, tzinfo=tz).isoformat(timespec="seconds")


def _bootstrap_history(history_path, goals_dict, ts_iso):
    history_path.write_text(json.dumps({
        "ts": ts_iso,
        "field": "_bootstrap",
        "new": goals_dict,
    }) + "\n")


def test_build_current_view_basic_shape(isolated_paths, patched_providers):
    now = _local_now(2026, 4, 18)
    goals = Goals(
        tokens=1_000_000, focus_min=120, tool_calls=50,
        lang="en", enabled_agents=["claude_code"],
    )
    patched_providers["claude_code"].data = {
        f"2026-04-{d:02d}": {"tokens": 100_000, "tool_calls": 5, "focus_min": 30.0}
        for d in range(1, 19)
    }

    view = capsule.build_current_view(now=now, goals=goals)

    p = view["period"]
    assert p["id"] == "2026-04"
    assert p["start"] == "2026-04-01"
    assert p["end"] == "2026-04-30"
    assert p["is_locked"] is False
    assert p["label"] == "April 2026"
    assert p["enabled_agents"] == ["claude_code"]
    assert p["lang_at_lock"] == "en"

    # totals span 1..18 inclusive = 18 days × 100k each
    assert view["totals"]["tokens"] == 1_800_000
    # daily series has 18 entries (Apr 1 through 18)
    assert len(view["daily"]) == 18

    # by_agent reflects only enabled
    assert len(view["by_agent"]) == 1
    assert view["by_agent"][0]["id"] == "claude_code"

    # personal_records present
    assert "personal_records" in view


def test_build_current_view_lang_zh_uses_chinese_label(isolated_paths, patched_providers):
    now = _local_now(2026, 4, 18)
    goals = Goals(lang="zh")
    view = capsule.build_current_view(now=now, goals=goals)
    assert view["period"]["label"] == "四月 2026"


def test_write_snapshot_creates_locked_file(isolated_paths, patched_providers):
    """write_snapshot in May 2026 for April should freeze April settings."""
    # Set up: history shows April had en + claude_code, May changed to zh + codex added
    _bootstrap_history(
        isolated_paths["history"],
        {"tokens": 1_000_000, "focus_min": 120, "tool_calls": 50,
         "lang": "en", "enabled_agents": ["claude_code"]},
        _local_iso(2026, 4, 1, hour=10),
    )
    # Append a May change AFTER period_end
    with open(isolated_paths["history"], "a") as f:
        f.write(json.dumps({
            "ts": _local_iso(2026, 5, 5, hour=10),
            "field": "lang", "old": "en", "new": "zh",
        }) + "\n")

    patched_providers["claude_code"].data = {
        f"2026-04-{d:02d}": {"tokens": 1000, "tool_calls": 5, "focus_min": 30.0}
        for d in range(1, 31)
    }

    now = _local_now(2026, 5, 15)  # snapshot runs in mid-May
    payload = capsule.write_snapshot("2026-04", now=now)

    # File exists on disk
    assert (isolated_paths["capsule"] / "2026-04.json").exists()

    # Locked
    assert payload["period"]["is_locked"] is True

    # Era-artifact: settings frozen at April-end (en, claude_code only),
    # NOT May (zh)
    assert payload["period"]["lang_at_lock"] == "en"
    assert payload["period"]["enabled_agents"] == ["claude_code"]
    # April label, in April lang
    assert payload["period"]["label"] == "April 2026"

    # Totals span full April: 30 days × 1000 = 30000
    assert payload["totals"]["tokens"] == 30_000
    assert len(payload["daily"]) == 30


def test_write_snapshot_preserves_user_note_on_regenerate(isolated_paths, patched_providers):
    """Re-locking April after editing the note: the note must survive."""
    _bootstrap_history(
        isolated_paths["history"],
        {"tokens": 1_000_000, "focus_min": 120, "tool_calls": 50,
         "lang": "en", "enabled_agents": ["claude_code"]},
        _local_iso(2026, 4, 1, hour=10),
    )

    now_may = _local_now(2026, 5, 1)
    capsule.write_snapshot("2026-04", now=now_may)
    capsule.update_snapshot_note("2026-04", "this was the month I shipped Living Wrapped")

    # Regenerate (e.g., user fixed a corrupted snapshot or changed something)
    capsule.write_snapshot("2026-04", now=now_may)
    snap = capsule.read_snapshot("2026-04")
    assert snap is not None
    assert snap["user_note"]["text"] == "this was the month I shipped Living Wrapped"


def test_current_view_delta_uses_same_day_of_month_basis(isolated_paths, patched_providers):
    """Apr 18 live view: April 1-18 vs March 1-18, not vs all of March."""
    now = _local_now(2026, 4, 18)
    goals = Goals(tokens=1_000_000, focus_min=120, tool_calls=50,
                  enabled_agents=["claude_code"])

    # April 1-18: 100 tokens/day = 1800 total
    # March 1-31: 50 tokens/day, but only March 1-18 should count for live delta
    patched_providers["claude_code"].data = {}
    for d in range(1, 19):
        patched_providers["claude_code"].data[f"2026-04-{d:02d}"] = {
            "tokens": 100, "tool_calls": 1, "focus_min": 5.0
        }
    for d in range(1, 32):
        patched_providers["claude_code"].data[f"2026-03-{d:02d}"] = {
            "tokens": 50, "tool_calls": 1, "focus_min": 5.0
        }

    view = capsule.build_current_view(now=now, goals=goals)

    # April so-far tokens: 18 × 100 = 1800
    assert view["totals"]["tokens"] == 1800
    # March 1-18 tokens: 18 × 50 = 900
    # delta tokens = (1800 - 900) / 900 = 1.0 (= +100%)
    assert view["delta_prev"]["tokens"] == 1.0


def test_locked_snapshot_delta_uses_full_period_basis(isolated_paths, patched_providers):
    """A locked April snapshot compares all of April to all of March."""
    _bootstrap_history(
        isolated_paths["history"],
        {"tokens": 1_000_000, "focus_min": 120, "tool_calls": 50,
         "lang": "en", "enabled_agents": ["claude_code"]},
        _local_iso(2026, 4, 1, hour=10),
    )

    # April: 30 days × 100 = 3000
    # March: 31 days × 50 = 1550
    patched_providers["claude_code"].data = {}
    for d in range(1, 31):
        patched_providers["claude_code"].data[f"2026-04-{d:02d}"] = {
            "tokens": 100, "tool_calls": 1, "focus_min": 5.0
        }
    for d in range(1, 32):
        patched_providers["claude_code"].data[f"2026-03-{d:02d}"] = {
            "tokens": 50, "tool_calls": 1, "focus_min": 5.0
        }

    now = _local_now(2026, 5, 1)
    payload = capsule.write_snapshot("2026-04", now=now)

    assert payload["totals"]["tokens"] == 3000
    # delta = (3000 - 1550) / 1550 ≈ 0.935...
    assert payload["delta_prev"]["tokens"] == pytest.approx((3000 - 1550) / 1550)
