from __future__ import annotations
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone, timedelta

from config import Goals
from agent_providers import (
    ClaudeCodeProvider, CodexProvider, GeminiProvider, OpenCodeProvider,
    AgentProvider, _local_tz, _local_date_to_utc_ms_range,
)

# ── Provider registry ─────────────────────────────────────────────────────────

_PROVIDERS: dict[str, AgentProvider] = {
    "claude_code": ClaudeCodeProvider(),
    "codex":       CodexProvider(),
    "gemini":      GeminiProvider(),
    "opencode":    OpenCodeProvider(),
}


def _active_providers(goals: Goals) -> list[AgentProvider]:
    return [p for k, p in _PROVIDERS.items()
            if k in goals.enabled_agents and p.is_available()]


# ── v1.3.0 Layered cache design ───────────────────────────────────────────────
#
# RawDayMetrics holds facts (tokens/tool_calls/focus_min). DayMetrics holds
# the same facts plus goal-derived pct. Past days are cached forever as
# RawDayMetrics keyed only on (date, agents_signature) — goal threshold
# changes don't invalidate the past, only the threshold-derived pcts which
# we recompute on every read. This makes 30-day rollups (Living Wrapped
# current-month live view) cheap after first cold scan.
#
# Current day still uses the existing per-minute cache because raw values
# are mutating during the day.

@dataclass(frozen=True)
class RawDayMetrics:
    date: str
    tokens: int
    tool_calls: int
    focus_min: float


@dataclass
class DayMetrics:
    date: str
    tokens: int
    tool_calls: int
    focus_min: float
    token_pct: float = 0.0
    tool_pct:  float = 0.0
    focus_pct: float = 0.0


def _with_goals(m: DayMetrics, goals: Goals) -> DayMetrics:
    m.token_pct = m.tokens    / goals.tokens    if goals.tokens    else 0
    m.tool_pct  = m.tool_calls / goals.tool_calls if goals.tool_calls else 0
    m.focus_pct = m.focus_min  / goals.focus_min  if goals.focus_min  else 0
    return m


def _raw_to_day(raw: RawDayMetrics, goals: Goals) -> DayMetrics:
    m = DayMetrics(
        date=raw.date,
        tokens=raw.tokens,
        tool_calls=raw.tool_calls,
        focus_min=raw.focus_min,
    )
    _with_goals(m, goals)
    return m


def _agents_signature(goals: Goals) -> tuple[str, ...]:
    return tuple(sorted(goals.enabled_agents))


def _today_local(now: datetime | None = None) -> date:
    if now is None:
        now = datetime.now().astimezone(_local_tz())
    return now.date()


# ── Caches ────────────────────────────────────────────────────────────────────

_cache: dict[tuple, DayMetrics] = {}                      # current day, per-minute
_immutable_cache: dict[tuple, RawDayMetrics] = {}         # past days, forever


def clear_immutable_cache() -> None:
    """Clear the past-day cache. For tests."""
    _immutable_cache.clear()


# ── Public API ────────────────────────────────────────────────────────────────

def _scan_raw(target: date, goals: Goals) -> RawDayMetrics:
    providers = _active_providers(goals)
    tokens = 0
    tool_calls = 0
    focus_min = 0.0
    for p in providers:
        t, tc = p.collect_tokens_and_tools(target)
        tokens     += t
        tool_calls += tc
        focus_min  += p.collect_focus_minutes(target)
    return RawDayMetrics(
        date=target.isoformat(),
        tokens=tokens,
        tool_calls=tool_calls,
        focus_min=round(focus_min, 1),
    )


def collect_day_metrics(
    target: date, goals: Goals, *, now: datetime | None = None
) -> DayMetrics:
    today = _today_local(now)

    if target < today:
        # Past day: immutable. Cache by (date, agents_signature). Goal
        # threshold changes do NOT invalidate this cache.
        ikey = (target.isoformat(), _agents_signature(goals))
        raw = _immutable_cache.get(ikey)
        if raw is None:
            raw = _scan_raw(target, goals)
            _immutable_cache[ikey] = raw
        return _raw_to_day(raw, goals)

    # Current day (or future): use per-minute cache with full goals key
    # because pcts AND raw values both move while the day is live.
    cache_key = (
        round(time.time() / 60), target.isoformat(),
        goals.tokens, goals.focus_min, goals.tool_calls,
        _agents_signature(goals),
    )
    if cache_key in _cache:
        return _cache[cache_key]

    raw = _scan_raw(target, goals)
    m = _raw_to_day(raw, goals)
    _cache[cache_key] = m
    return m


def collect_history(goals: Goals, days: int = 7) -> list[DayMetrics]:
    today = date.today()
    return [collect_day_metrics(today - timedelta(days=i), goals) for i in range(days)]


# ── v1.3.0 Period collection (for Living Wrapped) ─────────────────────────────
#
# Built on top of collect_day_metrics(). Past-day values come from the
# immutable cache (warm after first scan). Per-agent values use a separate
# per-agent immutable cache so the live current-month view (60s poll) stays
# cheap. Aggregate cache and per-agent cache coexist — they serve different
# query shapes.

_immutable_agent_cache: dict[tuple, RawDayMetrics] = {}    # (date, agent_id) → raw, forever


def clear_immutable_agent_cache() -> None:
    """Clear the per-agent past-day cache. For tests."""
    _immutable_agent_cache.clear()


@dataclass(frozen=True)
class PeriodTotals:
    tokens: int
    tool_calls: int
    focus_min: float


@dataclass(frozen=True)
class AgentPeriodTotals:
    agent_id: str
    tokens: int
    tool_calls: int
    focus_min: float


def _date_range(start: date, end: date):
    """Inclusive date iterator from start..end. If end < start, yields nothing."""
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def _scan_agent_raw(provider: AgentProvider, agent_id: str, target: date) -> RawDayMetrics:
    t, tc = provider.collect_tokens_and_tools(target)
    fm = provider.collect_focus_minutes(target)
    return RawDayMetrics(
        date=target.isoformat(),
        tokens=t,
        tool_calls=tc,
        focus_min=round(fm, 1),
    )


def _agent_day_raw(
    agent_id: str, target: date, *, now: datetime | None = None
) -> RawDayMetrics | None:
    """
    Get raw per-agent values for a single day. Returns None if the agent
    isn't in _PROVIDERS or isn't available. Past days cached forever.

    Per-agent values are independent of goals.enabled_agents — toggling
    other agents on/off does NOT invalidate this cache.
    """
    provider = _PROVIDERS.get(agent_id)
    if provider is None or not provider.is_available():
        return None

    today = _today_local(now)
    if target < today:
        ikey = (target.isoformat(), agent_id)
        raw = _immutable_agent_cache.get(ikey)
        if raw is None:
            raw = _scan_agent_raw(provider, agent_id, target)
            _immutable_agent_cache[ikey] = raw
        return raw

    # Current day (or future): scan every call. Per-agent live data
    # changes throughout the day; the per-minute aggregate cache in
    # collect_day_metrics covers the dashboard hot path.
    return _scan_agent_raw(provider, agent_id, target)


def collect_period_metrics(
    start: date, end: date, goals: Goals, *, now: datetime | None = None
) -> PeriodTotals:
    """Sum totals across all enabled+available agents for [start, end]."""
    tokens = 0
    tool_calls = 0
    focus_min = 0.0
    for d in _date_range(start, end):
        m = collect_day_metrics(d, goals, now=now)
        tokens += m.tokens
        tool_calls += m.tool_calls
        focus_min += m.focus_min
    return PeriodTotals(
        tokens=tokens,
        tool_calls=tool_calls,
        focus_min=round(focus_min, 1),
    )


def collect_period_daily_series(
    start: date, end: date, goals: Goals, *, now: datetime | None = None
) -> list[DayMetrics]:
    """One DayMetrics per day in [start, end]. Used to render the calendar grid."""
    return [collect_day_metrics(d, goals, now=now) for d in _date_range(start, end)]


def collect_period_by_agent(
    start: date, end: date, goals: Goals, *, now: datetime | None = None
) -> list[AgentPeriodTotals]:
    """
    Per-agent breakdown for the period. Iterates only enabled+available agents.
    Past-day values come from _immutable_agent_cache (warm after first scan);
    current day is scanned every call.
    """
    results: list[AgentPeriodTotals] = []
    for agent_id in goals.enabled_agents:
        provider = _PROVIDERS.get(agent_id)
        if provider is None or not provider.is_available():
            continue
        tokens = 0
        tool_calls = 0
        focus_min = 0.0
        for d in _date_range(start, end):
            raw = _agent_day_raw(agent_id, d, now=now)
            if raw is None:
                continue
            tokens += raw.tokens
            tool_calls += raw.tool_calls
            focus_min += raw.focus_min
        results.append(AgentPeriodTotals(
            agent_id=agent_id,
            tokens=tokens,
            tool_calls=tool_calls,
            focus_min=round(focus_min, 1),
        ))
    return results


def collect_period_comparison(
    curr_start: date, curr_end: date,
    prev_start: date, prev_end: date,
    goals: Goals,
    *, now: datetime | None = None,
) -> dict:
    """
    Returns a delta_prev shape for the capsule JSON. Encodes the basis and
    the zero-division policy in self-documenting fields so the renderer
    doesn't have to guess.

    Delta semantics: (curr - prev) / prev. 0.42 means +42%, -0.10 means -10%.
    Zero division: if prev > 0, return float. If prev == 0 and curr > 0,
    return None with a sentinel "_note" hinted via _zero_division_policy.
    If both 0, return 0.0.
    """
    curr = collect_period_metrics(curr_start, curr_end, goals, now=now)
    prev = collect_period_metrics(prev_start, prev_end, goals, now=now)

    def _delta(c: float, p: float) -> float | None:
        if p == 0:
            return None if c > 0 else 0.0
        return (c - p) / p

    return {
        "_basis": "caller_supplied_ranges",
        "_semantics": "(curr - prev) / prev; 0.42 = +42%; -0.10 = -10%; null = prev_zero",
        "_zero_division_policy": "prev=0,curr>0 → null; prev=0,curr=0 → 0.0",
        "tokens": _delta(curr.tokens, prev.tokens),
        "tool_calls": _delta(curr.tool_calls, prev.tool_calls),
        "focus_min": _delta(curr.focus_min, prev.focus_min),
    }


def calc_streak(history: list[DayMetrics]) -> int:
    streak = 0
    for day in history:
        if day.token_pct >= 1.0 and day.focus_pct >= 1.0 and day.tool_pct >= 1.0:
            streak += 1
        else:
            break
    return streak


def collect_hourly(target: date, goals: Goals) -> dict[str, list]:
    """
    Returns 24-bucket arrays keyed by LOCAL hour for tokens, tool_calls,
    and focus_min, aggregated across all active providers.
    """
    providers = _active_providers(goals)
    tokens_h = [0]   * 24
    tools_h  = [0]   * 24
    focus_h  = [0.0] * 24

    for p in providers:
        hourly = p.collect_hourly(target)
        for h in range(24):
            tokens_h[h] += hourly["tokens"][h]
            tools_h[h]  += hourly["tools"][h]
            focus_h[h]  += hourly["focus"][h]

    return {"tokens": tokens_h, "tools": tools_h, "focus": focus_h}


# ── CLI test ──────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    from config import load_config
    goals = load_config()
    today = date.today()
    tz    = _local_tz()
    start_ms, end_ms = _local_date_to_utc_ms_range(today)
    print(f"Local date:  {today}  (tz: {tz})")
    print(f"UTC range:   {datetime.fromtimestamp(start_ms/1000, tz=timezone.utc).isoformat()}")
    print(f"          →  {datetime.fromtimestamp(end_ms/1000,   tz=timezone.utc).isoformat()}")
    print(f"Agents:      {goals.enabled_agents}")
    print()
    m = collect_day_metrics(today, goals)
    print(f"Tokens:      {m.tokens:,}  ({m.token_pct:.1%})")
    print(f"Focus time:  {m.focus_min:.1f} min  ({m.focus_pct:.1%})")
    print(f"Tool calls:  {m.tool_calls}  ({m.tool_pct:.1%})")
    history = collect_history(goals, days=7)
    streak  = calc_streak(history)
    print(f"Streak:      {streak} day(s)")
    print("\n7-day history:")
    for d in history:
        ok = all([d.token_pct >= 1, d.focus_pct >= 1, d.tool_pct >= 1])
        print(f"  {d.date}  tokens={d.tokens:,}  focus={d.focus_min:.0f}min  tools={d.tool_calls}  {'✓' if ok else '○'}")
