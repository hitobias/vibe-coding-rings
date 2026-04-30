from __future__ import annotations
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from dataclasses import dataclass, asdict, field

# ── Platform-aware user-data dir for app state ────────────────────────────────
#
# v1.3.0 design decision: capsules and settings_history live in the platform
# user-data dir REGARDLESS of dev vs frozen. This is asymmetric with the
# old config.json behavior (which only moves to user-data when frozen) and
# is intentional: capsules are forever artifacts, dev `git clean` shouldn't
# wipe them. config.json stays where it was for backward compatibility.

def _user_data_dir() -> Path:
    """
    macOS:   ~/Library/Application Support/VibeCodingRings/
    Windows: %APPDATA%\\VibeCodingRings\\
    Linux:   ~/.local/share/VibeCodingRings/
    """
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "VibeCodingRings"
    if sys.platform.startswith("win"):
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / "VibeCodingRings"
    # Linux + everything else: XDG default
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg) if xdg else Path.home() / ".local" / "share"
    return base / "VibeCodingRings"


USER_DATA_DIR = _user_data_dir()
CAPSULE_DIR = USER_DATA_DIR / "capsules"
SETTINGS_HISTORY_FILE = USER_DATA_DIR / "settings_history.jsonl"

USER_DATA_DIR.mkdir(parents=True, exist_ok=True)
CAPSULE_DIR.mkdir(parents=True, exist_ok=True)


# ── config.json location (unchanged from v1.2.0) ──────────────────────────────

if getattr(sys, "frozen", False):
    _config_dir = USER_DATA_DIR
    _config_dir.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE = _config_dir / "config.json"
else:
    CONFIG_FILE = Path(__file__).parent / "config.json"

CLAUDE_DIR   = Path.home() / ".claude"
HISTORY_FILE = CLAUDE_DIR / "history.jsonl"
PROJECTS_DIR = CLAUDE_DIR / "projects"

CODEX_DIR    = Path.home() / ".codex"
GEMINI_DIR   = Path.home() / ".gemini"
OPENCODE_DIR = Path.home() / ".opencode"

DEFAULT_GOALS = {
    "tokens": 1_000_000,
    "focus_min": 120,
    "tool_calls": 50,
}

_TRACKED_FIELDS = ("tokens", "focus_min", "tool_calls", "lang", "enabled_agents")


@dataclass
class Goals:
    tokens: int = 1_000_000
    focus_min: int = 120
    tool_calls: int = 50
    lang: str = "en"
    enabled_agents: list = field(default_factory=lambda: ["claude_code"])


def load_config() -> Goals:
    goals = Goals()
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text())
            goals = Goals(
                tokens=int(data.get("tokens", DEFAULT_GOALS["tokens"])),
                focus_min=int(data.get("focus_min", DEFAULT_GOALS["focus_min"])),
                tool_calls=int(data.get("tool_calls", DEFAULT_GOALS["tool_calls"])),
                lang=str(data.get("lang", "en")),
                enabled_agents=list(data.get("enabled_agents", ["claude_code"])),
            )
        except (json.JSONDecodeError, KeyError, ValueError):
            pass
    # First-launch bootstrap of settings_history. Cheap stat() check after
    # the file exists. Defensive: a write failure must not break load_config.
    try:
        _ensure_bootstrap(goals)
    except OSError:
        pass
    return goals


# ── v1.3.0 settings_history.jsonl ─────────────────────────────────────────────
#
# Append-only log of every config change. Schema, one JSON line per event:
#   {"ts": "2026-04-15T10:30:00+08:00", "field": "tokens", "old": 1000000, "new": 1500000}
#   {"ts": "2026-04-30T09:00:00+08:00", "field": "_bootstrap", "new": {full snapshot}}
#
# Read by capsule.py's effective_settings_at(timestamp) — capsules generated
# weeks after the period end can still freeze the settings as they were at
# period end, not at snapshot time. Without this, the era-artifact promise
# breaks (Codex CRITICAL finding from /plan-eng-review).
#
# Append + flush is sufficient for atomicity: partial trailing lines are
# tolerated by readers (json.loads skips malformed lines, same pattern as
# agent_providers._read_history_sessions).


def _now_local_iso() -> str:
    """Current time as ISO 8601 with local tz offset."""
    tz = datetime.now().astimezone().tzinfo
    return datetime.now(tz=tz).isoformat(timespec="seconds")


def _append_history_event(event: dict) -> None:
    """Append one JSON line to settings_history.jsonl, flushed to disk."""
    line = json.dumps(event, ensure_ascii=False) + "\n"
    with open(SETTINGS_HISTORY_FILE, "a", encoding="utf-8") as f:
        f.write(line)
        f.flush()
        try:
            os.fsync(f.fileno())
        except OSError:
            # fsync can fail on some filesystems (e.g. /tmp on macOS in some
            # configs); the write + flush already pushed to OS buffers.
            pass


def _ensure_bootstrap(goals: Goals) -> None:
    """
    On first launch of v1.3.0 (file doesn't exist), write a single synthesis
    entry capturing the current Goals as the baseline. Subsequent diffs work
    forward from this baseline.
    """
    if SETTINGS_HISTORY_FILE.exists():
        return
    _append_history_event({
        "ts": _now_local_iso(),
        "field": "_bootstrap",
        "new": asdict(goals),
    })


def _diff_goals(prev: Goals, new: Goals) -> list[dict]:
    """Per-field change events for fields that actually differ. Empty list = no-op."""
    events: list[dict] = []
    ts = _now_local_iso()
    for fname in _TRACKED_FIELDS:
        old_val = getattr(prev, fname)
        new_val = getattr(new, fname)
        if old_val != new_val:
            events.append({
                "ts": ts,
                "field": fname,
                "old": old_val,
                "new": new_val,
            })
    return events


def _atomic_write_json(path: Path, payload: dict) -> None:
    """Write payload atomically: tmp file + os.replace."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def save_config(goals: Goals) -> None:
    """
    Atomically overwrite config.json AND append change events to
    settings_history.jsonl. load_config() already handled bootstrap; this
    just diffs prev → new and logs each changed field.
    """
    prev = load_config()
    for event in _diff_goals(prev, goals):
        _append_history_event(event)
    _atomic_write_json(CONFIG_FILE, asdict(goals))
