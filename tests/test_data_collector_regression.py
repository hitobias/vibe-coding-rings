"""
Regression tests for collect_day_metrics() locking v1.2.0 behavior.

These tests must pass against v1.2.0 code AS-IS. They exist so that the
upcoming refactor (RawDayMetrics + immutable cache layer) cannot silently
change the public return value of collect_day_metrics().

If any of these break after the refactor, the dashboard will be wrong —
investigate before changing the test.
"""
from __future__ import annotations

from datetime import date

import data_collector
from config import Goals


def test_tokens_aggregate_across_enabled_providers(patched_providers, default_goals):
    target = date(2026, 4, 15)
    patched_providers["claude_code"].data = {
        target.isoformat(): {"tokens": 800_000, "tool_calls": 30, "focus_min": 60.0}
    }
    patched_providers["codex"].data = {
        target.isoformat(): {"tokens": 200_000, "tool_calls": 15, "focus_min": 25.0}
    }
    # gemini and opencode are enabled in default_goals? No — only claude_code + codex
    # are in default_goals.enabled_agents. Set data on gemini anyway to confirm
    # disabled agents are NOT summed.
    patched_providers["gemini"].data = {
        target.isoformat(): {"tokens": 999_999, "tool_calls": 99, "focus_min": 99.0}
    }

    m = data_collector.collect_day_metrics(target, default_goals)

    assert m.tokens == 1_000_000  # 800k + 200k, gemini NOT counted
    assert m.tool_calls == 45  # 30 + 15
    assert m.focus_min == 85.0  # 60 + 25


def test_unavailable_provider_excluded(patched_providers, default_goals):
    target = date(2026, 4, 15)
    patched_providers["claude_code"].data = {
        target.isoformat(): {"tokens": 500_000, "tool_calls": 10, "focus_min": 30.0}
    }
    # Codex is enabled in default_goals BUT not available on this machine
    patched_providers["codex"].available = False
    patched_providers["codex"].data = {
        target.isoformat(): {"tokens": 999_999, "tool_calls": 99, "focus_min": 99.0}
    }

    m = data_collector.collect_day_metrics(target, default_goals)

    # Only claude_code's values should appear; codex is unavailable
    assert m.tokens == 500_000
    assert m.tool_calls == 10
    assert m.focus_min == 30.0


def test_pct_calculation_against_goals(patched_providers, default_goals):
    target = date(2026, 4, 15)
    patched_providers["claude_code"].data = {
        target.isoformat(): {
            "tokens": 500_000,  # 50% of 1M goal
            "tool_calls": 25,  # 50% of 50 goal
            "focus_min": 60.0,  # 50% of 120 goal
        }
    }
    # Codex contributes nothing for cleaner pct math
    patched_providers["codex"].data = {}

    m = data_collector.collect_day_metrics(target, default_goals)

    assert m.tokens == 500_000
    assert m.tool_calls == 25
    assert m.focus_min == 60.0
    # Public pct fields exposed by collect_day_metrics (v1.2.0 contract)
    assert m.token_pct == 0.5
    assert m.tool_pct == 0.5
    assert m.focus_pct == 0.5


def test_zero_data_returns_zeros(patched_providers, default_goals):
    """Day with no agent activity returns all-zero metrics, not an error."""
    target = date(2026, 4, 15)
    # No data set on any provider; all return zeros via FakeProvider defaults
    m = data_collector.collect_day_metrics(target, default_goals)

    assert m.tokens == 0
    assert m.tool_calls == 0
    assert m.focus_min == 0.0
    assert m.token_pct == 0.0
    assert m.tool_pct == 0.0
    assert m.focus_pct == 0.0
    assert m.date == target.isoformat()


def test_focus_min_is_rounded_to_one_decimal(patched_providers, default_goals):
    """v1.2.0 rounds focus_min to 1 decimal place. Lock that."""
    target = date(2026, 4, 15)
    patched_providers["claude_code"].data = {
        target.isoformat(): {"focus_min": 30.123, "tokens": 0, "tool_calls": 0}
    }
    patched_providers["codex"].data = {
        target.isoformat(): {"focus_min": 25.456, "tokens": 0, "tool_calls": 0}
    }

    m = data_collector.collect_day_metrics(target, default_goals)

    # 55.579 → 55.6 after round(_, 1)
    assert m.focus_min == 55.6
