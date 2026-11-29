"""演练占用清单领域服务。

把“已审核应急预案 → 批排演练科目 → 各矿领取场次 → 演练记录核销 → 安全培训补训”
串成一条可追溯的数据流。核心约束：

* 批排只接受当前预案覆盖的矿山与科目；
* 同一矿同一时段最多实际参加一个场次，共用科目也不例外；
* 批排允许部分失败，未安排科目可以续排；
* 分矿回执只在领取/开演/核销时追加，续排不删除，已开演回执不会丢；
* 共用科目按矿分别核销、分别核对参演人员；
* 缺席人员同步生成安全培训待办，培训员按实际矿与科目安排补训。

数据放在 store 的辅助命名空间里（``store.aux``），不计入 18 个业务模块。
"""
from __future__ import annotations

import threading
from datetime import datetime
from typing import Any

from app.store import store

# 共用科目：多矿同上一场，但每个矿仍单独领取、单独核销、单独核对人员。
SHARED_SUBJECTS = {"通信联络"}

LIST_DRAFT = "草稿"
LIST_CONFIRMED = "已确认"
LIST_SCHEDULING = "批排中"
LIST_PARTIAL = "部分完成"
LIST_DONE = "已完成"
LIST_WITHDRAWN = "已撤回"

SESSION_PENDING = "待领取"
SESSION_CLAIMED = "已领取"
SESSION_STARTED = "已开演"
SESSION_PARTIAL = "部分核销"
SESSION_CONSUMED = "已核销"
SESSION_CANCELLED = "已取消"

RECEIPT_CLAIMED = "已领取"
RECEIPT_STARTED = "已开演"
RECEIPT_PRESENT = "已参演"
RECEIPT_ABSENT = "缺席"
RECEIPT_RELEASED = "已释放"

ACTIVE_RECEIPT_STATUSES = {
    RECEIPT_CLAIMED, RECEIPT_STARTED, RECEIPT_PRESENT, RECEIPT_ABSENT,
}
CONSUMED_RECEIPT_STATUSES = {RECEIPT_PRESENT, RECEIPT_ABSENT}

TODO_PENDING = "待安排"
TODO_ARRANGED = "已安排"

# 所有写操作串行化：两个入口同时提交重叠场次时，先到者占住 (矿山, 时段)，
# 后到者拿到 SLOT_CONFLICT，保证“同一个班实际只参加一项”。
_LOCK = threading.RLock()


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

def _now() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _next_id(rows: list[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


def _find_aux(name: str, entry_id: int) -> dict[str, Any] | None:
    for row in store.aux(name):
        if int(row.get("id", 0)) == int(entry_id):
            return row
    return None


def _str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    return [str(item) for item in value]


def _mine(mine_id: int) -> dict[str, Any] | None:
    return store.find("mine_register", int(mine_id))


def _mine_name(mine_id: int) -> str:
    mine = _mine(mine_id)
    return str(mine.get("矿山名称")) if mine else f"矿山{mine_id}"


def _date_of(slot: str) -> str:
    text = str(slot or "").strip()
    return text.split()[0] if text else ""


def _plan(plan_id: int) -> dict[str, Any] | None:
    return store.find("emergency_plan", int(plan_id))


def plan_coverage(plan_id: int) -> dict[str, Any]:
    """读取预案覆盖范围：矿山集合与演练科目集合。"""
    plan = _plan(plan_id)
    if plan is None:
        return {"ok": False, "message": f"应急预案 {plan_id} 不存在",
                "plan": None, "mine_ids": [], "subjects": []}
    mine_ids = [int(item) for item in _str_list(plan.get("覆盖矿山"))]
    if not mine_ids and plan.get("mine_id") is not None:
        mine_ids = [int(plan["mine_id"])]
    subjects = _str_list(plan.get("演练科目"))
    if not subjects:
        # 预案没有显式列科目时，按覆盖矿山的必演科目合并，避免旧预案无法批排。
        for mine_id in mine_ids:
            mine = _mine(mine_id)
            if mine is None:
                continue
            for subject in _str_list(mine.get("必演科目")):
                if subject not in subjects:
                    subjects.append(subject)
    return {
        "ok": True,
        "message": "",
        "plan": plan,
        "mine_ids": mine_ids,
        "subjects": subjects,
        "confirmed": plan.get("status") == "已确认",
    }


def _roster_for_mine(mine_id: int) -> dict[str, Any] | None:
    for row in store.aux("drill_roster"):
        if int(row.get("mine_id", 0)) == int(mine_id):
            return row
    return None


def _session(session_id: int) -> dict[str, Any] | None:
    return _find_aux("drill_session", session_id)


def _sessions(list_id: int | None = None) -> list[dict[str, Any]]:
    rows = store.aux("drill_session")
    if list_id is None:
        return rows
    return [row for row in rows if int(row.get("occupancy_list_id", 0)) == int(list_id)]


def _receipts(list_id: int | None = None) -> list[dict[str, Any]]:
    rows = store.aux("drill_receipt")
    if list_id is None:
        return rows
    return [row for row in rows if int(row.get("occupancy_list_id", 0)) == int(list_id)]


def _active_receipt(session_id: int, mine_id: int) -> dict[str, Any] | None:
    for row in store.aux("drill_receipt"):
        if (int(row.get("session_id", 0)) == int(session_id)
                and int(row.get("mine_id", 0)) == int(mine_id)
                and row.get("status") in ACTIVE_RECEIPT_STATUSES):
            return row
    return None


def _slot_conflict(mine_id: int, slot: str, session_id: int) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """同一矿同一时段已有生效场次时返回（冲突回执, 胜出场次）。"""
    for row in store.aux("drill_receipt"):
        if (int(row.get("mine_id", 0)) == int(mine_id)
                and str(row.get("slot", "")) == str(slot)
                and int(row.get("session_id", 0)) != int(session_id)
                and row.get("status") in ACTIVE_RECEIPT_STATUSES):
            return row, _session(int(row.get("session_id", 0)))
    return None, None


# ---------------------------------------------------------------------------
# 演练占用清单
# ---------------------------------------------------------------------------

def list_occupancy_lists() -> dict[str, Any]:
    rows = sorted(store.aux("drill_occupancy_list"), key=lambda row: int(row.get("id", 0)))
    return {"ok": True, "items": [dict(row) for row in rows], "total": len(rows)}


def get_occupancy_list(list_id: int) -> dict[str, Any] | None:
    row = _find_aux("drill_occupancy_list", list_id)
    return dict(row) if row else None


def create_occupancy_list(payload: dict[str, Any]) -> dict[str, Any]:
    """新增演练占用清单：可多选科目，只保留当前预案覆盖的部分。"""
    with _LOCK:
        plan_id = payload.get("emergency_plan_id", payload.get("plan_id"))
        if plan_id is None:
            return {"ok": False, "message": "缺少 emergency_plan_id"}
        coverage = plan_coverage(int(plan_id))
        if not coverage["ok"]:
            return {"ok": False, "message": coverage["message"]}
        if not coverage["confirmed"]:
            return {"ok": False, "message": "应急预案尚未确认，不能新增演练占用清单"}

        requested_subjects = _str_list(payload.get("subjects")) or list(coverage["subjects"])
        requested_mines = [int(m) for m in _str_list(payload.get("mine_ids"))] or list(coverage["mine_ids"])

        accepted_subjects = [s for s in requested_subjects if s in coverage["subjects"]]
        rejected_subjects = [s for s in requested_subjects if s not in coverage["subjects"]]
        accepted_mines = [m for m in requested_mines if m in coverage["mine_ids"]]
        rejected_mines = [m for m in requested_mines if m not in coverage["mine_ids"]]

        if not accepted_subjects:
            return {"ok": False,
                    "message": "所选科目均不在当前预案覆盖范围内：" + "、".join(rejected_subjects),
                    "rejected_subjects": rejected_subjects}
        if not accepted_mines:
            return {"ok": False,
                    "message": "所选矿山均不在当前预案覆盖范围内",
                    "rejected_mines": rejected_mines}

        rows = store.aux("drill_occupancy_list")
        new_id = _next_id(rows)
        entry = {
            "id": new_id,
            "清单编号": f"OCCU-{new_id:04d}",
            "emergency_plan_id": int(plan_id),
            "mine_ids": accepted_mines,
            "subjects": accepted_subjects,
            "confirmed_subjects": [],
            "status": LIST_DRAFT,
            "batch_round": 0,
            "created_at": _now(),
            "remark": str(payload.get("remark") or ""),
        }
        rows.append(entry)
        return {
            "ok": True,
            "message": f"已新增演练占用清单 {entry['清单编号']}，可多选科目后批量确认",
            "entry": dict(entry),
            "accepted_subjects": accepted_subjects,
            "rejected_subjects": rejected_subjects,
            "rejected_mines": rejected_mines,
        }


def confirm_occupancy_list(list_id: int, subjects: list[str] | None = None) -> dict[str, Any]:
    """批量确认科目：为每个科目生成可领取场次。

    某个科目不在预案范围时只拒绝该科目，其余科目继续确认，返回逐项结果。
    """
    with _LOCK:
        row = _find_aux("drill_occupancy_list", list_id)
        if row is None:
            return {"ok": False, "message": f"演练占用清单 {list_id} 不存在"}
        if row.get("status") != LIST_DRAFT:
            return {"ok": False, "message": f"清单当前状态为 {row.get('status')}，不能重复批量确认",
                    "entry": dict(row)}

        coverage = plan_coverage(int(row.get("emergency_plan_id", 0)))
        if not coverage["ok"] or not coverage["confirmed"]:
            return {"ok": False, "message": "当前预案不存在或已不是已确认状态，不能批排"}

        selected = _str_list(subjects) or _str_list(row.get("subjects"))
        results: list[dict[str, Any]] = []
        confirmed_subjects: list[str] = []
        for subject in selected:
            if subject not in _str_list(row.get("subjects")):
                results.append({"subject": subject, "ok": False,
                                "code": "SUBJECT_NOT_IN_LIST",
                                "message": "科目不在演练占用清单内"})
                continue
            if subject not in coverage["subjects"]:
                results.append({"subject": subject, "ok": False,
                                "code": "SUBJECT_NOT_COVERED",
                                "message": "科目不在当前预案覆盖范围内"})
                continue
            created = _build_sessions(row, subject, coverage)
            if not created:
                results.append({"subject": subject, "ok": False,
                                "code": "NO_ELIGIBLE_MINE_OR_SLOT",
                                "message": "没有可生成的场次：矿山未设该必演科目，或没有共同可用时段"})
                continue
            confirmed_subjects.append(subject)
            results.append({"subject": subject, "ok": True,
                            "message": f"已生成 {len(created)} 个场次",
                            "session_ids": [int(item["id"]) for item in created],
                            "sessions": [dict(item) for item in created]})

        if not confirmed_subjects:
            return {"ok": False, "message": "批量确认未成功，没有科目生成场次",
                    "results": results, "entry": dict(row)}

        existing = [s for s in _str_list(row.get("confirmed_subjects"))]
        row["confirmed_subjects"] = existing + [s for s in confirmed_subjects if s not in existing]
        if row.get("status") == LIST_DRAFT:
            row["status"] = LIST_CONFIRMED
        rejected = [item for item in results if not item["ok"]]
        return {
            "ok": True,
            "message": (f"已批量确认 {len(confirmed_subjects)} 个科目"
                        + (f"，{len(rejected)} 个科目未通过" if rejected else "")),
            "entry": dict(row),
            "results": results,
            "confirmed_subjects": confirmed_subjects,
        }


def _build_sessions(list_row: dict[str, Any],
                    subject: str,
                    coverage: dict[str, Any]) -> list[dict[str, Any]]:
    """按“本矿必演科目 + 可用时段”生成场次，共用科目取两矿共同时段。"""
    eligible: list[dict[str, Any]] = []
    for mine_id in _str_list(list_row.get("mine_ids")):
        mine = _mine(int(mine_id))
        if mine is None:
            continue
        if subject not in _str_list(mine.get("必演科目")):
            continue
        eligible.append(mine)

    if not eligible:
        return []

    rows = store.aux("drill_session")
    created: list[dict[str, Any]] = []

    def _ensure(slot: str, mine_ids: list[int], kind: str) -> None:
        for existing in rows:
            if (int(existing.get("occupancy_list_id", 0)) == int(list_row["id"])
                    and existing.get("subject") == subject
                    and existing.get("slot") == slot
                    and sorted(int(m) for m in _str_list(existing.get("mine_ids"))) == sorted(mine_ids)):
                return
        entry = {
            "id": _next_id(rows),
            "occupancy_list_id": int(list_row["id"]),
            "emergency_plan_id": int(list_row.get("emergency_plan_id", 0)),
            "subject": subject,
            "slot": slot,
            "kind": kind,
            "mine_ids": mine_ids,
            "status": SESSION_PENDING,
            "created_round": int(list_row.get("batch_round", 0)),
            "created_at": _now(),
        }
        rows.append(entry)
        created.append(entry)

    if subject in SHARED_SUBJECTS and len(eligible) >= 2:
        slot_sets = [set(_str_list(mine.get("可用时段"))) for mine in eligible]
        common = set.intersection(*slot_sets) if slot_sets else set()
        for slot in sorted(common):
            _ensure(slot, [int(mine["id"]) for mine in eligible], "共用")
    else:
        for mine in eligible:
            for slot in _str_list(mine.get("可用时段")):
                _ensure(slot, [int(mine["id"])], "单独")
    return created


# ---------------------------------------------------------------------------
# 批排 / 领取场次
# ---------------------------------------------------------------------------

def _candidate_session(list_id: int, subject: str, slot: str | None,
                       mine_id: int) -> dict[str, Any] | None:
    for row in _sessions(list_id):
        if row.get("subject") != subject:
            continue
        if row.get("status") in (SESSION_CONSUMED, SESSION_CANCELLED):
            continue
        if int(mine_id) not in [int(m) for m in _str_list(row.get("mine_ids"))]:
            continue
        if slot and str(row.get("slot")) != str(slot):
            continue
        return row
    return None


def _claim(list_row: dict[str, Any], request: dict[str, Any],
           round_no: int) -> dict[str, Any]:
    mine_id = int(request.get("mine_id"))
    subject = str(request.get("subject") or "")
    slot = request.get("slot")
    base = {"mine_id": mine_id, "mine_name": _mine_name(mine_id),
            "subject": subject, "slot": slot}

    coverage = plan_coverage(int(list_row.get("emergency_plan_id", 0)))
    if not coverage["ok"]:
        return {**base, "ok": False, "code": "PLAN_NOT_FOUND", "message": coverage["message"]}
    if not coverage["confirmed"]:
        return {**base, "ok": False, "code": "PLAN_NOT_CONFIRMED",
                "message": "当前预案不是已确认状态，批排被拒绝"}
    if mine_id not in coverage["mine_ids"]:
        return {**base, "ok": False, "code": "MINE_NOT_COVERED",
                "message": f"{_mine_name(mine_id)} 不在当前预案覆盖的矿山内"}
    if subject not in coverage["subjects"]:
        return {**base, "ok": False, "code": "SUBJECT_NOT_COVERED",
                "message": f"科目「{subject}」不在当前预案覆盖范围内"}
    if subject not in _str_list(list_row.get("subjects")):
        return {**base, "ok": False, "code": "SUBJECT_NOT_IN_LIST",
                "message": f"科目「{subject}」不在该演练占用清单内"}
    if mine_id not in [int(m) for m in _str_list(list_row.get("mine_ids"))]:
        return {**base, "ok": False, "code": "MINE_NOT_IN_LIST",
                "message": f"{_mine_name(mine_id)} 不在该演练占用清单的参演矿山内"}

    mine = _mine(mine_id)
    if mine is None:
        return {**base, "ok": False, "code": "MINE_NOT_FOUND", "message": "矿山不存在"}
    if subject not in _str_list(mine.get("必演科目")):
        return {**base, "ok": False, "code": "NOT_MANDATORY",
                "message": f"{_mine_name(mine_id)} 未把「{subject}」列为本矿必演科目"}

    roster = _roster_for_mine(mine_id)
    if roster is None or roster.get("status") != "已确认":
        return {**base, "ok": False, "code": "ROSTER_PENDING",
                "message": f"{_mine_name(mine_id)} 的参演名册尚未确认，暂不能领取场次"}
    if _str_list(roster.get("subjects")) and subject not in _str_list(roster.get("subjects")):
        return {**base, "ok": False, "code": "SUBJECT_NOT_IN_ROSTER",
                "message": f"科目「{subject}」不在该矿参演名册内"}

    session = _candidate_session(int(list_row["id"]), subject,
                                 str(slot) if slot else None, mine_id)
    if session is None:
        return {**base, "ok": False, "code": "SESSION_NOT_FOUND",
                "message": "没有可领取的场次，请检查科目与时段"}

    existing = _active_receipt(int(session["id"]), mine_id)
    if existing is not None:
        return {**base, "ok": True, "duplicate": True,
                "code": "ALREADY_CLAIMED",
                "message": "该矿已领取这场演练",
                "session": dict(session), "receipt": dict(existing)}

    conflict, winner = _slot_conflict(mine_id, str(session.get("slot")), int(session["id"]))
    if conflict is not None:
        return {**base, "ok": False, "code": "SLOT_CONFLICT",
                "message": (f"{_mine_name(mine_id)} 在「{session.get('slot')}」已安排"
                            f"「{winner.get('subject') if winner else conflict.get('subject')}」，"
                            "同一个班只能实际参加其中一项，即使另一项是共演"),
                "conflict_session_id": int(conflict.get("session_id", 0)),
                "winner_session_id": int(conflict.get("session_id", 0)),
                "candidate_session_id": int(session["id"])}

    receipts = store.aux("drill_receipt")
    receipt = {
        "id": _next_id(receipts),
        "session_id": int(session["id"]),
        "occupancy_list_id": int(list_row["id"]),
        "mine_id": mine_id,
        "subject": subject,
        "slot": str(session.get("slot")),
        "kind": session.get("kind"),
        "status": RECEIPT_CLAIMED,
        "round": round_no,
        "roster_id": int(roster.get("id", 0)),
        "claimed_at": _now(),
        "started_at": "",
        "note": str(request.get("note") or ""),
    }
    receipts.append(receipt)
    if session.get("status") == SESSION_PENDING:
        session["status"] = SESSION_CLAIMED
    return {**base, "ok": True, "code": "GRANTED",
            "message": "已领取场次",
            "session": dict(session), "receipt": dict(receipt)}


def _schedule_requests(list_row: dict[str, Any],
                       requests: list[dict[str, Any]]) -> dict[str, Any]:
    list_row["batch_round"] = int(list_row.get("batch_round", 0)) + 1
    round_no = int(list_row["batch_round"])
    results = [_claim(list_row, request, round_no) for request in requests]
    granted = [item for item in results if item["ok"] and not item.get("duplicate")]
    duplicates = [item for item in results if item.get("duplicate")]
    rejected = [item for item in results if not item["ok"]]
    conflicts = [item for item in rejected if item["code"] == "SLOT_CONFLICT"]
    _refresh_list_status(list_row)
    return {
        "ok": bool(granted) or (not rejected and bool(duplicates)),
        "partial": bool(granted) and bool(rejected),
        "message": (f"本轮批排成功 {len(granted)} 项"
                    + (f"，未通过 {len(rejected)} 项，可续排" if rejected else "")),
        "batch_round": round_no,
        "results": results,
        "granted": granted,
        "rejected": rejected,
        "conflicts": conflicts,
        "unscheduled": _pending_pairs(list_row),
    }


def schedule_occupancy_list(list_id: int, requests: list[dict[str, Any]]) -> dict[str, Any]:
    """批排场次。请求逐条办理，部分失败不影响已成功项。"""
    with _LOCK:
        row = _find_aux("drill_occupancy_list", list_id)
        if row is None:
            return {"ok": False, "message": f"演练占用清单 {list_id} 不存在"}
        if row.get("status") == LIST_DRAFT:
            return {"ok": False, "message": "清单尚未批量确认，不能批排场次"}
        if row.get("status") == LIST_WITHDRAWN:
            return {"ok": False, "message": "清单已撤回，不能批排场次"}
        if not requests:
            return {"ok": False, "message": "没有提交场次请求"}
        outcome = _schedule_requests(row, requests)
        start_before = _started_receipt_ids(list_id)
        outcome["preserved_started"] = start_before
        return outcome


def resume_occupancy_list(list_id: int,
                          requests: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """续排：只处理尚未安排的科目，已开演的分矿回执原样保留。"""
    with _LOCK:
        row = _find_aux("drill_occupancy_list", list_id)
        if row is None:
            return {"ok": False, "message": f"演练占用清单 {list_id} 不存在"}
        if row.get("status") == LIST_DRAFT:
            return {"ok": False, "message": "清单尚未批量确认，不能续排"}
        started_before = _started_receipt_ids(list_id)
        status_before = {int(r["id"]): r.get("status") for r in _receipts(list_id)}

        if requests:
            outcome = _schedule_requests(row, requests)
        else:
            row["batch_round"] = int(row.get("batch_round", 0)) + 1
            round_no = int(row["batch_round"])
            results = []
            for mine_id, subject in _pending_pairs(row):
                candidate = _auto_claim(row, mine_id, subject, round_no)
                results.append(candidate)
            granted = [item for item in results if item.get("ok") and not item.get("duplicate")]
            rejected = [item for item in results if not item.get("ok")]
            _refresh_list_status(row)
            outcome = {
                "ok": bool(granted) or not rejected,
                "partial": bool(granted) and bool(rejected),
                "message": (f"续排成功 {len(granted)} 项"
                            + (f"，仍有 {len(rejected)} 项待处理" if rejected else "")),
                "batch_round": round_no,
                "results": results,
                "granted": granted,
                "rejected": rejected,
                "conflicts": [item for item in rejected if item.get("code") == "SLOT_CONFLICT"],
                "unscheduled": _pending_pairs(row),
            }

        started_after = _started_receipt_ids(list_id)
        status_after = {int(r["id"]): r.get("status") for r in _receipts(list_id)}
        lost = [rid for rid in started_before if rid not in started_after]
        changed = [
            rid for rid in started_before
            if rid in status_after and status_before.get(rid) != status_after.get(rid)
        ]
        outcome["preserved_started"] = [rid for rid in started_before if rid in started_after]
        outcome["lost_started_receipts"] = lost
        outcome["changed_started_receipts"] = changed
        outcome["ok"] = outcome["ok"] and not lost and not changed
        return outcome


def _auto_claim(list_row: dict[str, Any], mine_id: int, subject: str,
                round_no: int) -> dict[str, Any]:
    candidates = [
        row for row in _sessions(int(list_row["id"]))
        if row.get("subject") == subject
        and int(mine_id) in [int(m) for m in _str_list(row.get("mine_ids"))]
        and row.get("status") not in (SESSION_CONSUMED, SESSION_CANCELLED)
    ]
    candidates.sort(key=lambda row: (str(row.get("slot")), int(row.get("id", 0))))
    if not candidates:
        return {"ok": False, "mine_id": mine_id, "mine_name": _mine_name(mine_id),
                "subject": subject, "code": "NO_SESSION",
                "message": "没有可续排的场次"}
    last: dict[str, Any] | None = None
    for candidate in candidates:
        attempt = _claim(list_row, {"mine_id": mine_id, "subject": subject,
                                    "slot": candidate.get("slot")}, round_no)
        if attempt["ok"]:
            return attempt
        last = attempt
        if attempt["code"] in ("ROSTER_PENDING", "SUBJECT_NOT_IN_ROSTER", "NOT_MANDATORY"):
            break
    return last or {"ok": False, "mine_id": mine_id, "mine_name": _mine_name(mine_id),
                    "subject": subject, "code": "NO_SESSION", "message": "没有可续排的场次"}


def _pending_pairs(list_row: dict[str, Any]) -> list[tuple[int, str]]:
    """尚未为该矿安排场次的（矿山, 科目）。"""
    coverage = plan_coverage(int(list_row.get("emergency_plan_id", 0)))
    subjects = _str_list(list_row.get("confirmed_subjects")) or _str_list(list_row.get("subjects"))
    pending: list[tuple[int, str]] = []
    for mine_id in [int(m) for m in _str_list(list_row.get("mine_ids"))]:
        mine = _mine(mine_id)
        if mine is None:
            continue
        for subject in subjects:
            if subject not in coverage["subjects"]:
                continue
            if subject not in _str_list(mine.get("必演科目")):
                continue
            has_active = any(
                int(r.get("mine_id", 0)) == mine_id
                and r.get("subject") == subject
                and r.get("status") in ACTIVE_RECEIPT_STATUSES
                for r in _receipts(int(list_row["id"]))
            )
            if not has_active:
                pending.append((mine_id, subject))
    return pending


def _started_receipt_ids(list_id: int) -> list[int]:
    return [
        int(row["id"]) for row in _receipts(list_id)
        if row.get("status") == RECEIPT_STARTED
    ]


def start_session(session_id: int, mine_ids: list[int] | None = None) -> dict[str, Any]:
    """开演：相关分矿回执转为已开演。"""
    with _LOCK:
        session = _session(session_id)
        if session is None:
            return {"ok": False, "message": f"场次 {session_id} 不存在"}
        wanted = [int(m) for m in (mine_ids or [])]
        chosen: list[dict[str, Any]] = []
        for receipt in _receipts(int(session["occupancy_list_id"])):
            if int(receipt.get("session_id", 0)) != int(session_id):
                continue
            if receipt.get("status") not in (RECEIPT_CLAIMED, RECEIPT_STARTED):
                continue
            if wanted and int(receipt.get("mine_id", 0)) not in wanted:
                continue
            if receipt.get("status") == RECEIPT_CLAIMED:
                receipt["status"] = RECEIPT_STARTED
                receipt["started_at"] = _now()
            chosen.append(dict(receipt))
        if not chosen:
            return {"ok": False, "message": "该场次没有可开演的分矿回执"}
        session["status"] = SESSION_STARTED
        _refresh_list_status(_find_aux("drill_occupancy_list", int(session["occupancy_list_id"])))
        return {"ok": True, "message": f"场次 {session_id} 已开演",
                "session": dict(session), "receipts": chosen}


def join_session(session_id: int, mine_id: int) -> dict[str, Any]:
    """名册确认后加入同一场共用演练（如乙加入甲已领取的联络场次）。"""
    with _LOCK:
        session = _session(session_id)
        if session is None:
            return {"ok": False, "message": f"场次 {session_id} 不存在"}
        row = _find_aux("drill_occupancy_list", int(session["occupancy_list_id"]))
        if row is None:
            return {"ok": False, "message": "场次所属演练占用清单不存在"}
        return _claim(row, {"mine_id": int(mine_id),
                            "subject": session.get("subject"),
                            "slot": session.get("slot"),
                            "note": "名册确认后加入同一场演练"}, int(row.get("batch_round", 1)))


# ---------------------------------------------------------------------------
# 演练记录核销
# ---------------------------------------------------------------------------

def consume_session(payload: dict[str, Any]) -> dict[str, Any]:
    """演练记录消费演练占用清单，核销某矿在某场次的实际执行。"""
    session_id = payload.get("session_id")
    mine_id = payload.get("mine_id")
    if session_id is None or mine_id is None:
        return {"ok": False, "message": "缺少 session_id 或 mine_id"}
    session_id = int(session_id)
    mine_id = int(mine_id)

    with _LOCK:
        session = _session(session_id)
        if session is None:
            return {"ok": False, "message": f"场次 {session_id} 不存在"}
        row = _find_aux("drill_occupancy_list", int(session["occupancy_list_id"]))
        if row is None:
            return {"ok": False, "message": "场次所属演练占用清单不存在"}

        receipt = _active_receipt(session_id, mine_id)
        if receipt is None:
            return {"ok": False, "message": f"{_mine_name(mine_id)} 尚未领取该场次，不能核销"}
        if receipt.get("status") in CONSUMED_RECEIPT_STATUSES:
            return {"ok": False, "message": "该矿该场次已核销，不能重复登记"}

        roster = _roster_for_mine(mine_id)
        if roster is None or roster.get("status") != "已确认":
            return {"ok": False, "message": f"{_mine_name(mine_id)} 參演名册未确认，不能核对参演人员"}

        present = [str(name) for name in _str_list(payload.get("present"))]
        absent = [str(name) for name in _str_list(payload.get("absent"))]
        overlap = sorted(set(present) & set(absent))
        if overlap:
            return {"ok": False, "message": "参演与缺席名单重叠：" + "、".join(overlap)}
        if not present and not absent:
            return {"ok": False, "message": "至少登记一名参演或缺席人员"}

        roster_names = _str_list(roster.get("names"))
        unknown = sorted({name for name in present + absent if name not in roster_names})
        if unknown:
            return {"ok": False,
                    "message": f"以下人员不在 {_mine_name(mine_id)} 参演名册内：" + "、".join(unknown)}

        score = payload.get("评估得分", payload.get("score", ""))
        drill_rows = store.rows("drill_record")
        record_id = _next_id(drill_rows)
        record = {
            "id": record_id,
            "status": "已确认",
            "pending": False,
            "abnormal": bool(absent),
            "演练日期": _date_of(session.get("slot", "")),
            "参演人数": len(present),
            "演练科目": session.get("subject"),
            "评估得分": score,
            "登记编号": f"DRIL-OCC-{session_id}-{mine_id}",
            "emergency_plan_id": int(session.get("emergency_plan_id", 0)),
            "occupancy_list_id": int(row["id"]),
            "session_id": session_id,
            "mine_id": mine_id,
            "负责人": str(payload.get("负责人") or "王矿长"),
            "生效版本": "v1.0",
            "备注说明": (f"由演练占用清单 {row.get('清单编号')} 场次 {session_id} 核销，"
                          f"缺席 {len(absent)} 人"),
        }
        drill_rows.append(record)

        attendance_rows = store.aux("drill_attendance")
        attendance = {
            "id": _next_id(attendance_rows),
            "session_id": session_id,
            "occupancy_list_id": int(row["id"]),
            "mine_id": mine_id,
            "subject": session.get("subject"),
            "slot": session.get("slot"),
            "kind": session.get("kind"),
            "present": present,
            "absent": absent,
            "present_count": len(present),
            "absent_count": len(absent),
            "drill_record_id": record_id,
            "roster_id": int(roster.get("id", 0)),
            "consumed_at": _now(),
            "remark": str(payload.get("remark") or ""),
        }
        attendance_rows.append(attendance)

        receipt["status"] = RECEIPT_PRESENT if present else RECEIPT_ABSENT
        receipt["consumed_at"] = _now()
        receipt["drill_record_id"] = record_id

        todos = _sync_training_todos(row, session, receipt, attendance, record_id)
        _recompute_session_status(session)
        _refresh_list_status(row)

        return {
            "ok": True,
            "message": (f"已核销 {_mine_name(mine_id)}「{session.get('subject')}」"
                        f"参演 {len(present)} 人、缺席 {len(absent)} 人"),
            "entry": dict(record),
            "attendance": dict(attendance),
            "receipt": dict(receipt),
            "session": dict(session),
            "training_todos": todos,
        }


def _sync_training_todos(list_row: dict[str, Any],
                         session: dict[str, Any],
                         receipt: dict[str, Any],
                         attendance: dict[str, Any],
                         record_id: int) -> list[dict[str, Any]]:
    absent = _str_list(attendance.get("absent"))
    if not absent:
        return []
    rows = store.aux("training_todo")
    todo = None
    for candidate in rows:
        if (int(candidate.get("mine_id", 0)) == int(attendance["mine_id"])
                and candidate.get("subject") == attendance["subject"]
                and int(candidate.get("drill_record_id", 0)) == record_id):
            todo = candidate
            break
    if todo is None:
        todo = {
            "id": _next_id(rows),
            "mine_id": int(attendance["mine_id"]),
            "mine_name": _mine_name(int(attendance["mine_id"])),
            "subject": attendance["subject"],
            "session_id": int(attendance["session_id"]),
            "occupancy_list_id": int(list_row["id"]),
            "drill_record_id": record_id,
            "trainees": [],
            "trainee_count": 0,
            "status": TODO_PENDING,
            "trainer": "",
            "arranged_for": "",
            "source": "演练缺席",
            "created_at": _now(),
            "remark": str(attendance.get("remark") or ""),
        }
        rows.append(todo)
    known = _str_list(todo.get("trainees"))
    todo["trainees"] = known + [name for name in absent if name not in known]
    todo["trainee_count"] = len(todo["trainees"])
    return [dict(todo)]


def _recompute_session_status(session: dict[str, Any]) -> None:
    receipts = [
        row for row in _receipts(int(session["occupancy_list_id"]))
        if int(row.get("session_id", 0)) == int(session["id"])
        and row.get("status") in ACTIVE_RECEIPT_STATUSES
    ]
    if not receipts:
        session["status"] = SESSION_PENDING
        return
    consumed = [row for row in receipts if row.get("status") in CONSUMED_RECEIPT_STATUSES]
    if len(consumed) == len(receipts):
        session["status"] = SESSION_CONSUMED
    elif consumed:
        session["status"] = SESSION_PARTIAL
    elif any(row.get("status") == RECEIPT_STARTED for row in receipts):
        session["status"] = SESSION_STARTED
    else:
        session["status"] = SESSION_CLAIMED


def _refresh_list_status(list_row: dict[str, Any]) -> None:
    sessions = _sessions(int(list_row["id"]))
    if not sessions:
        return
    statuses = [row.get("status") for row in sessions]
    if all(status == SESSION_CONSUMED for status in statuses):
        list_row["status"] = LIST_DONE
    elif any(status in (SESSION_PARTIAL, SESSION_CONSUMED, SESSION_STARTED) for status in statuses):
        list_row["status"] = LIST_PARTIAL
    elif any(status == SESSION_CLAIMED for status in statuses):
        list_row["status"] = LIST_SCHEDULING
    elif list_row.get("status") not in (LIST_DRAFT, LIST_WITHDRAWN):
        list_row["status"] = LIST_CONFIRMED


# ---------------------------------------------------------------------------
# 查询：场次、回执、考勤、冲突、续排候选
# ---------------------------------------------------------------------------

def list_sessions(list_id: int | None = None,
                  mine_id: int | None = None,
                  subject: str | None = None,
                  status: str | None = None) -> dict[str, Any]:
    rows = _sessions(list_id)
    if mine_id is not None:
        rows = [row for row in rows
                if int(mine_id) in [int(m) for m in _str_list(row.get("mine_ids"))]]
    if subject:
        rows = [row for row in rows if row.get("subject") == subject]
    if status:
        rows = [row for row in rows if row.get("status") == status]
    rows = sorted(rows, key=lambda row: (str(row.get("slot", "")), int(row.get("id", 0))))
    return {"ok": True, "items": [dict(row) for row in rows], "total": len(rows)}


def session_attendance(session_id: int) -> dict[str, Any]:
    """共用科目执行后按矿核对参演人员。"""
    session = _session(session_id)
    if session is None:
        return {"ok": False, "message": f"场次 {session_id} 不存在"}
    rows = [
        dict(row) for row in store.aux("drill_attendance")
        if int(row.get("session_id", 0)) == int(session_id)
    ]
    per_mine = {
        int(row["mine_id"]): {
            "mine_name": _mine_name(int(row["mine_id"])),
            "subject": row.get("subject"),
            "present": row.get("present", []),
            "absent": row.get("absent", []),
            "present_count": row.get("present_count", 0),
            "absent_count": row.get("absent_count", 0),
            "drill_record_id": row.get("drill_record_id"),
        }
        for row in rows
    }
    return {"ok": True, "session": dict(session), "items": rows,
            "per_mine": per_mine, "total": len(rows)}


def list_receipts(list_id: int | None = None,
                  mine_id: int | None = None) -> dict[str, Any]:
    rows = _receipts(list_id)
    if mine_id is not None:
        rows = [row for row in rows if int(row.get("mine_id", 0)) == int(mine_id)]
    rows = sorted(rows, key=lambda row: (int(row.get("session_id", 0)), int(row.get("id", 0))))
    return {"ok": True, "items": [dict(row) for row in rows], "total": len(rows)}


def list_conflicts(list_id: int | None = None) -> dict[str, Any]:
    """列出同矿同时段的重叠领取，指出胜出场次。"""
    rows = _receipts(list_id)
    buckets: dict[tuple[int, str], list[dict[str, Any]]] = {}
    for row in rows:
        if row.get("status") not in ACTIVE_RECEIPT_STATUSES:
            continue
        buckets.setdefault((int(row.get("mine_id", 0)), str(row.get("slot", ""))), []).append(row)
    conflicts = []
    for (mine_id, slot), items in buckets.items():
        if len(items) < 2:
            continue
        items.sort(key=lambda row: int(row.get("id", 0)))
        winner = items[0]
        conflicts.append({
            "mine_id": mine_id,
            "mine_name": _mine_name(mine_id),
            "slot": slot,
            "winner_session_id": int(winner.get("session_id", 0)),
            "winner_subject": winner.get("subject"),
            "receipt_ids": [int(row["id"]) for row in items],
        })
    return {"ok": True, "items": conflicts, "total": len(conflicts)}


def occupancy_status(list_id: int) -> dict[str, Any]:
    """清单全景：场次分布、回执、考勤、冲突、续排候选、培训待办。"""
    row = _find_aux("drill_occupancy_list", list_id)
    if row is None:
        return {"ok": False, "message": f"演练占用清单 {list_id} 不存在"}
    sessions = sorted(_sessions(list_id), key=lambda item: (str(item.get("slot", "")),
                                                           int(item.get("id", 0))))
    receipts = _receipts(list_id)
    attendance = [
        dict(item) for item in store.aux("drill_attendance")
        if int(item.get("occupancy_list_id", 0)) == int(list_id)
    ]
    todos = [
        dict(item) for item in store.aux("training_todo")
        if int(item.get("occupancy_list_id", 0)) == int(list_id)
    ]
    records = [
        dict(item) for item in store.rows("drill_record")
        if int(item.get("occupancy_list_id", 0)) == int(list_id)
    ]

    subject_sessions: dict[str, list[dict[str, Any]]] = {}
    for session in sessions:
        subject_sessions.setdefault(str(session.get("subject")), []).append({
            "session_id": int(session["id"]),
            "slot": session.get("slot"),
            "kind": session.get("kind"),
            "status": session.get("status"),
            "mine_ids": session.get("mine_ids", []),
        })

    continuation = []
    for mine_id, subject in _pending_pairs(row):
        candidates = [
            {
                "session_id": int(session["id"]),
                "slot": session.get("slot"),
                "kind": session.get("kind"),
                "status": session.get("status"),
                "blocked_by": _slot_conflict(mine_id, str(session.get("slot")),
                                             int(session["id"]))[1].get("subject")
                if _slot_conflict(mine_id, str(session.get("slot")),
                                  int(session["id"]))[1] else "",
            }
            for session in sessions
            if session.get("subject") == subject
            and int(mine_id) in [int(m) for m in _str_list(session.get("mine_ids"))]
            and session.get("status") not in (SESSION_CONSUMED, SESSION_CANCELLED)
        ]
        roster = _roster_for_mine(mine_id)
        continuation.append({
            "mine_id": mine_id,
            "mine_name": _mine_name(mine_id),
            "subject": subject,
            "roster_status": roster.get("status") if roster else "未登记",
            "can_continue": bool(roster and roster.get("status") == "已确认" and candidates),
            "candidates": candidates,
        })

    return {
        "ok": True,
        "entry": dict(row),
        "sessions": [dict(item) for item in sessions],
        "subject_sessions": subject_sessions,
        "receipts": [dict(item) for item in receipts],
        "attendance": attendance,
        "records": records,
        "training_todos": todos,
        "conflicts": list_conflicts(list_id)["items"],
        "continuation": continuation,
        "unscheduled": [
            {"mine_id": mine_id, "mine_name": _mine_name(mine_id), "subject": subject}
            for mine_id, subject in _pending_pairs(row)
        ],
        "started_receipts": [dict(item) for item in receipts
                             if item.get("status") == RECEIPT_STARTED],
    }


# ---------------------------------------------------------------------------
# 参演名册
# ---------------------------------------------------------------------------

def list_rosters(mine_id: int | None = None) -> dict[str, Any]:
    rows = store.aux("drill_roster")
    if mine_id is not None:
        rows = [row for row in rows if int(row.get("mine_id", 0)) == int(mine_id)]
    items = [{**dict(row), "mine_name": _mine_name(int(row.get("mine_id", 0)))} for row in rows]
    return {"ok": True, "items": items, "total": len(items)}


def confirm_roster(roster_id: int,
                   names: list[str] | None = None,
                   subjects: list[str] | None = None) -> dict[str, Any]:
    """确认参演名册；乙矿名册可在甲矿批排之后确认，再加入同一场联络演练。"""
    with _LOCK:
        roster = _find_aux("drill_roster", roster_id)
        if roster is None:
            return {"ok": False, "message": f"参演名册 {roster_id} 不存在"}
        if names:
            roster["names"] = [str(name) for name in names]
        if subjects:
            roster["subjects"] = [str(subject) for subject in subjects]
        roster["status"] = "已确认"
        roster["confirmed_at"] = _now()
        return {"ok": True, "message": f"{_mine_name(int(roster['mine_id']))} 参演名册已确认",
                "entry": dict(roster)}


# ---------------------------------------------------------------------------
# 安全培训待办
# ---------------------------------------------------------------------------

def list_training_todos(mine_id: int | None = None,
                        subject: str | None = None,
                        status: str | None = None) -> dict[str, Any]:
    rows = store.aux("training_todo")
    if mine_id is not None:
        rows = [row for row in rows if int(row.get("mine_id", 0)) == int(mine_id)]
    if subject:
        rows = [row for row in rows if row.get("subject") == subject]
    if status:
        rows = [row for row in rows if row.get("status") == status]
    rows = sorted(rows, key=lambda row: int(row.get("id", 0)))
    return {"ok": True, "items": [dict(row) for row in rows], "total": len(rows)}


def arrange_training(todo_id: int,
                     trainer: str,
                     arranged_for: str = "",
                     mine_id: int | None = None,
                     subject: str | None = None) -> dict[str, Any]:
    """培训员按演练记录里的实际矿与科目安排补训。"""
    with _LOCK:
        todo = _find_aux("training_todo", todo_id)
        if todo is None:
            return {"ok": False, "message": f"安全培训待办 {todo_id} 不存在"}
        if todo.get("status") == TODO_ARRANGED:
            return {"ok": False, "message": "该补训待办已安排"}
        if not str(trainer or "").strip():
            return {"ok": False, "message": "缺少培训员"}
        if mine_id is not None and int(mine_id) != int(todo.get("mine_id", 0)):
            return {"ok": False, "message": "只能按演练记录中的实际矿安排补训"}
        if subject and subject != todo.get("subject"):
            return {"ok": False, "message": "只能按演练记录中的实际科目安排补训"}

        record = None
        for row in store.rows("drill_record"):
            if int(row.get("id", 0)) == int(todo.get("drill_record_id", 0)):
                record = row
                break
        if record is None:
            return {"ok": False, "message": "找不到对应的演练记录，无法按实际结果补训"}

        todo["status"] = TODO_ARRANGED
        todo["trainer"] = str(trainer).strip()
        todo["arranged_for"] = str(arranged_for or "")
        todo["arranged_at"] = _now()
        todo["actual_mine_id"] = int(record.get("mine_id", 0))
        todo["actual_subject"] = record.get("演练科目")
        return {"ok": True, "message": f"已安排 {todo.get('mine_name')}「{todo.get('subject')}」补训",
                "entry": dict(todo)}
