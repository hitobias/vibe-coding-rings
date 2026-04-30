from __future__ import annotations
import logging
import sys
import threading
import time
import webbrowser
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from agent_providers import _local_tz
from config import Goals, load_config, save_config
import capsule
from data_collector import (
    collect_day_metrics, collect_history, calc_streak, collect_hourly,
    collect_period_metrics,
    _PROVIDERS,
)

logger = logging.getLogger("vibe-coding-rings")

# When running as a py2app bundle, Resources/ is two levels above the binary.
if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).parent.parent / "Resources"
else:
    BASE_DIR = Path(__file__).parent
PORT = 8765

@asynccontextmanager
async def _lifespan(app: FastAPI):
    """
    Startup: pre-warm the past-day immutable cache for the current month
    in a background thread so the first /api/capsule/current is sub-100ms
    even on a heavy ~/.claude/projects directory.
    """
    def _prewarm():
        try:
            goals = load_config()
            today = datetime.now().astimezone(_local_tz()).date()
            month_start = date(today.year, today.month, 1)
            collect_period_metrics(month_start, today, goals)
        except Exception as e:
            logger.warning("pre-warm failed (non-fatal): %s", e)

    threading.Thread(target=_prewarm, daemon=True, name="capsule-prewarm").start()
    yield


app = FastAPI(title="Vibe Coding Rings", lifespan=_lifespan)

# Callbacks invoked after goals are saved (used by menubar.py for instant refresh)
_goals_changed_callbacks: list = []

def register_goals_changed(fn) -> None:
    _goals_changed_callbacks.append(fn)


# ---------- Pydantic models ----------

class GoalsIn(BaseModel):
    tokens: int
    focus_min: int
    tool_calls: int

class LangIn(BaseModel):
    lang: str

class AgentsIn(BaseModel):
    enabled: list[str]


AGENT_META: dict[str, dict] = {
    "claude_code": {"label": "Claude Code", "dir": "~/.claude"},
    "codex":       {"label": "Codex",       "dir": "~/.codex"},
    "gemini":      {"label": "Gemini CLI",  "dir": "~/.gemini"},
    "opencode":    {"label": "OpenCode",    "dir": "~/.opencode"},
}


# ---------- API routes (must be before static mount) ----------

@app.get("/api/today")
def api_today():
    goals = load_config()
    today = date.today()
    metrics = collect_day_metrics(today, goals)
    history = collect_history(goals, days=7)
    streak = calc_streak(history)
    return {
        "metrics": {
            "date": metrics.date,
            "tokens": metrics.tokens,
            "tool_calls": metrics.tool_calls,
            "focus_min": metrics.focus_min,
            "token_pct": metrics.token_pct,
            "tool_pct": metrics.tool_pct,
            "focus_pct": metrics.focus_pct,
        },
        "streak": streak,
        "goals": {
            "tokens": goals.tokens,
            "focus_min": goals.focus_min,
            "tool_calls": goals.tool_calls,
        },
    }


@app.get("/api/history")
def api_history():
    goals = load_config()
    history = collect_history(goals, days=7)
    return [
        {
            "date": m.date,
            "tokens": m.tokens,
            "tool_calls": m.tool_calls,
            "focus_min": m.focus_min,
            "token_pct": m.token_pct,
            "tool_pct": m.tool_pct,
            "focus_pct": m.focus_pct,
        }
        for m in history
    ]


@app.get("/api/goals")
def api_get_goals():
    goals = load_config()
    return {"tokens": goals.tokens, "focus_min": goals.focus_min, "tool_calls": goals.tool_calls}


@app.post("/api/goals")
def api_set_goals(body: GoalsIn):
    if body.tokens < 10_000 or body.focus_min < 1 or body.tool_calls < 1:
        raise HTTPException(status_code=400, detail="Invalid goal values")
    goals = load_config()   # preserve lang and enabled_agents
    goals.tokens    = body.tokens
    goals.focus_min = body.focus_min
    goals.tool_calls = body.tool_calls
    save_config(goals)
    for fn in _goals_changed_callbacks:
        try:
            fn()
        except Exception:
            pass
    return {"tokens": goals.tokens, "focus_min": goals.focus_min, "tool_calls": goals.tool_calls}


@app.get("/api/agents")
def api_get_agents():
    goals = load_config()
    return [
        {
            "id":        aid,
            "label":     meta["label"],
            "dir":       meta["dir"],
            "enabled":   aid in goals.enabled_agents,
            "available": _PROVIDERS[aid].is_available(),
        }
        for aid, meta in AGENT_META.items()
    ]


@app.post("/api/agents")
def api_set_agents(body: AgentsIn):
    valid = set(AGENT_META.keys())
    enabled = [a for a in body.enabled if a in valid]
    if not enabled:
        raise HTTPException(status_code=400, detail="At least one agent must be enabled")
    goals = load_config()
    goals.enabled_agents = enabled
    save_config(goals)
    for fn in _goals_changed_callbacks:
        try:
            fn()
        except Exception:
            pass
    return {"enabled": enabled}


@app.post("/api/lang")
def api_set_lang(body: LangIn):
    if body.lang not in ("zh", "en"):
        raise HTTPException(status_code=400, detail="lang must be zh|en")
    goals = load_config()
    goals.lang = body.lang
    save_config(goals)
    for fn in _goals_changed_callbacks:
        try:
            fn()
        except Exception:
            pass
    return {"lang": body.lang}


@app.get("/api/hourly")
def api_hourly(metric: str = "tokens", d: str = ""):
    """Hourly breakdown for a metric on a given date (defaults to today)."""
    if metric not in ("tokens", "tools", "focus"):
        raise HTTPException(status_code=400, detail="metric must be tokens|tools|focus")
    try:
        target = date.fromisoformat(d) if d else date.today()
    except ValueError:
        raise HTTPException(status_code=400, detail="invalid date")

    goals = load_config()
    hourly_data = collect_hourly(target, goals)
    day_metrics = collect_day_metrics(target, goals)

    goal_map  = {"tokens": goals.tokens, "tools": goals.tool_calls, "focus": goals.focus_min}
    total_map = {"tokens": day_metrics.tokens, "tools": day_metrics.tool_calls, "focus": day_metrics.focus_min}

    return {
        "metric": metric,
        "date": target.isoformat(),
        "hourly": hourly_data[metric],
        "total": total_map[metric],
        "goal": goal_map[metric],
    }


# ---------- v1.3.0 Living Wrapped capsule API ----------


class CapsuleNoteIn(BaseModel):
    text: str


def _is_valid_period_id(period_id: str) -> bool:
    if len(period_id) != 7 or period_id[4] != "-":
        return False
    try:
        y = int(period_id[:4])
        m = int(period_id[5:7])
    except ValueError:
        return False
    return 1900 <= y <= 9999 and 1 <= m <= 12


@app.get("/api/capsule/current")
def api_capsule_current():
    """Live current-month Wrapped view. Polled every 60s by the overlay."""
    goals = load_config()
    return capsule.build_current_view(goals=goals)


@app.get("/api/capsule/{period_id}")
def api_capsule_get(period_id: str):
    """
    Archived snapshot, OR live view if period_id is the current month, OR
    404 with a hint payload if neither (UI shows the Generate CTA).
    """
    if not _is_valid_period_id(period_id):
        raise HTTPException(status_code=400, detail="period_id must be YYYY-MM")
    if period_id == capsule.current_period_id():
        goals = load_config()
        return capsule.build_current_view(goals=goals)
    snap = capsule.read_snapshot(period_id)
    if snap is None:
        raise HTTPException(
            status_code=404,
            detail={"action": "generate", "period_id": period_id},
        )
    return snap


@app.get("/api/capsules")
def api_capsule_list():
    """
    List of capsule period_ids sorted descending (newest first), plus the
    current-month period_id flagged so the shelf UI can show "April (live)".
    """
    return {
        "current": capsule.current_period_id(),
        "snapshots": capsule.list_snapshots(),
    }


@app.post("/api/capsule/{period_id}")
def api_capsule_generate(period_id: str):
    """
    Generate (or regenerate) a locked snapshot. Used by the CTA banner and
    by the menubar "Generate Last Month Capsule" entry. Synchronous —
    callers expect to see the saved snapshot in the response.
    """
    if not _is_valid_period_id(period_id):
        raise HTTPException(status_code=400, detail="period_id must be YYYY-MM")
    if period_id == capsule.current_period_id():
        raise HTTPException(
            status_code=400,
            detail="cannot lock the current month — open #capsule=current instead",
        )
    try:
        snap = capsule.write_snapshot(period_id)
    except Exception as e:
        logger.exception("capsule write failed for %s", period_id)
        raise HTTPException(status_code=500, detail=f"write failed: {e}") from e
    return snap


@app.patch("/api/capsule/{period_id}/note")
def api_capsule_update_note(period_id: str, body: CapsuleNoteIn):
    """CEO #3: edit the inline note on a locked capsule."""
    if not _is_valid_period_id(period_id):
        raise HTTPException(status_code=400, detail="period_id must be YYYY-MM")
    if period_id == capsule.current_period_id():
        raise HTTPException(
            status_code=400,
            detail="current-month view doesn't have a saved note — generate the snapshot first",
        )
    snap = capsule.update_snapshot_note(period_id, body.text)
    if snap is None:
        raise HTTPException(status_code=404, detail="snapshot not found")
    return snap


@app.get("/api/anniversaries")
def api_anniversaries():
    """CEO #2: capsules that match an anniversary of today (1mo, 3mo, 6mo, 1yr+)."""
    return {"matches": capsule.anniversary_matches()}


# ---------- Static files (after API routes) ----------

static_dir = BASE_DIR / "static"
app.mount("/", StaticFiles(directory=str(static_dir), html=True), name="static")


# ---------- Entry point ----------

def _open_browser():
    time.sleep(0.8)
    webbrowser.open(f"http://localhost:{PORT}")


if __name__ == "__main__":
    print(f"Starting Vibe Coding Rings at http://localhost:{PORT}")
    threading.Thread(target=_open_browser, daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
