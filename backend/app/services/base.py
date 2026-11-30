"""模块服务基类：共享查询、登记、动作和统计骨架，业务差异留在各模块文件。"""
from __future__ import annotations

from typing import Any

from app.services.dossier import (
    RECEIPT_DONE,
    RECEIPT_FAILED,
    RECEIPT_PENDING,
    RESOLUTION_RECHECK_PENDING,
    dossier,
)
from app.services.registry_gate import (
    MODULE_ACTIONS,
    MODULE_AFFECTS,
    MODULE_RELIC_FIELDS,
    MODULE_REQUIREMENTS,
    REGISTERED_STAGE,
    REGISTRY_MODULE,
    registration_gate,
)
from app.store import store


class BaseModuleService:
    MODULE = ""
    ENTITY = ""
    LIST_FIELDS: list[str] = []
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER: list[str] = []
    ACTION_RULES: dict[str, str] = {}
    NEGATIVE_ACTIONS: list[str] = []
    # 需要做“文物登记资格”核验的动作；None 表示模块不涉及。
    GATED_ACTION: str | None = None

    def list_entries(
        self,
        *,
        filters: dict[str, str] | None = None,
        keyword: str | None = None,
        status: str | None = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        rows = list(store.rows(self.MODULE))
        for field, expected in (filters or {}).items():
            if field in self.LIST_FIELDS:
                rows = [
                    row for row in rows
                    if expected.casefold() in str(row.get(field, "")).casefold()
                ]
        if keyword and self.LIST_FIELDS:
            field = self.LIST_FIELDS[0]
            rows = [row for row in rows if keyword.casefold() in str(row.get(field, "")).casefold()]
        if status:
            rows = [row for row in rows if row.get("status") == status]
        total = len(rows)
        start = (page - 1) * size
        return rows[start:start + size], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        return store.find(self.MODULE, entry_id)

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        with store.lock:
            rows = store.rows(self.MODULE)
            entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
            entry.update({field: values.get(field) for field in self.LIST_FIELDS})
            entry["status"] = self.STATUS_ORDER[0]
            entry["pending"] = True
            entry["abnormal"] = False
            rows.append(entry)
        return entry, []

    # ---------- 动作 ----------
    def run_action(
        self,
        entry_id: int,
        action: str,
        context: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        with store.lock:
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            target = self.ACTION_RULES.get(action)
            if target is None:
                return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
            return self._apply(entry, action, target, context)

    def _apply(
        self,
        entry: dict[str, Any],
        action: str,
        target: str,
        context: dict[str, Any] | None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry["status"] = target
        entry["pending"] = target != self.STATUS_ORDER[-1]
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"

    # ---------- 带登记资格核验的动作 ----------
    def _gated_action(
        self,
        entry: dict[str, Any],
        action: str,
        context: dict[str, Any] | None,
    ) -> tuple[dict[str, Any] | None, str]:
        """办理前核验文物登记资格，并落一张可追溯的办理回执。

        ``context`` 里的 ``ticket`` 是前端预先生成的幂等键：断线重试用同一个
        ticket 只会拿到同一张回执，不会重复办理；ticket 若已被别的模块/动作
        占用则直接拒绝，避免“归档回执被当成投保依据”。
        """
        relic = str(entry.get(MODULE_RELIC_FIELDS.get(self.MODULE, ""), "") or "").strip()
        requirement = MODULE_REQUIREMENTS.get(self.MODULE)
        affects = MODULE_AFFECTS.get(self.MODULE, "")
        ticket = None if context is None else context.get("ticket")

        with dossier.lock:
            receipt, _, problem = dossier.begin(
                ticket=ticket,
                module=self.MODULE,
                action=action,
                entry_id=int(entry.get("id", 0)),
                relic=relic,
                requirement=str(requirement or ""),
                registry_entry_id=None,
            )
            if problem:
                return None, problem

            # 已办成的回执直接复用结果，不再二次执行（断线重试）。
            if receipt.get("status") == RECEIPT_DONE:
                entry["最近动作编号"] = receipt.get("action_no")
                entry["登记阶段"] = receipt.get("stage")
                return entry, str(receipt.get("message", ""))

            eligibility = registration_gate.evaluate(relic, str(requirement or ""))
            chosen = registration_gate.find(relic, str(requirement or ""))
            stage = str(chosen.get("status", "")) if chosen is not None else eligibility["stage"]
            previous_stage = ""
            if chosen is not None and stage == "已注销":
                previous_stage = str(chosen.get("注销前状态", "") or "").strip()
            conflict = self._deregistration_conflict(
                relic=relic, stage=stage, previous_stage=previous_stage, affects=affects)
            basis = registration_gate.snapshot(relic)

            if not eligibility["eligible"]:
                message = registration_gate.rejection(relic, str(requirement or ""))
                dossier.fail(
                    receipt,
                    message=message,
                    stage=stage,
                    registration_id=eligibility.get("registration_id"),
                    eligibility=eligibility,
                    basis=basis,
                    conflict=conflict,
                    resolution=(
                        RESOLUTION_RECHECK_PENDING if conflict else None
                    ),
                    next_step=(
                        f"请到文物登记补核（影响：{affects}），补核后回到"
                        f"{self._module_label()}重办"
                    ) if conflict else f"请到文物登记处理（影响：{affects}）",
                )
                entry["abnormal"] = True
                return None, message

            if conflict is not None:
                # 档案归档沿用旧口径：记录存在即可归档，即使已经注销；
                # 结果有效，但回执上标明这是“注销冲突已按原口径处理”。
                conflict["resolved"] = True
                conflict["resolved_stage"] = stage
                receipt["conflict"] = conflict

            target = self.ACTION_RULES[action]
            entry["status"] = target
            entry["pending"] = target != self.STATUS_ORDER[-1]
            entry["abnormal"] = action in self.NEGATIVE_ACTIONS
            message = f"{self.ENTITY}已{action}"
            action_no = dossier.next_action_no()
            if conflict is not None:
                dossier.complete_under_original_scope(
                    receipt,
                    message=message,
                    action_no=action_no,
                    stage=stage,
                    registration_id=eligibility.get("registration_id"),
                    eligibility=eligibility,
                    basis=basis,
                    conflict=conflict,
                )
            else:
                dossier.complete(
                    receipt,
                    message=message,
                    action_no=action_no,
                    stage=stage,
                    registration_id=eligibility.get("registration_id"),
                    eligibility=eligibility,
                    basis=basis,
                )
            entry["最近动作编号"] = action_no
            entry["登记阶段"] = stage
            return entry, message

    def _module_label(self) -> str:
        return {
            "archive_doc": "档案归档",
            "insurance": "保险登记",
        }.get(self.MODULE, self.MODULE)

    @staticmethod
    def _deregistration_conflict(
        *, relic: str, stage: str, previous_stage: str, affects: str,
    ) -> dict[str, Any] | None:
        if stage != "已注销":
            return None
        return {
            "type": "注销冲突",
            "relic": relic,
            "previous_stage": previous_stage,
            "observed_stages": [stage],
            "affected": affects,
            "resolved": False,
        }

    # ---------- 文物注销时的联动 ----------
    def after_deregistration(
        self,
        entry: dict[str, Any],
        previous_stage: str,
        action_no: str,
    ) -> list[dict[str, Any]]:
        """基类默认无联动；文物登记模块会调用回执台账标记在途办理。"""
        return []


def registration_eligibility(relic: str) -> dict[str, Any]:
    """登记条件兼容结论：同时给出归档与投保两个口径。"""
    archive = registration_gate.evaluate(relic, "exists")
    insurance = registration_gate.evaluate(relic, "registered")
    registry_entry = None
    rows = registration_gate.matching(relic)
    if rows:
        registry_entry = dict(rows[-1])
    return {
        "relic": relic,
        "registry_entry": registry_entry,
        "observed_stages": archive["observed_stages"],
        "modules": {
            "archive_doc": {
                **archive,
                "action": MODULE_ACTIONS["archive_doc"],
                "affects": MODULE_AFFECTS["archive_doc"],
                "module_label": "档案归档",
            },
            "insurance": {
                **insurance,
                "action": MODULE_ACTIONS["insurance"],
                "affects": MODULE_AFFECTS["insurance"],
                "module_label": "保险登记",
            },
        },
        "rechecks": dossier.rechecks(relic=relic),
        "pending_receipts": [
            {
                "ticket": row.get("ticket"),
                "module": row.get("module"),
                "module_label": row.get("module_label"),
                "action": row.get("action"),
                "status": row.get("status"),
                "effective": row.get("effective"),
                "stage": row.get("stage"),
                "action_no": row.get("action_no"),
                "resolution": row.get("resolution"),
            }
            for row in dossier.list(relic=relic, limit=20)
            if row.get("status") == RECEIPT_PENDING
            or row.get("resolution") == RESOLUTION_RECHECK_PENDING
        ],
    }


def receipt_snapshot(ticket: str | None = None, **filters: Any) -> dict[str, Any]:
    """给路由层用的回执查询快照。"""
    receipts = dossier.list(ticket=ticket, **filters)
    return {
        "ticket": ticket,
        "found": bool(receipts),
        "receipts": receipts,
        "total": len(receipts),
    }


__all__ = [
    "BaseModuleService",
    "REGISTERED_STAGE",
    "REGISTRY_MODULE",
    "RECEIPT_DONE",
    "RECEIPT_FAILED",
    "RECEIPT_PENDING",
    "registration_eligibility",
    "receipt_snapshot",
]
