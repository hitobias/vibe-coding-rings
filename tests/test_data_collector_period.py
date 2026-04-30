"""
Tests for the v1.3.0 collect_period_* functions.

Specifies:
- empty range (end < start) yields zero/empty results
- single-day range works
- multi-day range aggregates correctly
- mixed past + today (today computed via injected `now`) works
- future period yields zeros (via FakeProvider defaults)
- collect_period_comparison handles zero-division per the documented policy
"""
from __future__ import annotations

from datetime import date, datetime
from dataclasses import replace

import data_collector
from config import Goals


def _utc_now(year: int, month: int, day: int) -> datetime:
    tz = datetime.now().astimezone().tzinfo
    return datetime(year, month, day, 12, 0, 0, tzinfo=tz)


# ── collect_period_metrics ───────────────────────────────────────────────────


def test_empty_range_returns_zeros(patched_providers, default_goals):
    # end < start → no days iterated
    start = date(2026, 4, 10)
    end = date(2026, 4, 5)
    now = _utc_now(2026, 4, 30)

    r = data_collector.collect_period_metrics(start, end, default_goals, now=now)
    assert r.tokens == 0
    assert r.tool_calls == 0
    assert r.focus_min == 0.0


def test_single_day_range(patched_providers, default_goals):
    target = date(2026, 4, 15)
    now = _utc_now(2026, 4, 30)
    patched_providers["claude_code"].data = {
        target.isoformat(): {"tokens": 1000, "tool_calls": 5, "focus_min": 30.0}
    }

    r = data_collector.collect_period_metrics(target, target, default_goals, now=now)
    assert r.tokens == 1000
    assert r.tool_calls == 5
    assert r.focus_min == 30.0


def test_multi_day_aggregation(patched_providers, default_goals):
    start = date(2026, 4, 1)
    end = date(2026, 4, 3)
    now = _utc_now(2026, 4, 30)
    # 3 days, each with claude_code contributing 1000 tokens
    patched_providers["claude_code"].data = {
        date(2026, 4, d).isoformat(): {"tokens": 1000, "tool_calls": 2, "focus_min": 10.0}
        for d in (1, 2, 3)
    }

    r = data_collector.collect_period_metrics(start, end, default_goals, now=now)
    assert r.tokens == 3000
    assert r.tool_calls == 6
    assert r.focus_min == 30.0


def test_period_with_no_data_returns_zeros(patched_providers, default_goals):
    """A real April with no agent activity returns zero across the board."""
    start = date(2026, 4, 1)
    end = date(2026, 4, 30)
    now = _utc_now(2026, 5, 1)  # April fully in the past

    r = data_collector.collect_period_metrics(start, end, default_goals, now=now)
    assert r.tokens == 0
    assert r.tool_calls == 0
    assert r.focus_min == 0.0


def test_future_period_does_not_crash(patched_providers, default_goals):
    """A period in the future should not crash; FakeProvider returns zeros."""
    start = date(2027, 1, 1)
    end = date(2027, 1, 5)
    now = _utc_now(2026, 4, 30)

    r = data_collector.collect_period_metrics(start, end, default_goals, now=now)
    assert r.tokens == 0
    assert r.tool_calls == 0
    assert r.focus_min == 0.0


# ── collect_period_daily_series ──────────────────────────────────────────────


def test_daily_series_yields_one_per_day(patched_providers, default_goals):
    start = date(2026, 4, 1)
    end = date(2026, 4, 5)
    now = _utc_now(2026, 4, 30)

    series = data_collector.collect_period_daily_series(start, end, default_goals, now=now)

    assert len(series) == 5
    assert series[0].date == "2026-04-01"
    assert series[-1].date == "2026-04-05"


def test_daily_series_partial_data(patched_providers, default_goals):
    """Days with no data return DayMetrics with zeros."""
    start = date(2026, 4, 1)
    end = date(2026, 4, 5)
    now = _utc_now(2026, 4, 30)

    patched_providers["claude_code"].data = {
        "2026-04-02": {"tokens": 1000, "tool_calls": 5, "focus_min": 30.0},
        "2026-04-04": {"tokens": 500, "tool_calls": 2, "focus_min": 15.0},
    }

    series = data_collector.collect_period_daily_series(start, end, default_goals, now=now)
    assert series[0].tokens == 0  # Apr 1
    assert series[1].tokens == 1000  # Apr 2
    assert series[2].tokens == 0  # Apr 3
    assert series[3].tokens == 500  # Apr 4
    assert series[4].tokens == 0  # Apr 5


# ── collect_period_by_agent ──────────────────────────────────────────────────


def test_by_agent_breakdown(patched_providers, default_goals):
    start = date(2026, 4, 1)
    end = date(2026, 4, 3)
    now = _utc_now(2026, 4, 30)

    patched_providers["claude_code"].data = {
        date(2026, 4, d).isoformat(): {"tokens": 100, "tool_calls": 1, "focus_min": 5.0}
        for d in (1, 2, 3)
    }
    patched_providers["codex"].data = {
        date(2026, 4, d).isoformat(): {"tokens": 50, "tool_calls": 2, "focus_min": 3.0}
        for d in (1, 2, 3)
    }

    rows = data_collector.collect_period_by_agent(start, end, default_goals, now=now)
    rows_by_id = {r.agent_id: r for r in rows}

    assert "claude_code" in rows_by_id
    assert "codex" in rows_by_id
    assert rows_by_id["claude_code"].tokens == 300
    assert rows_by_id["codex"].tokens == 150
    assert rows_by_id["claude_code"].tool_calls == 3
    assert rows_by_id["codex"].tool_calls == 6


def test_by_agent_excludes_disabled(patched_providers, default_goals):
    start = date(2026, 4, 1)
    end = date(2026, 4, 1)
    now = _utc_now(2026, 4, 30)

    patched_providers["gemini"].data = {
        "2026-04-01": {"tokens": 999, "tool_calls": 99, "focus_min": 99.0}
    }
    # gemini NOT in default_goals.enabled_agents

    rows = data_collector.collect_period_by_agent(start, end, default_goals, now=now)
    agent_ids = {r.agent_id for r in rows}
    assert "gemini" not in agent_ids


def test_by_agent_excludes_unavailable(patched_providers, default_goals):
    start = date(2026, 4, 1)
    end = date(2026, 4, 1)
    now = _utc_now(2026, 4, 30)

    patched_providers["codex"].available = False
    patched_providers["codex"].data = {
        "2026-04-01": {"tokens": 999, "tool_calls": 99, "focus_min": 99.0}
    }

    rows = data_collector.collect_period_by_agent(start, end, default_goals, now=now)
    agent_ids = {r.agent_id for r in rows}
    assert "codex" not in agent_ids
    assert "claude_code" in agent_ids


# ── collect_period_comparison ────────────────────────────────────────────────


def test_comparison_normal_positive_delta(patched_providers, default_goals):
    now = _utc_now(2026, 5, 1)
    # Current = April: 1000 tokens
    patched_providers["claude_code"].data = {
        "2026-04-15": {"tokens": 1000, "tool_calls": 10, "focus_min": 60.0},
        "2026-03-15": {"tokens": 500, "tool_calls": 5, "focus_min": 30.0},
    }

    delta = data_collector.collect_period_comparison(
        date(2026, 4, 15), date(2026, 4, 15),
        date(2026, 3, 15), date(2026, 3, 15),
        default_goals, now=now,
    )

    # (1000 - 500) / 500 = 1.0  (= +100%)
    assert delta["tokens"] == 1.0
    assert delta["tool_calls"] == 1.0
    assert delta["focus_min"] == 1.0
    # Self-documenting fields present
    assert "_basis" in delta
    assert "_semantics" in delta
    assert "_zero_division_policy" in delta


def test_comparison_negative_delta(patched_providers, default_goals):
    now = _utc_now(2026, 5, 1)
    patched_providers["claude_code"].data = {
        "2026-04-15": {"tokens": 250, "tool_calls": 0, "focus_min": 0.0},
        "2026-03-15": {"tokens": 500, "tool_calls": 0, "focus_min": 0.0},
    }
    delta = data_collector.collect_period_comparison(
        date(2026, 4, 15), date(2026, 4, 15),
        date(2026, 3, 15), date(2026, 3, 15),
        default_goals, now=now,
    )
    # (250 - 500) / 500 = -0.5  (= -50%)
    assert delta["tokens"] == -0.5


def test_comparison_zero_prev_zero_curr_returns_zero(patched_providers, default_goals):
    now = _utc_now(2026, 5, 1)
    # No data set; both periods are empty
    delta = data_collector.collect_period_comparison(
        date(2026, 4, 15), date(2026, 4, 15),
        date(2026, 3, 15), date(2026, 3, 15),
        default_goals, now=now,
    )
    assert delta["tokens"] == 0.0


def test_comparison_zero_prev_positive_curr_returns_none(patched_providers, default_goals):
    """Per documented zero-division policy: prev==0 and curr>0 → None."""
    now = _utc_now(2026, 5, 1)
    patched_providers["claude_code"].data = {
        "2026-04-15": {"tokens": 1000, "tool_calls": 10, "focus_min": 30.0},
        # Mar 15 has nothing
    }
    delta = data_collector.collect_period_comparison(
        date(2026, 4, 15), date(2026, 4, 15),
        date(2026, 3, 15), date(2026, 3, 15),
        default_goals, now=now,
    )
    assert delta["tokens"] is None
    assert delta["tool_calls"] is None
    assert delta["focus_min"] is None
