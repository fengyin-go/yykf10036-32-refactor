"""insurance领域服务

确认投保的登记资格核验已收拢到 ``registry_gate`` / ``BaseModuleService``：
本模块只声明“必须处于已登记阶段”（沿用旧口径），不再自己遍历 ``relic_registry``。
"""
from __future__ import annotations
from typing import Any
from app.services.base import BaseModuleService
from app.store import store

class InsuranceService(BaseModuleService):
    MODULE = "insurance"
    ENTITY = "保险单"
    OPERATION_TERM = "确认投保"
    LIST_FIELDS = ["保险单号", "承保文物", "保额", "保险期限", "承保公司", "登记日期", "保险状态", "备注说明"]
    REQUIRED_FIELDS = ["保险单号", "承保文物", "保额"]
    STATUS_ORDER = ["草稿", "待确认", "已投保", "已到期"]
    ACTION_RULES = {"确认投保": "已投保", "续保办理": "草稿", "终止保险": "已到期"}
    NEGATIVE_ACTIONS = []
    GATED_ACTION = "确认投保"

    def get_insurances_by_relic(self, relic_name:str) -> list[dict[str,Any]]:
        rows = store.rows(self.MODULE)
        return [row for row in rows if row.get("承保文物")==relic_name]

    def total_coverage(self) -> dict[str,Any]:
        rows = store.rows(self.MODULE)
        total = len(rows); active = sum(1 for row in rows if row.get("status")=="已投保")
        total_amount = sum(float(row.get("保额",0)) for row in rows)
        return {"total_policies":total,"active":active,"total_coverage":total_amount}

    def check_expiring(self) -> list[dict[str,Any]]:
        rows = store.rows(self.MODULE)
        warning = []
        for row in rows:
            if row.get("status")=="已投保":
                period = str(row.get("保险期限",""))
                warning.append({"id":row["id"],"relic":row.get("承保文物"),"period":period})
        return warning

    def run_action(self, entry_id:int, action:str, context: dict[str, Any] | None = None) -> tuple:
        with store.lock:
            entry = store.find(self.MODULE, entry_id)
            if entry is None: return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            target = self.ACTION_RULES.get(action)
            if target is None: return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
            if action == self.GATED_ACTION:
                return self._gated_action(entry, action, context)
            entry["status"] = target; entry["pending"] = target != self.STATUS_ORDER[-1]
            entry["abnormal"] = action in self.NEGATIVE_ACTIONS
            return entry, f"{self.ENTITY}已{action}"
