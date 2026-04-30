"""
Shared pytest fixtures for vibe-coding-rings tests.

Strategy: replace `data_collector._PROVIDERS` with a FakeProvider registry
so tests run without touching real ~/.claude, ~/.codex, etc. data.
This keeps tests deterministic and fast (no filesystem I/O on actual
agent data).
"""
from __future__ import annotations

from datetime import date
from typing import Any
from unittest.mock import patch

import pytest

import data_collector
from agent_providers import AgentProvider
from config import Goals


class FakeProvider(AgentProvider):
    """
    A deterministic AgentProvider for tests.

    Configure per-day return values via the `data` dict, keyed by ISO date string.
    Missing dates return zeros.
    """

    def __init__(
        self,
        name: str,
        data: dict[str, dict[str, Any]] | None = None,
        available: bool = True,
    ) -> None:
        self.name = name
        self.data = data or {}
        self.available = available

    def is_available(self) -> bool:
        return self.available

    def collect_tokens_and_tools(self, target: date) -> tuple[int, int]:
        d = self.data.get(target.isoformat(), {})
        return d.get("tokens", 0), d.get("tool_calls", 0)

    def collect_focus_minutes(self, target: date) -> float:
        d = self.data.get(target.isoformat(), {})
        return d.get("focus_min", 0.0)

    def collect_hourly(self, target: date) -> dict[str, list]:
        return {"tokens": [0] * 24, "tools": [0] * 24, "focus": [0.0] * 24}


@pytest.fixture
def default_goals() -> Goals:
    """A predictable Goals object for assertions."""
    return Goals(
        tokens=1_000_000,
        focus_min=120,
        tool_calls=50,
        lang="en",
        enabled_agents=["claude_code", "codex"],
    )


@pytest.fixture
def patched_providers():
    """
    Yields a context where data_collector._PROVIDERS is replaced with a
    FakeProvider registry. The test mutates `providers["claude_code"].data`
    etc. to set per-day values.

    Also clears any caches so each test starts fresh.
    """
    fakes: dict[str, FakeProvider] = {
        "claude_code": FakeProvider("claude_code"),
        "codex": FakeProvider("codex"),
        "gemini": FakeProvider("gemini"),
        "opencode": FakeProvider("opencode"),
    }
    # Clear in-memory caches before each test so prior cached values
    # from real fixtures (or prior tests) don't bleed in.
    data_collector._cache.clear()
    if hasattr(data_collector, "_immutable_cache"):
        data_collector._immutable_cache.clear()
    if hasattr(data_collector, "_immutable_agent_cache"):
        data_collector._immutable_agent_cache.clear()
    with patch.object(data_collector, "_PROVIDERS", fakes):
        yield fakes
    data_collector._cache.clear()
    if hasattr(data_collector, "_immutable_cache"):
        data_collector._immutable_cache.clear()
    if hasattr(data_collector, "_immutable_agent_cache"):
        data_collector._immutable_agent_cache.clear()
