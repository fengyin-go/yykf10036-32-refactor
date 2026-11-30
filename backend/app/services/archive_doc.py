"""archive_doc领域服务

审核归档的登记资格核验已收拢到 ``registry_gate`` / ``BaseModuleService``：
本模块只声明“登记记录存在即可”（沿用旧口径，草稿、待审核、已注销都能归档），
不再自己遍历 ``relic_registry``。
"""
from __future__ import annotations
from typing import Any
from app.services.base import BaseModuleService
from app.store import store

class ArchiveDocService(BaseModuleService):
    MODULE = "archive_doc"
    ENTITY = "档案"
    OPERATION_TERM = "审核归档"
    LIST_FIELDS = ["档案编号", "档案类型", "关联文物", "编制日期", "保存期限", "归档人员", "档案状态", "备注说明"]
    REQUIRED_FIELDS = ["档案编号", "档案类型", "关联文物"]
    STATUS_ORDER = ["草稿", "待审核", "已归档", "已调阅"]
    ACTION_RULES = {"审核归档": "已归档", "退回补充": "草稿", "办理调阅": "已调阅"}
    NEGATIVE_ACTIONS = []
    GATED_ACTION = "审核归档"

    def type_breakdown(self) -> dict[str,int]:
        rows = store.rows(self.MODULE)
        bd: dict[str,int] = {}
        for row in rows:
            t = row.get("档案类型","未分类"); bd[t]=bd.get(t,0)+1
        return dict(sorted(bd.items(),key=lambda kv:-kv[1]))

    def get_by_relic(self, relic_name:str) -> list[dict[str,Any]]:
        rows = store.rows(self.MODULE)
        return [row for row in rows if row.get("关联文物")==relic_name]

    def check_retention_expired(self) -> list[dict[str,Any]]:
        rows = store.rows(self.MODULE)
        expired = []
        for row in rows:
            if row.get("status")=="已归档":
                expired.append({"id":row["id"],"archive_no":row.get("档案编号"),"retention":str(row.get("保存期限",""))})
        return expired

    def run_action(self, entry_id:int, action:str, context: dict[str, Any] | None = None) -> tuple:
        with store.lock:
            entry = store.find(self.MODULE, entry_id)
            if entry is None: return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            target = self.ACTION_RULES.get(action)
            if target is None: return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
            if action == self.GATED_ACTION:
                return self._gated_action(entry, action, context)
            entry["status"]=target; entry["pending"]=target!=self.STATUS_ORDER[-1]
            entry["abnormal"]=action in self.NEGATIVE_ACTIONS
            return entry, f"{self.ENTITY}已{action}"
