"""
Tests for anniversary_matches — CEO #2 cherry-pick.
"""
from __future__ import annotations

import json
from datetime import datetime

import pytest

import capsule
import config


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


def _local_now(year, month, day):
    tz = datetime.now().astimezone().tzinfo
    return datetime(year, month, day, 12, 0, 0, tzinfo=tz)


def _write_snapshot(capsule_dir, period_id, label="lbl"):
    y, m = period_id.split("-")
    snap = {
        "period": {
            "id": period_id, "kind": "month",
            "start": f"{y}-{m}-01",
            "end": f"{y}-{m}-28",
            "label": label,
            "is_locked": True,
        },
    }
    (capsule_dir / f"{period_id}.json").write_text(json.dumps(snap))


def test_no_snapshots_no_matches(isolated_paths):
    now = _local_now(2026, 4, 15)
    assert capsule.anniversary_matches(now=now) == []


def test_one_month_ago_match(isolated_paths):
    """Today is April 15; March 1's snapshot triggers 'a month ago'."""
    _write_snapshot(isolated_paths["capsule"], "2026-03")
    now = _local_now(2026, 4, 15)
    matches = capsule.anniversary_matches(now=now)
    assert len(matches) == 1
    assert matches[0]["period_id"] == "2026-03"
    assert matches[0]["months_ago"] == 1
    assert matches[0]["anniversary_label"] == "a month ago"


def test_one_year_ago_match(isolated_paths):
    """April 2025 → April 2026 = 12 months ago."""
    _write_snapshot(isolated_paths["capsule"], "2025-04")
    now = _local_now(2026, 4, 15)
    matches = capsule.anniversary_matches(now=now)
    assert len(matches) == 1
    assert matches[0]["anniversary_label"] == "a year ago"


def test_two_years_ago_match(isolated_paths):
    _write_snapshot(isolated_paths["capsule"], "2024-04")
    now = _local_now(2026, 4, 15)
    matches = capsule.anniversary_matches(now=now)
    assert len(matches) == 1
    assert matches[0]["anniversary_label"] == "2 years ago"


def test_non_anniversary_period_excluded(isolated_paths):
    """A capsule from 2 months ago is NOT an anniversary."""
    _write_snapshot(isolated_paths["capsule"], "2026-02")
    now = _local_now(2026, 4, 15)
    assert capsule.anniversary_matches(now=now) == []


def test_multiple_anniversaries_returned_together(isolated_paths):
    _write_snapshot(isolated_paths["capsule"], "2026-03")  # 1 month ago
    _write_snapshot(isolated_paths["capsule"], "2026-01")  # 3 months ago
    _write_snapshot(isolated_paths["capsule"], "2025-04")  # 1 year ago
    _write_snapshot(isolated_paths["capsule"], "2026-02")  # 2 months ago — NOT an anniv

    now = _local_now(2026, 4, 15)
    matches = capsule.anniversary_matches(now=now)
    pids = {m["period_id"] for m in matches}
    assert pids == {"2026-03", "2026-01", "2025-04"}


def test_anniversary_skips_corrupted_snapshots(isolated_paths):
    _write_snapshot(isolated_paths["capsule"], "2026-03")
    (isolated_paths["capsule"] / "2025-04.json").write_text("{not json")

    now = _local_now(2026, 4, 15)
    matches = capsule.anniversary_matches(now=now)
    pids = {m["period_id"] for m in matches}
    assert pids == {"2026-03"}
