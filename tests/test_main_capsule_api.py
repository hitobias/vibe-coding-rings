"""
Smoke tests for the v1.3.0 capsule API endpoints in main.py.

Uses FastAPI's TestClient. Patches CAPSULE_DIR + SETTINGS_HISTORY_FILE to
a tmp dir so the test doesn't touch real user data.
"""
from __future__ import annotations

import json
from datetime import datetime
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import capsule
import config
import data_collector
from agent_providers import AgentProvider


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
    yield {"capsule": capsule_dir, "history": history_file}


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
def client(isolated_paths):
    fakes = {
        "claude_code": FakeProvider(),
        "codex": FakeProvider(),
        "gemini": FakeProvider(),
        "opencode": FakeProvider(),
    }
    with patch.object(data_collector, "_PROVIDERS", fakes):
        from main import app
        with TestClient(app) as c:
            yield c, fakes


def test_get_current_capsule_returns_live_view(client):
    c, _fakes = client
    r = c.get("/api/capsule/current")
    assert r.status_code == 200
    data = r.json()
    assert data["period"]["is_locked"] is False
    assert "totals" in data
    assert "personal_records" in data


def test_get_capsule_by_id_404_for_unmade_past_period(client):
    c, _ = client
    r = c.get("/api/capsule/2020-01")
    assert r.status_code == 404
    detail = r.json()["detail"]
    assert detail["action"] == "generate"
    assert detail["period_id"] == "2020-01"


def test_get_capsule_invalid_period_id_400(client):
    c, _ = client
    r = c.get("/api/capsule/invalid")
    assert r.status_code == 400


def test_get_capsules_list_includes_current(client):
    c, _ = client
    r = c.get("/api/capsules")
    assert r.status_code == 200
    data = r.json()
    assert "current" in data
    assert "snapshots" in data
    assert isinstance(data["snapshots"], list)


def test_post_generate_then_get_archived(client, isolated_paths):
    c, _ = client
    # Pick a period guaranteed in the past
    pid = "2020-01"

    r = c.post(f"/api/capsule/{pid}")
    assert r.status_code == 200
    snap = r.json()
    assert snap["period"]["id"] == pid
    assert snap["period"]["is_locked"] is True

    # Now GET should return the saved snapshot (200, not 404)
    r2 = c.get(f"/api/capsule/{pid}")
    assert r2.status_code == 200
    assert r2.json()["period"]["id"] == pid


def test_post_generate_current_month_400(client):
    c, _ = client
    current_pid = capsule.current_period_id()
    r = c.post(f"/api/capsule/{current_pid}")
    assert r.status_code == 400


def test_patch_note_on_archived_capsule(client, isolated_paths):
    c, _ = client
    pid = "2020-01"
    c.post(f"/api/capsule/{pid}")  # generate first

    r = c.patch(
        f"/api/capsule/{pid}/note",
        json={"text": "the month I broke through"},
    )
    assert r.status_code == 200
    assert r.json()["user_note"]["text"] == "the month I broke through"


def test_patch_note_on_missing_404(client):
    c, _ = client
    r = c.patch(
        "/api/capsule/2020-01/note",
        json={"text": "anything"},
    )
    assert r.status_code == 404


def test_patch_note_on_current_400(client):
    c, _ = client
    r = c.patch(
        f"/api/capsule/{capsule.current_period_id()}/note",
        json={"text": "x"},
    )
    assert r.status_code == 400


def test_anniversaries_endpoint(client, isolated_paths):
    """Generate one snapshot and check anniversaries returns it."""
    c, _ = client

    # Generate a snapshot one month before current_period_id
    current = capsule.current_period_id()
    prev = capsule.prev_period_id(current)
    c.post(f"/api/capsule/{prev}")

    r = c.get("/api/anniversaries")
    assert r.status_code == 200
    matches = r.json()["matches"]
    assert any(m["period_id"] == prev for m in matches)


def test_existing_endpoints_still_work(client):
    """The v1.2.0 endpoints (/api/today, /api/history, /api/goals, /api/agents)
    must continue to function — Living Wrapped is additive only."""
    c, _ = client
    assert c.get("/api/today").status_code == 200
    assert c.get("/api/history").status_code == 200
    assert c.get("/api/goals").status_code == 200
    assert c.get("/api/agents").status_code == 200
    assert c.get("/api/hourly?metric=tokens").status_code == 200
