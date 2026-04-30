"""
Tests for the v1.3.0 layered cache.

Specifies:
- Past days are cached forever (within process lifetime).
- Goal threshold changes do NOT invalidate past-day cache.
- Agent toggle changes DO invalidate the past-day aggregate cache
  (because the cache key includes agents_signature).
- Per-agent cache (collect_period_by_agent) is keyed on (date, agent_id)
  and survives goal changes and other-agent toggles.
- Current day uses the per-minute cache, not the immutable cache.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime
from zoneinfo import ZoneInfo

import data_collector
from config import Goals


def _utc_now(year: int, month: int, day: int) -> datetime:
    """A datetime that astimezone(_local_tz()) resolves to the named local date."""
    # Use the host's local tz so _today_local() lands on the requested date.
    tz = datetime.now().astimezone().tzinfo
    return datetime(year, month, day, 12, 0, 0, tzinfo=tz)


# ── Past-day immutable cache ─────────────────────────────────────────────────


def test_past_day_is_cached_after_first_scan(patched_providers, default_goals):
    target = date(2026, 4, 15)
    now = _utc_now(2026, 4, 30)  # April 15 is in the past

    # Track calls to the FakeProvider so we can assert it was called once
    call_log: list[date] = []
    original_collect = patched_providers["claude_code"].collect_tokens_and_tools

    def tracking(target):
        call_log.append(target)
        return original_collect(target)

    patched_providers["claude_code"].collect_tokens_and_tools = tracking
    patched_providers["claude_code"].data = {
        target.isoformat(): {"tokens": 100, "tool_calls": 1, "focus_min": 5.0}
    }

    # First call: cache miss → provider scanned
    data_collector.collect_day_metrics(target, default_goals, now=now)
    # Second call: cache hit → provider NOT scanned again
    data_collector.collect_day_metrics(target, default_goals, now=now)
    # Third call: still hit
    data_collector.collect_day_metrics(target, default_goals, now=now)

    assert len(call_log) == 1, f"expected 1 scan, got {len(call_log)}"


def test_goal_change_does_not_invalidate_past_day_cache(patched_providers, default_goals):
    target = date(2026, 4, 15)
    now = _utc_now(2026, 4, 30)

    call_log: list[date] = []
    orig = patched_providers["claude_code"].collect_tokens_and_tools

    def tracking(target):
        call_log.append(target)
        return orig(target)

    patched_providers["claude_code"].collect_tokens_and_tools = tracking
    patched_providers["claude_code"].data = {
        target.isoformat(): {"tokens": 500_000, "tool_calls": 25, "focus_min": 60.0}
    }

    m1 = data_collector.collect_day_metrics(target, default_goals, now=now)

    # Change goal thresholds (raise tokens goal from 1M to 2M)
    new_goals = Goals(
        tokens=2_000_000,
        focus_min=default_goals.focus_min,
        tool_calls=default_goals.tool_calls,
        lang=default_goals.lang,
        enabled_agents=list(default_goals.enabled_agents),
    )
    m2 = data_collector.collect_day_metrics(target, new_goals, now=now)

    # No re-scan: cache only stores raw values, which don't depend on goals
    assert len(call_log) == 1

    # Raw values identical
    assert m1.tokens == m2.tokens == 500_000
    assert m1.tool_calls == m2.tool_calls == 25
    assert m1.focus_min == m2.focus_min == 60.0

    # But pct DOES change (recomputed on read)
    assert m1.token_pct == 0.5  # 500k / 1M
    assert m2.token_pct == 0.25  # 500k / 2M


def test_agent_toggle_invalidates_past_day_aggregate_cache(patched_providers, default_goals):
    target = date(2026, 4, 15)
    now = _utc_now(2026, 4, 30)

    call_log: list[str] = []

    def make_tracker(name, orig):
        def tracking(target):
            call_log.append(name)
            return orig(target)
        return tracking

    for name in ("claude_code", "codex", "gemini"):
        orig = patched_providers[name].collect_tokens_and_tools
        patched_providers[name].collect_tokens_and_tools = make_tracker(name, orig)

    patched_providers["claude_code"].data = {
        target.isoformat(): {"tokens": 100, "tool_calls": 1, "focus_min": 5.0}
    }
    patched_providers["codex"].data = {
        target.isoformat(): {"tokens": 200, "tool_calls": 2, "focus_min": 10.0}
    }
    patched_providers["gemini"].data = {
        target.isoformat(): {"tokens": 300, "tool_calls": 3, "focus_min": 15.0}
    }

    # First call with [claude_code, codex] enabled
    m1 = data_collector.collect_day_metrics(target, default_goals, now=now)
    assert m1.tokens == 300  # 100 + 200

    # Toggle: enable gemini too
    new_goals = Goals(
        tokens=default_goals.tokens,
        focus_min=default_goals.focus_min,
        tool_calls=default_goals.tool_calls,
        lang=default_goals.lang,
        enabled_agents=["claude_code", "codex", "gemini"],
    )

    # Second call: agent_signature changed, so aggregate cache misses
    m2 = data_collector.collect_day_metrics(target, new_goals, now=now)
    assert m2.tokens == 600  # 100 + 200 + 300

    # All three providers were scanned at least once
    assert "claude_code" in call_log
    assert "codex" in call_log
    assert "gemini" in call_log


def test_current_day_uses_per_minute_cache_not_immutable(patched_providers, default_goals):
    """Today's data is mutating; the immutable cache must NOT hold today."""
    today = date(2026, 4, 30)
    now = _utc_now(2026, 4, 30)  # target == today

    patched_providers["claude_code"].data = {
        today.isoformat(): {"tokens": 100, "tool_calls": 1, "focus_min": 5.0}
    }

    data_collector.collect_day_metrics(today, default_goals, now=now)

    # Immutable cache should be empty (today not stored there)
    assert len(data_collector._immutable_cache) == 0

    # Per-minute cache has at least one entry
    assert len(data_collector._cache) >= 1


# ── Per-agent immutable cache ────────────────────────────────────────────────


def test_per_agent_cache_hit_on_second_period_call(patched_providers, default_goals):
    """collect_period_by_agent should warm the per-agent cache on first call."""
    start = date(2026, 4, 1)
    end = date(2026, 4, 5)
    now = _utc_now(2026, 4, 30)  # whole range is in the past

    call_log: list[tuple[str, str]] = []

    def make_tracker(name, orig):
        def tracking(target):
            call_log.append((name, target.isoformat()))
            return orig(target)
        return tracking

    for name in ("claude_code", "codex"):
        orig = patched_providers[name].collect_tokens_and_tools
        patched_providers[name].collect_tokens_and_tools = make_tracker(name, orig)

    patched_providers["claude_code"].data = {
        date(2026, 4, d).isoformat(): {"tokens": 100, "tool_calls": 1, "focus_min": 5.0}
        for d in range(1, 6)
    }
    patched_providers["codex"].data = {
        date(2026, 4, d).isoformat(): {"tokens": 50, "tool_calls": 1, "focus_min": 3.0}
        for d in range(1, 6)
    }

    # First period call: 5 days × 2 agents = 10 scans
    r1 = data_collector.collect_period_by_agent(start, end, default_goals, now=now)
    first_call_count = len(call_log)
    assert first_call_count == 10

    # Second call: all 5 days are past, all cached → no new scans
    r2 = data_collector.collect_period_by_agent(start, end, default_goals, now=now)
    assert len(call_log) == first_call_count, "per-agent cache miss on second call"

    # Results identical
    assert r1 == r2


def test_per_agent_cache_survives_goal_change(patched_providers, default_goals):
    """Per-agent cache key is (date, agent_id) — goals don't affect it."""
    target = date(2026, 4, 15)
    now = _utc_now(2026, 4, 30)

    call_log = []
    orig = patched_providers["claude_code"].collect_tokens_and_tools

    def tracking(target):
        call_log.append(target)
        return orig(target)

    patched_providers["claude_code"].collect_tokens_and_tools = tracking
    patched_providers["claude_code"].data = {
        target.isoformat(): {"tokens": 100, "tool_calls": 1, "focus_min": 5.0}
    }

    # Warm per-agent cache
    data_collector.collect_period_by_agent(target, target, default_goals, now=now)
    assert len(call_log) == 1

    # Change goals
    new_goals = replace(default_goals, tokens=999_999)

    # Cache hit: no new scan
    data_collector.collect_period_by_agent(target, target, new_goals, now=now)
    assert len(call_log) == 1
