"""
Tests for compute_personal_records — CEO #1 cherry-pick.

Spec:
- Lifetime totals across all locked snapshots + current period
- best_token_day_ever / best_focus_day_ever / best_tool_calls_day_ever
- longest_streak_ever uses each day's era-correct goals_at_lock
"""
from __future__ import annotations

import json
from datetime import datetime
from unittest.mock import patch

import pytest

import capsule
import config
import data_collector
from agent_providers import AgentProvider
from config import Goals


class FakeProvider(AgentProvider):
    def __init__(self):
        self.data = {}
        self.available = True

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
    yield {"capsule": capsule_dir}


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
    fake = FakeProvider()
    fakes = {"claude_code": fake, "codex": FakeProvider(),
             "gemini": FakeProvider(), "opencode": FakeProvider()}
    with patch.object(data_collector, "_PROVIDERS", fakes):
        yield fakes


def _local_now(year, month, day):
    tz = datetime.now().astimezone().tzinfo
    return datetime(year, month, day, 12, 0, 0, tzinfo=tz)


def _write_snapshot_directly(capsule_dir, period_id, daily, goals_at_lock):
    """Create a fake locked snapshot file with given daily entries."""
    snap = {
        "period": {
            "id": period_id,
            "kind": "month",
            "start": daily[0]["date"],
            "end": daily[-1]["date"],
            "label": period_id,
            "is_locked": True,
            "goals_at_lock": goals_at_lock,
            "enabled_agents": ["claude_code"],
            "lang_at_lock": "en",
            "coverage": "full",
        },
        "totals": {
            "tokens": sum(d["tokens"] for d in daily),
            "tool_calls": sum(d["tool_calls"] for d in daily),
            "focus_min": sum(d["focus_min"] for d in daily),
        },
        "delta_prev": {"tokens": None, "focus_min": None, "tool_calls": None},
        "highlights": {},
        "by_agent": [],
        "daily": daily,
        "user_note": {"text": "", "edited_at": None},
    }
    (capsule_dir / f"{period_id}.json").write_text(json.dumps(snap))


def test_records_no_snapshots_no_data(isolated_paths, patched_providers):
    now = _local_now(2026, 4, 18)
    r = capsule.compute_personal_records(now=now, goals=Goals())
    assert r["lifetime_tokens"] == 0
    assert r["best_token_day_ever"] is None
    assert r["longest_streak_ever"]["value"] == 0


def test_records_aggregate_across_snapshots(isolated_paths, patched_providers):
    # March: 31 days × 100 tokens = 3100
    march_daily = [
        {"date": f"2026-03-{d:02d}", "tokens": 100, "tool_calls": 1, "focus_min": 5.0}
        for d in range(1, 32)
    ]
    # February: 28 days × 50 = 1400
    feb_daily = [
        {"date": f"2026-02-{d:02d}", "tokens": 50, "tool_calls": 1, "focus_min": 5.0}
        for d in range(1, 29)
    ]
    goals_dict = {"tokens": 1_000_000, "focus_min": 120, "tool_calls": 50}
    _write_snapshot_directly(isolated_paths["capsule"], "2026-03", march_daily, goals_dict)
    _write_snapshot_directly(isolated_paths["capsule"], "2026-02", feb_daily, goals_dict)

    # Current April with claude_code contributing 200 tokens on Apr 18
    patched_providers["claude_code"].data = {
        "2026-04-18": {"tokens": 200, "tool_calls": 1, "focus_min": 5.0}
    }
    now = _local_now(2026, 4, 18)
    r = capsule.compute_personal_records(now=now, goals=Goals(enabled_agents=["claude_code"]))

    assert r["lifetime_tokens"] == 3100 + 1400 + 200


def test_records_best_day_ever(isolated_paths, patched_providers):
    march_daily = [
        {"date": "2026-03-15", "tokens": 5_000_000, "tool_calls": 1, "focus_min": 5.0},
        {"date": "2026-03-16", "tokens": 100, "tool_calls": 1, "focus_min": 5.0},
    ]
    _write_snapshot_directly(
        isolated_paths["capsule"], "2026-03",
        march_daily, {"tokens": 1_000_000, "focus_min": 120, "tool_calls": 50},
    )

    now = _local_now(2026, 4, 18)
    r = capsule.compute_personal_records(now=now, goals=Goals())

    assert r["best_token_day_ever"]["date"] == "2026-03-15"
    assert r["best_token_day_ever"]["value"] == 5_000_000


def test_records_streak_uses_era_correct_goals(isolated_paths, patched_providers):
    """
    March had goals=tokens:100 → 100/100 = 1.0 perfect.
    April raised goals to tokens:200 → 100/200 = 0.5 not perfect.
    A day with 100 tokens is "perfect" in March but not April.
    """
    march_daily = [
        {"date": f"2026-03-{d:02d}",
         "tokens": 100, "tool_calls": 50, "focus_min": 120.0}
        for d in (28, 29, 30, 31)
    ]
    # Era-correct goals: low tokens goal, easy to hit
    march_goals = {"tokens": 100, "focus_min": 120, "tool_calls": 50}
    _write_snapshot_directly(
        isolated_paths["capsule"], "2026-03", march_daily, march_goals,
    )

    # April current period with same daily values but higher tokens goal
    patched_providers["claude_code"].data = {
        f"2026-04-{d:02d}": {"tokens": 100, "tool_calls": 50, "focus_min": 120.0}
        for d in (1, 2, 3)
    }
    # Current goals: 200 tokens — not perfect at 100 actual
    current_goals = Goals(
        tokens=200, focus_min=120, tool_calls=50,
        enabled_agents=["claude_code"],
    )

    now = _local_now(2026, 4, 4)  # Apr 4: yesterday is Apr 3
    r = capsule.compute_personal_records(now=now, goals=current_goals)

    # March had 4 perfect days (Mar 28-31). April 1-3 are NOT perfect under
    # current goals (100 < 200). So longest_streak_ever should be 4
    # (March 28-31), not 7 (would-be cross-boundary).
    assert r["longest_streak_ever"]["value"] == 4
    assert r["longest_streak_ever"]["ended_on"] == "2026-03-31"


def test_records_streak_crosses_capsule_boundary_when_both_eras_perfect(
    isolated_paths, patched_providers
):
    """If March end + April start are both perfect under their own goals, streak crosses."""
    march_daily = [
        {"date": "2026-03-30", "tokens": 100, "tool_calls": 50, "focus_min": 120.0},
        {"date": "2026-03-31", "tokens": 100, "tool_calls": 50, "focus_min": 120.0},
    ]
    march_goals = {"tokens": 100, "focus_min": 120, "tool_calls": 50}
    _write_snapshot_directly(
        isolated_paths["capsule"], "2026-03", march_daily, march_goals,
    )

    # April current with goals matching the data exactly
    patched_providers["claude_code"].data = {
        "2026-04-01": {"tokens": 100, "tool_calls": 50, "focus_min": 120.0},
        "2026-04-02": {"tokens": 100, "tool_calls": 50, "focus_min": 120.0},
    }
    current_goals = Goals(
        tokens=100, focus_min=120, tool_calls=50,
        enabled_agents=["claude_code"],
    )
    now = _local_now(2026, 4, 3)
    r = capsule.compute_personal_records(now=now, goals=current_goals)

    # Streak: 4 days (Mar 30-31 + Apr 1-2) all perfect
    assert r["longest_streak_ever"]["value"] == 4
    assert r["longest_streak_ever"]["ended_on"] == "2026-04-02"
