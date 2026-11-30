"""办理回执台账：跨模块记录每一次“发起—办成/未办成”，供断线重试与注销冲突核对。

回执以 ``ticket`` 为幂等键。前端在发请求前先落一个 ticket，服务端收到后
``prepare`` 登记为“办理中”；真正执行完再落成“已办成/未办成”。这样即使响应
在网络上丢失，重开页面也能按 ticket 查到这笔办理到底有没有落库，而不会把
另一笔办理（例如先返回的归档回执）误当成自己的结果。

台账只放在内存里，和 ``store`` 一样随进程重启清空；不写进业务模块表，避免
污染列表、导出和概览统计。
"""
from __future__ import annotations

import threading
from datetime import datetime
from typing import Any

from app.store import store

RECEIPT_PENDING = "办理中"
RECEIPT_DONE = "已办成"
RECEIPT_FAILED = "未办成"

RESOLUTION_RECHECK_PENDING = "待补核"
RESOLUTION_RECHECKED = "已补核"
RESOLUTION_ORIGINAL_SCOPE = "按原口径办成"

MODULE_LABELS = {
    "archive_doc": "档案归档",
    "insurance": "保险登记",
}
MODULE_AFFECTS = {
    "archive_doc": "归档",
    "insurance": "投保",
}


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class DeliveryDossier:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self._receipts: list[dict[str, Any]] = []
        self._by_ticket: dict[str, dict[str, Any]] = {}
        self._seq = 0
        self._action_seq = 0

    # ---------- 查询 ----------
    def get(self, ticket: str | None) -> dict[str, Any] | None:
        if not ticket:
            return None
        return self._by_ticket.get(ticket)

    def list(
        self,
        *,
        module: str | None = None,
        relic: str | None = None,
        status: str | None = None,
        ticket: str | None = None,
        entry_id: int | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        with self.lock:
            rows = list(self._receipts)
        if module:
            rows = [row for row in rows if row.get("module") == module]
        if relic:
            rows = [row for row in rows if row.get("relic") == relic]
        if status:
            rows = [row for row in rows if row.get("status") == status]
        if ticket:
            rows = [row for row in rows if row.get("ticket") == ticket]
        if entry_id is not None:
            rows = [row for row in rows if int(row.get("entry_id", 0)) == entry_id]
        rows.sort(key=lambda row: int(row.get("seq", 0)), reverse=True)
        return rows[:limit]

    # ---------- 创建 / 推进 ----------
    def _new_ticket(self) -> str:
        # 调用方已推进 seq，这里只负责格式化，保证 ticket 与 seq 同序。
        return f"RCPT-{datetime.now().strftime('%Y%m%d%H%M%S')}-{self._seq:04d}"

    def next_action_no(self) -> str:
        with self.lock:
            self._action_seq += 1
            return f"ACT-{datetime.now().strftime('%Y%m%d')}-{self._action_seq:04d}"

    def _create(
        self,
        *,
        ticket: str | None,
        module: str,
        action: str,
        entry_id: int,
        relic: str,
        requirement: str,
        registry_entry_id: int | None,
    ) -> dict[str, Any]:
        self._seq += 1
        ticket = (ticket or "").strip() or self._new_ticket()
        receipt: dict[str, Any] = {
            "ticket": ticket,
            "module": module,
            "module_label": MODULE_LABELS.get(module, module),
            "action": action,
            "entry_id": entry_id,
            "relic": relic,
            "affected": MODULE_AFFECTS.get(module, ""),
            "requirement": requirement,
            "registry_entry_id": registry_entry_id,
            "status": RECEIPT_PENDING,
            "effective": False,
            "action_no": None,
            "stage": "",
            "registration_id": registry_entry_id,
            "message": "办理已受理，等待执行结果",
            "eligibility": None,
            "basis": [],
            "conflict": None,
            "resolution": None,
            "next_step": None,
            "attempts": 0,
            "created_at": _now(),
            "updated_at": _now(),
            "seq": self._seq,
        }
        self._receipts.append(receipt)
        self._by_ticket[ticket] = receipt
        return receipt

    def prepare(
        self,
        *,
        ticket: str | None,
        module: str,
        action: str,
        entry_id: int,
        relic: str,
        requirement: str,
        registry_entry_id: int | None,
    ) -> dict[str, Any]:
        """把“已发起”落成一张办理中的回执；已有回执时原样返回。"""
        with self.lock:
            existing = self.get(ticket)
            if existing is not None:
                return existing
            return self._create(
                ticket=ticket, module=module, action=action, entry_id=entry_id,
                relic=relic, requirement=requirement,
                registry_entry_id=registry_entry_id,
            )

    def begin(
        self,
        *,
        ticket: str | None,
        module: str,
        action: str,
        entry_id: int,
        relic: str,
        requirement: str,
        registry_entry_id: int | None,
    ) -> tuple[dict[str, Any] | None, bool, str | None]:
        """取得本次办理的回执。

        返回 ``(receipt, created, problem)``。``problem`` 非空表示 ticket 被
        另一笔办理占用，调用方不得复用。
        """
        with self.lock:
            existing = self.get(ticket)
            if existing is None:
                return self._create(
                    ticket=ticket, module=module, action=action, entry_id=entry_id,
                    relic=relic, requirement=requirement,
                    registry_entry_id=registry_entry_id,
                ), True, None
            if (
                existing.get("module") != module
                or existing.get("action") != action
                or int(existing.get("entry_id", -1)) != entry_id
            ):
                return existing, False, (
                    f"回执编号「{existing.get('ticket')}」已被"
                    f"{existing.get('module_label')}的「{existing.get('action')}」占用，"
                    "不能作为本次办理的依据"
                )
            if existing.get("status") != RECEIPT_DONE:
                existing["status"] = RECEIPT_PENDING
                existing["attempts"] = int(existing.get("attempts", 0)) + 1
                existing["updated_at"] = _now()
            return existing, False, None

    def complete(
        self,
        receipt: dict[str, Any],
        *,
        message: str,
        action_no: str,
        stage: str,
        registration_id: int | None,
        eligibility: dict[str, Any] | None,
        basis: list[dict[str, Any]],
    ) -> dict[str, Any]:
        with self.lock:
            receipt.update({
                "status": RECEIPT_DONE,
                "effective": True,
                "message": message,
                "action_no": action_no,
                "stage": stage,
                "registration_id": registration_id,
                "eligibility": eligibility,
                "basis": basis,
                "next_step": None,
                "updated_at": _now(),
            })
            conflict = receipt.get("conflict")
            if conflict:
                conflict["resolved"] = True
                conflict["resolved_stage"] = stage
            if receipt.get("resolution") == RESOLUTION_RECHECK_PENDING:
                receipt["resolution"] = RESOLUTION_RECHECKED
            return receipt

    def complete_under_original_scope(
        self,
        receipt: dict[str, Any],
        *,
        message: str,
        action_no: str,
        stage: str,
        registration_id: int | None,
        eligibility: dict[str, Any] | None,
        basis: list[dict[str, Any]],
        conflict: dict[str, Any] | None,
    ) -> dict[str, Any]:
        """注销已在途时按原口径办成（档案归档）：结果有效，但标注冲突已按口径处理。"""
        with self.lock:
            receipt.update({
                "status": RECEIPT_DONE,
                "effective": True,
                "message": message,
                "action_no": action_no,
                "stage": stage,
                "registration_id": registration_id,
                "eligibility": eligibility,
                "basis": basis,
                "conflict": conflict,
                "resolution": RESOLUTION_ORIGINAL_SCOPE,
                "next_step": None,
                "updated_at": _now(),
            })
            return receipt

    def fail(
        self,
        receipt: dict[str, Any],
        *,
        message: str,
        stage: str,
        registration_id: int | None,
        eligibility: dict[str, Any] | None,
        basis: list[dict[str, Any]],
        conflict: dict[str, Any] | None = None,
        resolution: str | None = None,
        next_step: str | None = None,
    ) -> dict[str, Any]:
        with self.lock:
            receipt.update({
                "status": RECEIPT_FAILED,
                "effective": False,
                "message": message,
                "stage": stage,
                "registration_id": registration_id,
                "eligibility": eligibility,
                "basis": basis,
                "next_step": next_step,
                "updated_at": _now(),
            })
            if conflict is not None:
                receipt["conflict"] = conflict
            if resolution is not None:
                receipt["resolution"] = resolution
            return receipt

    def annotate(
        self,
        receipt: dict[str, Any],
        *,
        stage: str,
        reason: str,
    ) -> dict[str, Any]:
        with self.lock:
            if stage:
                receipt["stage"] = stage
            if reason:
                receipt["eligibility"] = {
                    **(receipt.get("eligibility") or {}),
                    "reason": reason,
                    "eligible": False,
                }
            receipt["updated_at"] = _now()
            return receipt

    # ---------- 注销冲突 ----------
    def note_deregistration(
        self,
        relic: str,
        *,
        previous_stage: str,
        registry_entry_id: int | None,
        operator_note: str = "",
    ) -> list[dict[str, Any]]:
        """注销发生时，把尚未办成的在途回执标成注销冲突，等待补核。

        已经办成的回执不回写：它在注销前确实落过库，依据和动作编号都保留。
        """
        with self.lock:
            affected: list[dict[str, Any]] = []
            for receipt in self._receipts:
                if receipt.get("relic") != relic:
                    continue
                if receipt.get("status") == RECEIPT_DONE:
                    continue
                receipt["status"] = RECEIPT_FAILED
                receipt["effective"] = False
                receipt["resolution"] = RESOLUTION_RECHECK_PENDING
                receipt["conflict"] = {
                    "type": "注销冲突",
                    "relic": relic,
                    "previous_stage": previous_stage,
                    "observed_stages": ["已注销"],
                    "deregistered_at": _now(),
                    "affected": receipt.get("affected"),
                    "action": receipt.get("action"),
                    "entry_id": receipt.get("entry_id"),
                    "registry_entry_id": registry_entry_id,
                    "operator_note": operator_note,
                    "resolved": False,
                }
                receipt["next_step"] = (
                    f"请到文物登记补核（影响：{receipt.get('affected') or '归档/投保'}），"
                    f"补核后回到{receipt.get('module_label')}重办"
                )
                receipt["message"] = (
                    f"文物「{relic}」已注销（注销前阶段：{previous_stage or '未标注'}），"
                    "原办理与注销更正冲突，尚未办成"
                )
                receipt["updated_at"] = _now()
                affected.append(receipt)
            return affected

    def resolve_rechecks(
        self, relic: str, *, restored_stage: str,
    ) -> list[dict[str, Any]]:
        """补核完成后回写待办：保留冲突记录，标记允许回原页面重办。"""
        with self.lock:
            resolved: list[dict[str, Any]] = []
            for receipt in self._receipts:
                if receipt.get("relic") != relic:
                    continue
                if receipt.get("resolution") != RESOLUTION_RECHECK_PENDING:
                    continue
                receipt["resolution"] = RESOLUTION_RECHECKED
                receipt["updated_at"] = _now()
                conflict = receipt.get("conflict")
                if conflict:
                    conflict["resolved"] = True
                    conflict["resolved_stage"] = restored_stage
                    conflict["rechecked_at"] = _now()
                if receipt.get("status") == RECEIPT_DONE:
                    # 注销前已按原口径办成（如档案归档）的回执：结果保留，只标记冲突已了结。
                    receipt["message"] = (
                        f"注销冲突已按原口径了结（办成阶段：{receipt.get('stage') or restored_stage}），"
                        "无需重办"
                    )
                    receipt["next_step"] = None
                    continue
                receipt["next_step"] = (
                    f"补核已完成（恢复阶段：{restored_stage}），"
                    f"请回到{receipt.get('module_label')}重办"
                )
                receipt["message"] = (
                    f"补核已完成，登记恢复至「{restored_stage}」；"
                    f"原办理尚未办成，可回到{receipt.get('module_label')}重办"
                )
                resolved.append(receipt)
            return resolved

    def rechecks(self, *, relic: str | None = None) -> list[dict[str, Any]]:
        """文物登记页要接续的补核事项，按文物聚合，并标明影响投保还是归档。"""
        with self.lock:
            rows = [
                receipt for receipt in self._receipts
                if receipt.get("resolution") in (
                    RESOLUTION_RECHECK_PENDING, RESOLUTION_RECHECKED)
                and receipt.get("status") != RECEIPT_DONE
            ]
        if relic:
            rows = [row for row in rows if row.get("relic") == relic]
        groups: dict[str, dict[str, Any]] = {}
        for receipt in rows:
            name = str(receipt.get("relic", ""))
            group = groups.setdefault(name, {
                "relic": name,
                "registry_entry_id": receipt.get("registry_entry_id"),
                "affects": [],
                "pending": 0,
                "receipts": [],
            })
            if receipt.get("affected") and receipt["affected"] not in group["affects"]:
                group["affects"].append(receipt["affected"])
            if receipt.get("resolution") == RESOLUTION_RECHECK_PENDING:
                group["pending"] += 1
            group["receipts"].append({
                "ticket": receipt.get("ticket"),
                "module": receipt.get("module"),
                "module_label": receipt.get("module_label"),
                "action": receipt.get("action"),
                "entry_id": receipt.get("entry_id"),
                "affected": receipt.get("affected"),
                "status": receipt.get("status"),
                "resolution": receipt.get("resolution"),
                "stage": receipt.get("stage"),
                "message": receipt.get("message"),
                "next_step": receipt.get("next_step"),
                "observed_stages": (receipt.get("conflict") or {}).get("observed_stages", []),
                "reason": (receipt.get("eligibility") or {}).get("reason", ""),
            })
        groups = {
            name: group for name, group in groups.items()
            if group["pending"] > 0
        }
        return list(groups.values())


dossier = DeliveryDossier()
