"""
v1.3.0 Living Wrapped — capsule generation, persistence, and view building.

Public surface:
    PeriodId                                — type alias for "YYYY-MM"
    period_id_from_date(target)             — date → "YYYY-MM"
    period_bounds(period_id)                — "YYYY-MM" → (start, end) inclusive
    current_period_id(now=None)             — "YYYY-MM" for today (local tz)
    prev_period_id(period_id)               — month before this one

    effective_settings_at(timestamp)        — settings_history.jsonl playback to a moment
    write_snapshot(period_id, now=None)     — atomic .tmp + os.replace
    read_snapshot(period_id)                — None on missing/corrupted
    list_snapshots()                        — descending PeriodId list, skips corrupted
    update_snapshot_note(period_id, text)   — CEO #3 inline note edit on locked capsule

    build_current_view(now, goals)          — live current month, is_locked=False
    compute_personal_records(now, goals)    — CEO #1 lifetime + best-ever across capsules
    anniversary_matches(now=None)           — CEO #2 capsules whose period_id matches "this date"

Design references (see hitobias-main-design-20260430-085629.md):
    R3  era-artifact correctness via effective_settings_at(period_end)
    R4  RawDayMetrics + cache split (in data_collector)
    R7  build order: this is Step 3
    DR  design review resolutions (calendar grid, banner state, etc.)
    CEO 3 cherry-picks: Personal Records, Anniversary, Inline Note
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from agent_providers import _local_tz
from config import (
    CAPSULE_DIR,
    SETTINGS_HISTORY_FILE,
    Goals,
    load_config,
)
from data_collector import (
    DayMetrics,
    collect_period_metrics,
    collect_period_daily_series,
    collect_period_by_agent,
    collect_period_comparison,
)


# ── Type alias ────────────────────────────────────────────────────────────────

PeriodId = str  # "YYYY-MM"


# ── Period helpers ────────────────────────────────────────────────────────────

def period_id_from_date(target: date) -> PeriodId:
    return f"{target.year:04d}-{target.month:02d}"


def period_bounds(period_id: PeriodId) -> tuple[date, date]:
    """Inclusive [start, end] for "YYYY-MM"."""
    year_str, month_str = period_id.split("-")
    y, m = int(year_str), int(month_str)
    start = date(y, m, 1)
    if m == 12:
        end = date(y, 12, 31)
    else:
        end = date(y, m + 1, 1) - timedelta(days=1)
    return start, end


def _today_local(now: datetime | None = None) -> date:
    if now is None:
        now = datetime.now().astimezone(_local_tz())
    return now.date()


def current_period_id(now: datetime | None = None) -> PeriodId:
    return period_id_from_date(_today_local(now))


def prev_period_id(period_id: PeriodId) -> PeriodId:
    y, m = period_id.split("-")
    yi, mi = int(y), int(m)
    if mi == 1:
        return f"{yi - 1:04d}-12"
    return f"{yi:04d}-{mi - 1:02d}"


def _months_diff(later: date, earlier: date) -> int:
    """Calendar-month delta. (later.year-earlier.year)*12 + (later.month-earlier.month)."""
    return (later.year - earlier.year) * 12 + (later.month - earlier.month)


# ── settings_history.jsonl playback ───────────────────────────────────────────

_TRACKED_FIELDS = ("tokens", "focus_min", "tool_calls", "lang", "enabled_agents")


def _parse_iso(s: Any) -> datetime | None:
    if not isinstance(s, str):
        return None
    try:
        return datetime.fromisoformat(s)
    except (ValueError, TypeError):
        return None


def _read_history_entries() -> list[dict]:
    """Read settings_history.jsonl, skipping malformed lines."""
    if not SETTINGS_HISTORY_FILE.exists():
        return []
    entries: list[dict] = []
    try:
        text = SETTINGS_HISTORY_FILE.read_text(encoding="utf-8")
    except OSError:
        return []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return entries


def effective_settings_at(timestamp: datetime) -> dict:
    """
    Return the Goals-shape dict that was effective at `timestamp`.

    Walks settings_history.jsonl chronologically. Most recent _bootstrap
    entry with ts ≤ timestamp provides the baseline; per-field change
    events with ts ≤ timestamp are then applied in chronological order.

    Falls back to current load_config() if no usable bootstrap exists.
    """
    entries = _read_history_entries()

    # Pair entries with parsed datetimes; drop unparseable
    parsed: list[tuple[datetime, dict]] = []
    for e in entries:
        ts = _parse_iso(e.get("ts"))
        if ts is None:
            continue
        parsed.append((ts, e))

    eligible = [(t, e) for (t, e) in parsed if t <= timestamp]
    eligible.sort(key=lambda x: x[0])

    # Find baseline: most recent _bootstrap among eligible
    baseline: dict | None = None
    for _, e in eligible:
        if e.get("field") == "_bootstrap":
            new = e.get("new")
            if isinstance(new, dict):
                baseline = dict(new)

    if baseline is None:
        # No bootstrap before timestamp — fall back to current config
        return asdict(load_config())

    # Apply per-field changes in chronological order
    result = dict(baseline)
    for _, e in eligible:
        f = e.get("field")
        if f == "_bootstrap":
            continue
        if f in _TRACKED_FIELDS:
            result[f] = e.get("new")

    return result


def _settings_to_goals(settings: dict) -> Goals:
    """Convert a dict from effective_settings_at into a Goals object."""
    return Goals(
        tokens=int(settings.get("tokens", 1_000_000)),
        focus_min=int(settings.get("focus_min", 120)),
        tool_calls=int(settings.get("tool_calls", 50)),
        lang=str(settings.get("lang", "en")),
        enabled_agents=list(settings.get("enabled_agents", ["claude_code"])),
    )


# ── Period label localization ────────────────────────────────────────────────

_EN_MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)
_ZH_MONTHS = ("一月", "二月", "三月", "四月", "五月", "六月",
              "七月", "八月", "九月", "十月", "十一月", "十二月")


def _format_label(period_id: PeriodId, lang: str) -> str:
    y, m = period_id.split("-")
    yi, mi = int(y), int(m)
    if lang.startswith("zh"):
        return f"{_ZH_MONTHS[mi - 1]} {yi}"
    return f"{_EN_MONTHS[mi - 1]} {yi}"


# ── Highlights & coverage ────────────────────────────────────────────────────

def _is_perfect(d: DayMetrics) -> bool:
    return d.token_pct >= 1.0 and d.focus_pct >= 1.0 and d.tool_pct >= 1.0


def _compute_highlights(daily: list[DayMetrics]) -> dict:
    if not daily:
        return {
            "active_days": 0,
            "perfect_days": 0,
            "longest_streak": 0,
            "best_token_day": None,
            "best_focus_day": None,
            "best_tool_calls_day": None,
        }

    active = sum(
        1 for d in daily
        if d.tokens > 0 or d.tool_calls > 0 or d.focus_min > 0
    )
    perfect = sum(1 for d in daily if _is_perfect(d))

    # Longest consecutive run of perfect days within this period
    longest = run = 0
    for d in daily:
        if _is_perfect(d):
            run += 1
            longest = max(longest, run)
        else:
            run = 0

    def _best(metric_attr: str) -> dict | None:
        peak = None
        for d in daily:
            v = getattr(d, metric_attr)
            if v <= 0:
                continue
            if peak is None or v > peak[1]:
                peak = (d.date, v)
        if peak is None:
            return None
        return {"date": peak[0], "value": peak[1]}

    return {
        "active_days": active,
        "perfect_days": perfect,
        "longest_streak": longest,
        "best_token_day": _best("tokens"),
        "best_focus_day": _best("focus_min"),
        "best_tool_calls_day": _best("tool_calls"),
    }


def _compute_coverage(daily: list[DayMetrics], total_days: int) -> str:
    if not daily or total_days == 0:
        return "empty"
    days_with_data = sum(
        1 for d in daily
        if d.tokens > 0 or d.tool_calls > 0 or d.focus_min > 0
    )
    if days_with_data == 0:
        return "empty"
    if days_with_data / total_days >= 0.5:
        return "full"
    return "partial"


# ── Snapshot persistence ─────────────────────────────────────────────────────

def _snapshot_path(period_id: PeriodId) -> Path:
    return CAPSULE_DIR / f"{period_id}.json"


def _atomic_write_json(path: Path, payload: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def read_snapshot(period_id: PeriodId) -> dict | None:
    """
    Return parsed snapshot JSON or None on missing / corrupted / wrong-shape.
    A "wrong-shape" file (parses but no period.id) is treated like corrupted.
    """
    path = _snapshot_path(period_id)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    period = data.get("period")
    if not isinstance(period, dict) or period.get("id") != period_id:
        return None
    return data


def list_snapshots() -> list[PeriodId]:
    """Descending list of period_ids found in CAPSULE_DIR. Corrupted files skipped."""
    if not CAPSULE_DIR.exists():
        return []
    found: list[PeriodId] = []
    try:
        entries = sorted(CAPSULE_DIR.glob("*.json"), reverse=True)
    except OSError:
        return []
    for p in entries:
        period_id = p.stem
        # Validate shape: "YYYY-MM" only
        if len(period_id) != 7 or period_id[4] != "-":
            continue
        try:
            int(period_id[:4])
            int(period_id[5:7])
        except ValueError:
            continue
        # Actually parse to confirm it's not corrupted
        if read_snapshot(period_id) is None:
            continue
        found.append(period_id)
    return found


def update_snapshot_note(period_id: PeriodId, text: str) -> dict | None:
    """
    Update user_note on an existing locked snapshot.
    Returns the updated snapshot, or None if the snapshot is missing/corrupted.
    """
    snap = read_snapshot(period_id)
    if snap is None:
        return None
    # Cap note length defensively
    capped = text[:5000] if len(text) > 5000 else text
    snap["user_note"] = {
        "text": capped,
        "edited_at": datetime.now().astimezone(_local_tz()).isoformat(timespec="seconds"),
    }
    _atomic_write_json(_snapshot_path(period_id), snap)
    return snap


# ── View payload builder (shared by current + locked) ────────────────────────

def _period_view_payload(
    period_id: PeriodId,
    *,
    is_locked: bool,
    settings: dict,
    today: date,
    now: datetime | None = None,
) -> dict:
    """
    Build the JSON payload for either a live current view or a locked snapshot.

    For LIVE current view:
        - is_locked = False
        - daily/totals span [period_start, today] (cumulative through today)
        - delta_prev uses same-day-of-month basis (curr 1..today vs prev 1..today)

    For LOCKED snapshot:
        - is_locked = True
        - daily/totals span the full period
        - delta_prev uses full-period basis
    """
    goals = _settings_to_goals(settings)
    period_start, period_end = period_bounds(period_id)
    prev_id = prev_period_id(period_id)
    prev_start, prev_end = period_bounds(prev_id)
    total_period_days = (period_end - period_start).days + 1

    if is_locked:
        daily_end = period_end
        prev_daily_end = prev_end
    else:
        # Cap at today so we don't include tomorrow's empty data
        daily_end = today if today <= period_end else period_end
        # Same day-of-month into prev period (clamped if prev is shorter)
        days_into = (daily_end - period_start).days  # 0-indexed
        candidate = prev_start + timedelta(days=days_into)
        prev_daily_end = candidate if candidate <= prev_end else prev_end

    daily = collect_period_daily_series(period_start, daily_end, goals, now=now)
    totals = collect_period_metrics(period_start, daily_end, goals, now=now)
    by_agent = collect_period_by_agent(period_start, daily_end, goals, now=now)
    delta = collect_period_comparison(
        period_start, daily_end,
        prev_start, prev_daily_end,
        goals, now=now,
    )

    return {
        "period": {
            "id": period_id,
            "kind": "month",
            "start": period_start.isoformat(),
            "end": period_end.isoformat(),
            "label": _format_label(period_id, settings.get("lang", "en")),
            "is_locked": is_locked,
            "enabled_agents": list(settings.get("enabled_agents", [])),
            "goals_at_lock": {
                "tokens": settings.get("tokens"),
                "focus_min": settings.get("focus_min"),
                "tool_calls": settings.get("tool_calls"),
            },
            "lang_at_lock": settings.get("lang", "en"),
            "coverage": _compute_coverage(daily, total_period_days),
        },
        "totals": {
            "tokens": totals.tokens,
            "focus_min": totals.focus_min,
            "tool_calls": totals.tool_calls,
        },
        "delta_prev": delta,
        "highlights": _compute_highlights(daily),
        "by_agent": [
            {
                "id": a.agent_id,
                "tokens": a.tokens,
                "focus_min": a.focus_min,
                "tool_calls": a.tool_calls,
            }
            for a in by_agent
        ],
        "daily": [
            {
                "date": d.date,
                "tokens": d.tokens,
                "focus_min": d.focus_min,
                "tool_calls": d.tool_calls,
            }
            for d in daily
        ],
        "user_note": {"text": "", "edited_at": None},
    }


# ── Public: live current view ────────────────────────────────────────────────

def build_current_view(now: datetime | None = None, goals: Goals | None = None) -> dict:
    """Live current-month view. Reflects current goals/lang/enabled_agents."""
    today = _today_local(now)
    period_id = current_period_id(now)
    g = goals if goals is not None else load_config()
    settings = asdict(g)
    payload = _period_view_payload(
        period_id,
        is_locked=False,
        settings=settings,
        today=today,
        now=now,
    )
    payload["personal_records"] = compute_personal_records(now=now, goals=g)
    return payload


# ── Public: snapshot write ───────────────────────────────────────────────────

def write_snapshot(period_id: PeriodId, *, now: datetime | None = None) -> dict:
    """
    Generate a locked snapshot for `period_id` and write it atomically.

    The snapshot freezes settings as they were at period_end (NOT now).
    This is the era-artifact contract — capsule reflects the era it
    documents, not the moment we generated the doc.

    Re-running write_snapshot for a period_id that already exists overwrites
    the file. This is also the corrupted-file recovery path: delete the
    corrupted file (or just re-call) to regenerate.

    Note for CEO #3 inline note: if a prior snapshot exists with a user_note,
    we preserve it across regeneration so a re-lock doesn't wipe the note.
    """
    period_start, period_end = period_bounds(period_id)
    # Settings effective at the LAST MOMENT of the period (23:59:59 local)
    period_end_local = datetime.combine(
        period_end,
        datetime.min.time(),
    ).replace(hour=23, minute=59, second=59).astimezone(_local_tz())
    settings = effective_settings_at(period_end_local)

    today = _today_local(now)

    payload = _period_view_payload(
        period_id,
        is_locked=True,
        settings=settings,
        today=today,
        now=now,
    )

    # Preserve existing user_note if present
    prior = read_snapshot(period_id)
    if prior is not None:
        prior_note = prior.get("user_note") or {}
        if prior_note.get("text"):
            payload["user_note"] = prior_note

    g = _settings_to_goals(settings)
    payload["personal_records"] = compute_personal_records(now=now, goals=g)

    _atomic_write_json(_snapshot_path(period_id), payload)
    return payload


# ── Public: CEO cherry-pick #1 — Personal Records ────────────────────────────

def compute_personal_records(
    *, now: datetime | None = None, goals: Goals | None = None
) -> dict:
    """
    Walk all locked snapshots + current period to compute lifetime totals
    and best-ever per-metric days.

    longest_streak_ever uses each day's era-correct goals_at_lock for
    judging perfectness (per DR7 era-artifact framing). Streaks can span
    capsule boundaries.
    """
    g = goals if goals is not None else load_config()
    today = _today_local(now)

    # Build chronological list of (date_iso, raw_metrics, goals_for_judging)
    timeline: list[tuple[str, int, int, float, dict]] = []  # date, tokens, tool_calls, focus_min, goals_dict

    # 1) From locked snapshots (oldest → newest)
    for pid in sorted(list_snapshots()):
        snap = read_snapshot(pid)
        if snap is None:
            continue
        snap_goals = (snap.get("period") or {}).get("goals_at_lock") or {}
        for d in snap.get("daily") or []:
            date_iso = d.get("date")
            if not isinstance(date_iso, str):
                continue
            timeline.append((
                date_iso,
                int(d.get("tokens", 0)),
                int(d.get("tool_calls", 0)),
                float(d.get("focus_min", 0.0)),
                snap_goals,
            ))

    # 2) From current period (live, today and earlier within this month)
    current_pid = current_period_id(now)
    period_start, _ = period_bounds(current_pid)
    daily_today = collect_period_daily_series(period_start, today, g, now=now)
    current_goals_dict = asdict(g)
    for d in daily_today:
        timeline.append((
            d.date,
            d.tokens,
            d.tool_calls,
            d.focus_min,
            current_goals_dict,
        ))

    # Drop duplicates: if locked snapshot covers a date AND it's also in current
    # daily (shouldn't normally happen because current period_id != any locked
    # period_id), keep the locked version (older date wins via stable sort).
    seen: set[str] = set()
    deduped: list[tuple[str, int, int, float, dict]] = []
    for entry in sorted(timeline, key=lambda x: x[0]):
        if entry[0] in seen:
            continue
        seen.add(entry[0])
        deduped.append(entry)

    if not deduped:
        return {
            "lifetime_tokens": 0,
            "lifetime_tool_calls": 0,
            "lifetime_focus_min": 0.0,
            "best_token_day_ever": None,
            "best_focus_day_ever": None,
            "best_tool_calls_day_ever": None,
            "longest_streak_ever": {"value": 0, "ended_on": None},
        }

    # Aggregate
    lifetime_tokens = sum(e[1] for e in deduped)
    lifetime_tools = sum(e[2] for e in deduped)
    lifetime_focus = round(sum(e[3] for e in deduped), 1)

    def _argmax(idx: int) -> dict | None:
        peak: tuple[str, float] | None = None
        for e in deduped:
            v = e[idx]
            if v <= 0:
                continue
            if peak is None or v > peak[1]:
                peak = (e[0], v)
        if peak is None:
            return None
        return {"date": peak[0], "value": peak[1]}

    # Era-correct streak: each day judged by its own goals_at_lock
    longest = run = 0
    last_streak_end: str | None = None
    for date_iso, tk, tc, fm, gd in deduped:
        goal_t = int(gd.get("tokens", 1)) or 1
        goal_f = int(gd.get("focus_min", 1)) or 1
        goal_tc = int(gd.get("tool_calls", 1)) or 1
        is_perfect = (
            tk / goal_t >= 1.0
            and fm / goal_f >= 1.0
            and tc / goal_tc >= 1.0
        )
        if is_perfect:
            run += 1
            if run > longest:
                longest = run
                last_streak_end = date_iso
        else:
            run = 0

    return {
        "lifetime_tokens": lifetime_tokens,
        "lifetime_tool_calls": lifetime_tools,
        "lifetime_focus_min": lifetime_focus,
        "best_token_day_ever": _argmax(1),
        "best_tool_calls_day_ever": _argmax(2),
        "best_focus_day_ever": _argmax(3),
        "longest_streak_ever": {
            "value": longest,
            "ended_on": last_streak_end,
        },
    }


# ── Public: CEO cherry-pick #2 — Anniversary matches ─────────────────────────

def anniversary_matches(now: datetime | None = None) -> list[dict]:
    """
    Return locked snapshots whose period falls on a recognized anniversary
    relative to `now`. Currently surfaces 1-month, 3-month, 6-month, 1-year,
    and 2-year (and onward by year) matches.

    Each match: {period_id, label, anniversary_label} where anniversary_label
    is human text the banner can show ("a month ago", "a year ago", etc).
    """
    today = _today_local(now)
    matches: list[dict] = []
    for pid in list_snapshots():
        snap = read_snapshot(pid)
        if snap is None:
            continue
        period_dict = snap.get("period") or {}
        period_start_iso = period_dict.get("start")
        if not isinstance(period_start_iso, str):
            continue
        try:
            ps = date.fromisoformat(period_start_iso)
        except ValueError:
            continue

        months_ago = _months_diff(today, ps)
        anniv_label = _anniversary_label(months_ago)
        if anniv_label is None:
            continue
        matches.append({
            "period_id": pid,
            "label": period_dict.get("label") or pid,
            "anniversary_label": anniv_label,
            "months_ago": months_ago,
        })
    return matches


def _anniversary_label(months_ago: int) -> str | None:
    if months_ago == 1:
        return "a month ago"
    if months_ago == 3:
        return "three months ago"
    if months_ago == 6:
        return "six months ago"
    if months_ago == 12:
        return "a year ago"
    if months_ago > 12 and months_ago % 12 == 0:
        years = months_ago // 12
        return f"{years} years ago"
    return None
