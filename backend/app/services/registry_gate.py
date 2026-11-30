"""文物登记资格共享核验。

档案归档和保险登记原先各自读取一遍 ``relic_registry``，两处判定口径虽然不同，
但读取、取阶段和给出拒绝理由的逻辑完全一样。这里把它们收拢成一份能力：

* ``REQUIREMENT_EXISTS``：档案归档沿用旧口径——登记记录存在即可，哪怕尚未
  正式通过（草稿/待审核），甚至已经注销，只要记录还在就允许审核归档。
* ``REQUIREMENT_REGISTERED``：保险登记沿用旧口径——必须有一条处于“已登记”
  阶段的记录。

两个模块只声明自己要哪一档，不再自己遍历登记表。拒绝文案也保持原样。
"""
from __future__ import annotations

from typing import Any

from app.store import store

REGISTRY_MODULE = "relic_registry"
NAME_FIELD = "文物名称"
REGISTERED_STAGE = "已登记"
DEREGISTERED_STAGE = "已注销"

REQUIREMENT_EXISTS = "exists"
REQUIREMENT_REGISTERED = "registered"

REQUIREMENT_LABELS = {
    REQUIREMENT_EXISTS: "登记记录存在",
    REQUIREMENT_REGISTERED: "已完成登记（已登记）",
}

# 业务模块 -> 关联文物字段 / 资格口径 / 办理动作 / 影响说明
MODULE_RELIC_FIELDS = {
    "archive_doc": "关联文物",
    "insurance": "承保文物",
}
MODULE_REQUIREMENTS = {
    "archive_doc": REQUIREMENT_EXISTS,
    "insurance": REQUIREMENT_REGISTERED,
}
MODULE_ACTIONS = {
    "archive_doc": "审核归档",
    "insurance": "确认投保",
}
MODULE_AFFECTS = {
    "archive_doc": "归档",
    "insurance": "投保",
}
MODULE_OPEN_STATUSES = {
    "archive_doc": {"草稿", "待审核"},
    "insurance": {"草稿", "待确认"},
}


class RegistrationGate:
    """只读的登记记录核验能力，供各业务模块共用。"""

    def matching(self, relic_name: str) -> list[dict[str, Any]]:
        name = str(relic_name or "").strip()
        if not name:
            return []
        return [
            row for row in store.rows(REGISTRY_MODULE)
            if str(row.get(NAME_FIELD, "")).strip() == name
        ]

    def find(
        self, relic_name: str, requirement: str,
    ) -> dict[str, Any] | None:
        candidates = self.matching(relic_name)
        if not candidates:
            return None
        if requirement == REQUIREMENT_EXISTS:
            # 旧档案归档口径：有记录即可，不挑阶段。
            return candidates[0]
        if requirement == REQUIREMENT_REGISTERED:
            for row in candidates:
                if row.get("status") == REGISTERED_STAGE:
                    return row
            return None
        raise ValueError(f"未知的登记资格口径：{requirement}")

    def rejection(self, relic_name: str, requirement: str) -> str:
        """保持两模块原有的拒绝文案。"""
        if requirement == REQUIREMENT_REGISTERED:
            return f"文物「{relic_name}」尚未完成登记必须是已登记文物才能投保"
        return f"关联文物「{relic_name}」在文物登记中不存在请先登记文物"

    def evaluate(self, relic_name: str, requirement: str) -> dict[str, Any]:
        candidates = self.matching(relic_name)
        chosen = self.find(relic_name, requirement)
        stages = [str(row.get("status", "")) for row in candidates]

        if chosen is not None:
            eligible = True
            stage = str(chosen.get("status", ""))
            if requirement == REQUIREMENT_EXISTS:
                reason = (
                    f"文物「{relic_name}」登记记录存在（当前阶段：{stage or '未标注'}），"
                    "可按归档口径继续审核归档"
                )
            else:
                reason = (
                    f"文物「{relic_name}」处于已登记阶段，可按投保口径继续确认投保"
                )
        else:
            eligible = False
            stage = stages[-1] if stages else ""
            if not candidates:
                reason = f"文物「{relic_name}」在文物登记中不存在"
            else:
                reason = (
                    f"文物「{relic_name}」当前登记阶段为「{stage or '未标注'}」，"
                    "不满足已登记要求"
                )

        return {
            "relic": relic_name,
            "requirement": requirement,
            "requirement_label": REQUIREMENT_LABELS.get(requirement, requirement),
            "eligible": eligible,
            "stage": stage,
            "observed_stages": stages,
            "registration_id": chosen.get("id") if chosen is not None else None,
            "registered": bool(
                chosen is not None and chosen.get("status") == REGISTERED_STAGE
            ),
            "reason": reason,
        }

    def snapshot(self, relic_name: str) -> list[dict[str, Any]]:
        """留存登记记录快照；后续注销也不会改写回执里的依据。"""
        return [dict(row) for row in self.matching(relic_name)]

    def primary_stage(self, relic_name: str) -> str:
        candidates = self.matching(relic_name)
        if not candidates:
            return ""
        for row in candidates:
            if row.get("status") == REGISTERED_STAGE:
                return REGISTERED_STAGE
        return str(candidates[-1].get("status", ""))

    def restore_stage(self, relic_name: str) -> str:
        """补核恢复时回到注销前的阶段；缺依据时按已登记处理。"""
        candidates = self.matching(relic_name)
        for row in candidates:
            previous = str(row.get("注销前状态", "") or "").strip()
            if previous:
                return previous
        return REGISTERED_STAGE

    def entry_relic(self, module: str, entry: dict[str, Any]) -> str:
        field = MODULE_RELIC_FIELDS.get(module)
        if not field:
            return ""
        return str(entry.get(field, "") or "").strip()


registration_gate = RegistrationGate()
