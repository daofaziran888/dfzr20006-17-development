"""演练占用清单领域测试。

覆盖需求中的关键约束：
* 新增清单可多选科目、批量确认，批排只接受预案覆盖的矿山与科目；
* 各矿按必演科目与可用时段领取场次；
* 同矿同时段两类场次（共用通信联络 + 甲矿单独撤离）只能实际参加一项；
* 乙矿名册在第一轮批排后确认，仍能加入同一场联络演练；
* 部分失败可续排，已开演的分矿回执不随重排丢失；
* 共用科目核销后仍按矿核对参演人员；
* 缺席同步安全培训待办，培训员按实际矿与科目安排补训。
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "backend"))

from app.services import drill_occupancy as svc
from app.store import store

MORNING = "2026-12-20 上午"
AFTERNOON = "2026-12-20 下午"
MINE_A = 1  # 西山煤业一号矿
MINE_B = 2  # 青峰铁矿三号矿


def _reset():
    import app.seed
    importlib.reload(app.seed)
    store._tables = {
        name: [dict(row) for row in rows]
        for name, rows in app.seed.SEED_ROWS.items()
    }
    store.reset_aux()
    return store


def _new_list(subjects=("通信联络", "撤离"), mine_ids=(MINE_A, MINE_B)):
    result = svc.create_occupancy_list({
        "emergency_plan_id": 4, "subjects": list(subjects), "mine_ids": list(mine_ids),
    })
    assert result["ok"], result
    return result["entry"]["id"]


def _first_round(list_id: int):
    """第一轮：甲同时申请共用联络与单独撤离；乙尚未确认名册。"""
    return svc.schedule_occupancy_list(list_id, [
        {"mine_id": MINE_A, "subject": "通信联络", "slot": MORNING},
        {"mine_id": MINE_A, "subject": "撤离", "slot": MORNING},
        {"mine_id": MINE_B, "subject": "通信联络", "slot": MORNING},
    ])


class TestOccupancyList:
    def test_create_accepts_multiple_subjects_and_filters_coverage(self):
        _reset()
        result = svc.create_occupancy_list({
            "emergency_plan_id": 4,
            "subjects": ["通信联络", "撤离", "未立项科目"],
            "mine_ids": [MINE_A, MINE_B, 3],
        })
        assert result["ok"] is True
        entry = result["entry"]
        assert entry["subjects"] == ["通信联络", "撤离"]
        assert entry["mine_ids"] == [MINE_A, MINE_B]
        assert result["rejected_subjects"] == ["未立项科目"]
        assert result["rejected_mines"] == [3]
        assert entry["status"] == "草稿"

    def test_confirm_requires_confirmed_plan(self):
        _reset()
        store.find("emergency_plan", 4)["status"] = "待确认"
        result = svc.create_occupancy_list({"emergency_plan_id": 4, "subjects": ["撤离"]})
        assert result["ok"] is False
        assert "尚未确认" in result["message"]

    def test_batch_confirm_creates_shared_and_separate_sessions(self):
        _reset()
        list_id = _new_list()
        result = svc.confirm_occupancy_list(list_id)
        assert result["ok"] is True
        assert set(result["confirmed_subjects"]) == {"通信联络", "撤离"}

        sessions = svc.list_sessions(list_id)["items"]
        shared = [s for s in sessions if s["subject"] == "通信联络"]
        separate = [s for s in sessions if s["subject"] == "撤离"]
        # 共用科目：两矿共同时段各生成一场共用场次
        assert len(shared) == 1
        assert shared[0]["kind"] == "共用"
        assert shared[0]["mine_ids"] == [MINE_A, MINE_B]
        # 单独科目：只有甲矿把它列为必演科目，按时段各生成一场
        assert all(s["kind"] == "单独" for s in separate)
        assert {s["mine_ids"][0] for s in separate} == {MINE_A}
        assert {s["slot"] for s in separate} == {MORNING, AFTERNOON}

    def test_batch_confirm_partial_subject_rejection(self):
        _reset()
        list_id = _new_list(subjects=("通信联络",))
        store.find("emergency_plan", 4)["演练科目"] = ["通信联络"]  # 撤离被移出覆盖范围
        result = svc.confirm_occupancy_list(list_id, ["通信联络", "撤离"])
        assert result["ok"] is True
        outcomes = {item["subject"]: item for item in result["results"]}
        assert outcomes["通信联络"]["ok"] is True
        assert outcomes["撤离"]["ok"] is False
        assert outcomes["撤离"]["code"] in {"SUBJECT_NOT_IN_LIST", "SUBJECT_NOT_COVERED"}


class TestScheduleAndConflict:
    def test_uncovered_mine_and_subject_rejected(self):
        _reset()
        list_id = _new_list()
        svc.confirm_occupancy_list(list_id)
        store.find("emergency_plan", 4)["覆盖矿山"] = [MINE_A]
        result = svc.schedule_occupancy_list(list_id, [
            {"mine_id": MINE_B, "subject": "通信联络", "slot": MORNING},
        ])
        assert result["results"][0]["code"] == "MINE_NOT_COVERED"

        store.find("emergency_plan", 4)["覆盖矿山"] = [MINE_A, MINE_B]
        store.find("emergency_plan", 4)["演练科目"] = ["撤离"]
        result = svc.schedule_occupancy_list(list_id, [
            {"mine_id": MINE_A, "subject": "通信联络", "slot": MORNING},
        ])
        assert result["results"][0]["code"] == "SUBJECT_NOT_COVERED"

    def test_schedule_partial_failure_and_unscheduled_list(self):
        _reset()
        list_id = _new_list()
        svc.confirm_occupancy_list(list_id)
        result = _first_round(list_id)
        assert result["partial"] is True
        assert result["batch_round"] == 1
        codes = {(item["mine_id"], item["subject"]): item["code"] for item in result["results"]}
        assert codes[(MINE_A, "通信联络")] == "GRANTED"
        assert codes[(MINE_A, "撤离")] == "SLOT_CONFLICT"
        assert codes[(MINE_B, "通信联络")] == "ROSTER_PENDING"
        # 未安排科目可供续排
        assert (MINE_A, "撤离") in result["unscheduled"]
        assert (MINE_B, "通信联络") in result["unscheduled"]

    def test_same_slot_same_mine_only_one_even_if_shared(self):
        _reset()
        list_id = _new_list()
        svc.confirm_occupancy_list(list_id)
        _first_round(list_id)
        receipts = svc.list_receipts(list_id, mine_id=MINE_A)["items"]
        active = [r for r in receipts if r["slot"] == MORNING]
        assert len(active) == 1
        assert active[0]["subject"] == "通信联络"
        assert svc.list_conflicts(list_id)["total"] == 0

    def test_mandatory_subject_required(self):
        _reset()
        list_id = _new_list()
        svc.confirm_occupancy_list(list_id)
        result = svc.schedule_occupancy_list(list_id, [
            {"mine_id": MINE_B, "subject": "撤离", "slot": MORNING},
        ])
        assert result["results"][0]["code"] == "NOT_MANDATORY"


class TestRosterLateConfirmationAndJoin:
    def test_mine_b_roster_pending_blocks_then_joins_shared_session(self):
        _reset()
        list_id = _new_list()
        svc.confirm_occupancy_list(list_id)
        first = _first_round(list_id)
        assert first["results"][2]["code"] == "ROSTER_PENDING"

        # 乙名册在甲已接批次之后确认
        assert svc.get_occupancy_list(list_id)["batch_round"] == 1
        assert svc.confirm_roster(2)["ok"] is True

        shared_id = svc.list_sessions(list_id, subject="通信联络")["items"][0]["id"]
        joined = svc.join_session(shared_id, MINE_B)
        assert joined["ok"] is True
        assert joined["receipt"]["session_id"] == shared_id
        assert joined["receipt"]["slot"] == MORNING
        assert joined["receipt"]["round"] == 1  # 仍归入甲已接批次所在的清单

        # 乙也在同矿同时段只有这一场，重复加入不重复占位
        again = svc.join_session(shared_id, MINE_B)
        assert again["duplicate"] is True
        assert len(svc.list_receipts(list_id, mine_id=MINE_B)["items"]) == 1

    def test_join_before_roster_confirmed_rejected(self):
        _reset()
        list_id = _new_list()
        svc.confirm_occupancy_list(list_id)
        _first_round(list_id)
        shared_id = svc.list_sessions(list_id, subject="通信联络")["items"][0]["id"]
        result = svc.join_session(shared_id, MINE_B)
        assert result["ok"] is False
        assert result["code"] == "ROSTER_PENDING"


class TestResumePreservesStartedReceipts:
    def test_resume_after_partial_failure_keeps_started_receipts(self):
        _reset()
        list_id = _new_list()
        svc.confirm_occupancy_list(list_id)
        _first_round(list_id)
        svc.confirm_roster(2)
        shared_id = svc.list_sessions(list_id, subject="通信联络")["items"][0]["id"]
        svc.join_session(shared_id, MINE_B)

        # 甲矿联络场次先开演
        start = svc.start_session(shared_id, [MINE_A])
        assert start["ok"] is True
        started_before = svc._started_receipt_ids(list_id)
        assert started_before

        result = svc.resume_occupancy_list(list_id)
        assert result["ok"] is True
        assert result["lost_started_receipts"] == []
        assert result["changed_started_receipts"] == []
        assert set(result["preserved_started"]) == set(started_before)

        started_after = {r["id"] for r in svc.list_receipts(list_id)["items"]
                         if r["status"] == "已开演"}
        assert started_after == set(started_before)
        # 甲矿撤离续排到了不冲突的下午场，上午的联络回执仍在
        a_receipts = svc.list_receipts(list_id, mine_id=MINE_A)["items"]
        assert any(r["subject"] == "撤离" and r["slot"] == AFTERNOON for r in a_receipts)
        assert any(r["subject"] == "通信联络" and r["status"] == "已开演" for r in a_receipts)

    def test_resume_with_explicit_requests(self):
        _reset()
        list_id = _new_list()
        svc.confirm_occupancy_list(list_id)
        _first_round(list_id)
        result = svc.resume_occupancy_list(list_id, [
            {"mine_id": MINE_A, "subject": "撤离", "slot": AFTERNOON},
        ])
        assert result["ok"] is True
        a = svc.list_receipts(list_id, mine_id=MINE_A)["items"]
        assert {r["subject"] for r in a} == {"通信联络", "撤离"}


class TestConsumeAndAttendance:
    def _prepared(self):
        list_id = _new_list()
        svc.confirm_occupancy_list(list_id)
        _first_round(list_id)
        svc.confirm_roster(2)
        shared_id = svc.list_sessions(list_id, subject="通信联络")["items"][0]["id"]
        svc.join_session(shared_id, MINE_B)
        return list_id, shared_id

    def test_shared_subject_consumed_per_mine(self):
        _reset()
        list_id, shared_id = self._prepared()
        a = svc.consume_session({
            "session_id": shared_id, "mine_id": MINE_A,
            "present": ["张甲", "李甲"], "absent": ["赵甲"], "评估得分": "88",
        })
        b = svc.consume_session({
            "session_id": shared_id, "mine_id": MINE_B,
            "present": ["孙乙", "周乙", "吴乙"], "absent": ["郑乙"], "评估得分": "76",
        })
        assert a["ok"] and b["ok"]

        attendance = svc.session_attendance(shared_id)
        assert attendance["total"] == 2
        assert attendance["per_mine"][MINE_A]["present"] == ["张甲", "李甲"]
        assert attendance["per_mine"][MINE_A]["absent"] == ["赵甲"]
        assert attendance["per_mine"][MINE_B]["present"] == ["孙乙", "周乙", "吴乙"]
        assert attendance["per_mine"][MINE_B]["absent"] == ["郑乙"]
        # 每矿各一条独立演练记录，好分矿核对
        assert attendance["per_mine"][MINE_A]["drill_record_id"] != \
            attendance["per_mine"][MINE_B]["drill_record_id"]

        records = [r for r in store.rows("drill_record")
                   if r.get("occupancy_list_id") == list_id]
        assert len(records) == 2
        assert {r["mine_id"] for r in records} == {MINE_A, MINE_B}
        assert all(r["演练科目"] == "通信联络" for r in records)

    def test_duplicate_consume_rejected(self):
        _reset()
        _, shared_id = self._prepared()
        svc.consume_session({"session_id": shared_id, "mine_id": MINE_A,
                             "present": ["张甲"], "absent": []})
        again = svc.consume_session({"session_id": shared_id, "mine_id": MINE_A,
                                     "present": ["张甲"], "absent": []})
        assert again["ok"] is False
        assert "已核销" in again["message"]

    def test_unknown_participant_rejected(self):
        _reset()
        _, shared_id = self._prepared()
        result = svc.consume_session({"session_id": shared_id, "mine_id": MINE_A,
                                      "present": ["路人甲"], "absent": []})
        assert result["ok"] is False
        assert "名册" in result["message"]

    def test_overlap_present_and_absent_rejected(self):
        _reset()
        _, shared_id = self._prepared()
        result = svc.consume_session({"session_id": shared_id, "mine_id": MINE_A,
                                      "present": ["张甲"], "absent": ["张甲"]})
        assert result["ok"] is False
        assert "重叠" in result["message"]


class TestTrainingTodo:
    def _consume_with_absent(self):
        _reset()
        list_id = _new_list()
        svc.confirm_occupancy_list(list_id)
        _first_round(list_id)
        shared_id = svc.list_sessions(list_id, subject="通信联络")["items"][0]["id"]
        result = svc.consume_session({
            "session_id": shared_id, "mine_id": MINE_A,
            "present": ["张甲", "李甲"], "absent": ["赵甲", "钱甲"],
        })
        assert result["ok"] is True
        return list_id, result["training_todos"][0]

    def test_absent_creates_training_todo(self):
        _, todo = self._consume_with_absent()
        assert todo["mine_id"] == MINE_A
        assert todo["subject"] == "通信联络"
        assert todo["trainees"] == ["赵甲", "钱甲"]
        assert todo["status"] == "待安排"
        assert todo["source"] == "演练缺席"

    def test_trainer_arranges_by_actual_mine_and_subject(self):
        _, todo = self._consume_with_absent()
        wrong_mine = svc.arrange_training(todo["id"], "培训员甲", mine_id=MINE_B)
        assert wrong_mine["ok"] is False
        wrong_subject = svc.arrange_training(todo["id"], "培训员甲", subject="撤离")
        assert wrong_subject["ok"] is False

        done = svc.arrange_training(todo["id"], "培训员甲",
                                    arranged_for="2026-12-01", mine_id=MINE_A,
                                    subject="通信联络")
        assert done["ok"] is True
        assert done["entry"]["status"] == "已安排"
        assert done["entry"]["trainer"] == "培训员甲"
        assert done["entry"]["actual_mine_id"] == MINE_A

        again = svc.arrange_training(todo["id"], "培训员甲")
        assert again["ok"] is False
        assert "已安排" in again["message"]

    def test_no_absent_no_todo(self):
        _reset()
        list_id = _new_list()
        svc.confirm_occupancy_list(list_id)
        _first_round(list_id)
        shared_id = svc.list_sessions(list_id, subject="通信联络")["items"][0]["id"]
        result = svc.consume_session({"session_id": shared_id, "mine_id": MINE_A,
                                      "present": ["张甲"], "absent": []})
        assert result["ok"] is True
        assert result["training_todos"] == []
        assert svc.list_training_todos(mine_id=MINE_A)["total"] == 0


class TestStatusAndIsolation:
    def test_workflow_tables_do_not_add_business_modules(self):
        _reset()
        assert len(store.module_names()) == 18
        _new_list()
        assert len(store.module_names()) == 18

    def test_list_status_progression(self):
        _reset()
        list_id = _new_list()
        svc.confirm_occupancy_list(list_id)
        assert svc.get_occupancy_list(list_id)["status"] == "已确认"
        _first_round(list_id)
        assert svc.get_occupancy_list(list_id)["status"] == "批排中"
        shared_id = svc.list_sessions(list_id, subject="通信联络")["items"][0]["id"]
        svc.start_session(shared_id, [MINE_A])
        svc.consume_session({"session_id": shared_id, "mine_id": MINE_A,
                             "present": ["张甲"], "absent": []})
        assert svc.get_occupancy_list(list_id)["status"] == "部分完成"

    def test_occupancy_status_continuation(self):
        _reset()
        list_id = _new_list()
        svc.confirm_occupancy_list(list_id)
        _first_round(list_id)
        status = svc.occupancy_status(list_id)
        continuation = {(c["mine_id"], c["subject"]): c for c in status["continuation"]}
        # 甲撤离、乙联络都还可续排
        assert (MINE_A, "撤离") in continuation
        assert (MINE_B, "通信联络") in continuation
        # 甲撤离上午候选被共用联络挡住，下午候选可续
        candidates = {c["slot"]: c for c in continuation[(MINE_A, "撤离")]["candidates"]}
        assert candidates[AFTERNOON]["blocked_by"] == ""
        assert candidates[MORNING]["blocked_by"] == "通信联络"
        # 乙名册未确认时不能续排
        assert continuation[(MINE_B, "通信联络")]["roster_status"] == "待确认"
        assert continuation[(MINE_B, "通信联络")]["can_continue"] is False


class TestEndToEndScenario:
    """按需求原文走一遍：甲接批 → 乙确认名册 → 逐条办理重叠场次 → 核销分矿归属。"""

    def test_full_narrative(self):
        _reset()
        list_id = _new_list()
        assert svc.confirm_occupancy_list(list_id)["ok"] is True

        # 第一轮：甲先接下共用联络；甲单独撤离因同矿同时段被挡；乙名册未确认。
        first = _first_round(list_id)
        assert first["batch_round"] == 1
        a_contact = [r for r in svc.list_receipts(list_id, mine_id=MINE_A)["items"]
                     if r["subject"] == "通信联络"]
        assert len(a_contact) == 1 and a_contact[0]["slot"] == MORNING
        rejected = {(i["mine_id"], i["subject"]): i["code"] for i in first["rejected"]}
        assert rejected[(MINE_A, "撤离")] == "SLOT_CONFLICT"
        assert rejected[(MINE_B, "通信联络")] == "ROSTER_PENDING"

        # 乙名册在甲已接批次之后确认，再加入同一场联络演练。
        assert svc.get_occupancy_list(list_id)["batch_round"] == 1
        assert svc.confirm_roster(2)["ok"] is True
        shared_id = svc.list_sessions(list_id, subject="通信联络")["items"][0]["id"]
        assert svc.join_session(shared_id, MINE_B)["ok"] is True
        b_receipt = svc.list_receipts(list_id, mine_id=MINE_B)["items"][0]
        assert b_receipt["session_id"] == shared_id

        # 逐条办理重叠场次：甲撤离上午仍被挡，换下午可续；先开演的联络回执不丢。
        svc.start_session(shared_id, [MINE_A])
        started = svc._started_receipt_ids(list_id)
        blocked = svc.schedule_occupancy_list(list_id, [
            {"mine_id": MINE_A, "subject": "撤离", "slot": MORNING},
        ])
        assert blocked["rejected"][0]["code"] == "SLOT_CONFLICT"
        afternoon = svc.schedule_occupancy_list(list_id, [
            {"mine_id": MINE_A, "subject": "撤离", "slot": AFTERNOON},
        ])
        assert afternoon["granted"], afternoon
        assert svc._started_receipt_ids(list_id) == started

        # 演练记录核对联络、撤离分别归哪一场，谁还能续排。
        svc.consume_session({"session_id": shared_id, "mine_id": MINE_A,
                             "present": ["张甲", "李甲"], "absent": ["赵甲"]})
        svc.consume_session({"session_id": shared_id, "mine_id": MINE_B,
                             "present": ["孙乙"], "absent": []})
        attendance = svc.session_attendance(shared_id)
        assert set(attendance["per_mine"]) == {MINE_A, MINE_B}

        evacuate_receipt = [r for r in svc.list_receipts(list_id, mine_id=MINE_A)["items"]
                            if r["subject"] == "撤离"][0]
        assert evacuate_receipt["session_id"] != shared_id
        assert evacuate_receipt["slot"] == AFTERNOON

        status = svc.occupancy_status(list_id)
        # 乙的联络已核销，不再列入续排；只剩甲撤离尚未核销也不再是“未安排”。
        assert all(not (c["mine_id"] == MINE_B and c["subject"] == "通信联络")
                   for c in status["continuation"])
        # 缺席只生成一条甲的联络补训待办，可按实际矿与科目安排。
        todos = svc.list_training_todos()
        assert todos["total"] == 1
        assert todos["items"][0]["mine_id"] == MINE_A
        assert todos["items"][0]["subject"] == "通信联络"


class TestConcurrentOverlapSubmission:
    """两处同时提交重叠场次：同一矿同一时段只能实际拿到一项。"""

    def test_simultaneous_overlapping_requests_only_one_wins(self):
        import threading

        _reset()
        list_id = _new_list()
        svc.confirm_occupancy_list(list_id)
        shared_id = svc.list_sessions(list_id, subject="通信联络")["items"][0]["id"]
        evacuate_morning = [s for s in svc.list_sessions(list_id, subject="撤离")["items"]
                            if s["slot"] == MORNING][0]["id"]

        barrier = threading.Barrier(2)
        outcomes: dict[str, dict] = {}

        def _shared():
            barrier.wait()
            outcomes["shared"] = svc.schedule_occupancy_list(list_id, [
                {"mine_id": MINE_A, "subject": "通信联络", "slot": MORNING},
            ])["results"][0]

        def _separate():
            barrier.wait()
            outcomes["separate"] = svc.schedule_occupancy_list(list_id, [
                {"mine_id": MINE_A, "subject": "撤离", "slot": MORNING},
            ])["results"][0]

        threads = [threading.Thread(target=_shared), threading.Thread(target=_separate)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        granted = [name for name, item in outcomes.items() if item["ok"]]
        rejected = [name for name, item in outcomes.items() if not item["ok"]]
        assert len(granted) == 1, outcomes
        assert len(rejected) == 1, outcomes
        assert outcomes[rejected[0]]["code"] == "SLOT_CONFLICT"

        active = [r for r in svc.list_receipts(list_id, mine_id=MINE_A)["items"]
                  if r["slot"] == MORNING]
        assert len(active) == 1
        assert active[0]["session_id"] in {shared_id, evacuate_morning}
