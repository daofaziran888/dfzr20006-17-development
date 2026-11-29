"""演练占用清单 API 端点测试：走 HTTP 层验证字段与状态码。"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "backend"))

from app.main import app
from app.store import store

client = TestClient(app)

MORNING = "2026-12-20 上午"
MINE_A = 1
MINE_B = 2


@pytest.fixture(autouse=True)
def _fresh_store():
    import app.seed
    importlib.reload(app.seed)
    store._tables = {name: [dict(row) for row in rows]
                     for name, rows in app.seed.SEED_ROWS.items()}
    store.reset_aux()
    yield


def _make_confirmed_list() -> int:
    created = client.post("/api/drill-occupancy/lists", json={
        "emergency_plan_id": 4, "subjects": ["通信联络", "撤离"], "mine_ids": [MINE_A, MINE_B],
    })
    assert created.status_code == 200
    body = created.json()
    assert body["ok"] is True
    list_id = body["entry"]["id"]
    confirmed = client.post(f"/api/drill-occupancy/lists/{list_id}/confirm", json={})
    assert confirmed.json()["ok"] is True
    return list_id


class TestListEndpoints:
    def test_create_and_confirm(self):
        created = client.post("/api/drill-occupancy/lists", json={
            "emergency_plan_id": 4, "subjects": ["通信联络", "撤离"],
        }).json()
        assert created["ok"] is True
        list_id = created["entry"]["id"]
        sessions = client.get(f"/api/drill-occupancy/lists/{list_id}/sessions").json()
        assert sessions["total"] == 0

        confirmed = client.post(f"/api/drill-occupancy/lists/{list_id}/confirm", json={}).json()
        assert confirmed["ok"] is True
        sessions = client.get(f"/api/drill-occupancy/lists/{list_id}/sessions").json()
        assert sessions["total"] >= 3

    def test_unknown_plan_rejected(self):
        body = client.post("/api/drill-occupancy/lists", json={"emergency_plan_id": 999}).json()
        assert body["ok"] is False

    def test_status_endpoint(self):
        list_id = _make_confirmed_list()
        status = client.get(f"/api/drill-occupancy/lists/{list_id}/status").json()
        assert status["ok"] is True
        assert status["entry"]["id"] == list_id
        assert "sessions" in status and "continuation" in status


class TestScheduleEndpoints:
    def test_schedule_partial_and_conflict(self):
        list_id = _make_confirmed_list()
        body = client.post(f"/api/drill-occupancy/lists/{list_id}/schedule", json={
            "requests": [
                {"mine_id": MINE_A, "subject": "通信联络", "slot": MORNING},
                {"mine_id": MINE_A, "subject": "撤离", "slot": MORNING},
                {"mine_id": MINE_B, "subject": "通信联络", "slot": MORNING},
            ]
        }).json()
        assert body["ok"] is True
        detail = body["detail"]
        assert detail["partial"] is True
        codes = {item["subject"]: item["code"] for item in detail["results"] if item["mine_id"] == MINE_A}
        assert codes["通信联络"] == "GRANTED"
        assert codes["撤离"] == "SLOT_CONFLICT"
        conflicts = client.get(f"/api/drill-occupancy/lists/{list_id}/conflicts").json()
        assert conflicts["total"] == 0

    def test_resume_keeps_started_receipts(self):
        list_id = _make_confirmed_list()
        client.post(f"/api/drill-occupancy/lists/{list_id}/schedule", json={
            "requests": [
                {"mine_id": MINE_A, "subject": "通信联络", "slot": MORNING},
                {"mine_id": MINE_A, "subject": "撤离", "slot": MORNING},
            ]
        })
        shared_id = client.get(
            f"/api/drill-occupancy/lists/{list_id}/sessions?subject=通信联络").json()["items"][0]["id"]
        client.post(f"/api/drill-occupancy/sessions/{shared_id}/start", json={"mine_ids": [MINE_A]})
        before = [r for r in client.get(f"/api/drill-occupancy/lists/{list_id}/receipts").json()["items"]
                  if r["status"] == "已开演"]
        assert before

        resumed = client.post(f"/api/drill-occupancy/lists/{list_id}/resume", json={}).json()
        assert resumed["ok"] is True
        assert resumed["detail"]["lost_started_receipts"] == []
        after = [r for r in client.get(f"/api/drill-occupancy/lists/{list_id}/receipts").json()["items"]
                 if r["status"] == "已开演"]
        assert [r["id"] for r in after] == [r["id"] for r in before]


class TestConsumeEndpoints:
    def test_consume_shared_then_attendance_per_mine_and_training(self):
        list_id = _make_confirmed_list()
        client.post(f"/api/drill-occupancy/lists/{list_id}/schedule", json={
            "requests": [
                {"mine_id": MINE_A, "subject": "通信联络", "slot": MORNING},
                {"mine_id": MINE_B, "subject": "通信联络", "slot": MORNING},
            ]
        })
        # 乙名册未确认，批排被拒；确认后再加入同一场
        shared_id = client.get(
            f"/api/drill-occupancy/lists/{list_id}/sessions?subject=通信联络").json()["items"][0]["id"]
        assert client.post(f"/api/drill-occupancy/rosters/2/confirm", json={}).json()["ok"] is True
        joined = client.post(f"/api/drill-occupancy/sessions/{shared_id}/join",
                             json={"mine_id": MINE_B}).json()
        assert joined["ok"] is True

        a = client.post("/api/drill-occupancy/records/consume", json={
            "session_id": shared_id, "mine_id": MINE_A,
            "present": ["张甲", "李甲"], "absent": ["赵甲"],
        }).json()
        b = client.post("/api/drill-occupancy/records/consume", json={
            "session_id": shared_id, "mine_id": MINE_B,
            "present": ["孙乙"], "absent": [],
        }).json()
        assert a["ok"] and b["ok"]

        attendance = client.get(
            f"/api/drill-occupancy/sessions/{shared_id}/attendance").json()
        assert set(attendance["per_mine"]) == {str(MINE_A), str(MINE_B)}
        assert attendance["per_mine"][str(MINE_A)]["absent"] == ["赵甲"]

        todos = client.get("/api/drill-occupancy/training-todos").json()
        assert todos["total"] == 1
        todo = todos["items"][0]
        arranged = client.post(
            f"/api/drill-occupancy/training-todos/{todo['id']}/arrange",
            json={"trainer": "培训员甲", "arranged_for": "2026-12-01"},
        ).json()
        assert arranged["ok"] is True
        assert arranged["entry"]["status"] == "已安排"
