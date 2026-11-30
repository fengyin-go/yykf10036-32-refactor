"""relic_registry领域服务"""
from __future__ import annotations
from typing import Any
from app.services.base import BaseModuleService, registration_eligibility
from app.services.dossier import dossier
from app.store import store

class RelicRegistryService(BaseModuleService):
    MODULE = "relic_registry"
    ENTITY = "文物"
    OPERATION_TERM = "审核登记"
    LIST_FIELDS = ["文物名称", "年代", "材质", "出土地点", "收藏单位", "文物级别", "登记日期", "备注说明"]
    REQUIRED_FIELDS = ["文物名称", "年代", "材质"]
    STATUS_ORDER = ["草稿", "待审核", "已登记", "已注销"]
    ACTION_RULES = {"审核登记": "已登记", "退回补正": "草稿", "注销文物": "已注销"}
    NEGATIVE_ACTIONS = []

    def material_breakdown(self) -> dict[str, int]:
        rows = store.rows(self.MODULE)
        bd: dict[str, int] = {}
        for row in rows:
            m = row.get("材质", "未标注")
            bd[m] = bd.get(m, 0) + 1
        return dict(sorted(bd.items(), key=lambda kv: -kv[1]))

    def era_distribution(self) -> dict[str, int]:
        rows = store.rows(self.MODULE)
        dist: dict[str, int] = {}
        for row in rows:
            e = row.get("年代", "未知")
            dist[e] = dist.get(e, 0) + 1
        return dict(sorted(dist.items(), key=lambda kv: -kv[1]))

    def find_by_material(self, material: str) -> list[dict[str, Any]]:
        rows = store.rows(self.MODULE)
        return [row for row in rows if material in str(row.get("材质", ""))]

    def find_by_era(self, era: str) -> list[dict[str, Any]]:
        rows = store.rows(self.MODULE)
        return [row for row in rows if era in str(row.get("年代", ""))]

    def run_action(self, entry_id: int, action: str, context: dict[str, Any] | None = None) -> tuple:
        with store.lock:
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            if action == "审核登记" and entry.get("文物级别") == "一级文物":
                entry["pending"] = True; entry["abnormal"] = True
                return entry, "一级文物须经文物主管和专家组双重审核，已标注为高风险审核对象"
            target = self.ACTION_RULES.get(action)
            if target is None:
                return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
            previous_stage = str(entry.get("status", ""))
            entry["status"] = target
            entry["pending"] = target != self.STATUS_ORDER[-1]
            entry["abnormal"] = action in self.NEGATIVE_ACTIONS
            if action == "注销文物":
                # 注销前依据留存：回执和重办都要能查到注销前的登记阶段。
                entry["注销前状态"] = previous_stage
                entry["注销动作编号"] = dossier.next_action_no()
                dossier.note_deregistration(
                    str(entry.get("文物名称", "")),
                    previous_stage=previous_stage,
                    registry_entry_id=int(entry.get("id", 0)),
                    operator_note="文物登记执行注销",
                )
            return entry, f"{self.ENTITY}已{action}"

    # ---------- 登记条件兼容结论 / 补核 ----------
    def eligibility(self, relic: str) -> dict[str, Any]:
        return registration_eligibility(relic)

    def recheck(self, relic: str, *, reason: str = "", operator: str = "") -> dict[str, Any]:
        """补核：把注销文物恢复回注销前阶段，并回写两处待办。

        只处理确实处于“已注销”的登记；否则如实说明无需补核。
        """
        with store.lock:
            rows = [
                row for row in store.rows(self.MODULE)
                if str(row.get("文物名称", "")).strip() == relic.strip()
            ]
            if not rows:
                return {
                    "ok": False,
                    "relic": relic,
                    "message": f"文物「{relic}」在文物登记中不存在，无法补核",
                    "restored_stage": "",
                    "resolved": [],
                }
            target = next((row for row in rows if row.get("status") == "已注销"), None)
            if target is None:
                return {
                    "ok": False,
                    "relic": relic,
                    "message": f"文物「{relic}」未注销，无需补核",
                    "restored_stage": self.registry_stage(relic),
                    "resolved": [],
                }
            stage = str(target.get("注销前状态", "") or "").strip() or "已登记"
            target["status"] = stage
            target["pending"] = stage != self.STATUS_ORDER[-1]
            target["abnormal"] = False
            target["补核说明"] = reason
            if operator:
                target["补核人员"] = operator
            resolved = dossier.resolve_rechecks(relic, restored_stage=stage)
            return {
                "ok": True,
                "relic": relic,
                "message": (
                    f"文物「{relic}」已补核恢复至「{stage}」，"
                    f"回写 {len(resolved)} 笔待办"
                ),
                "restored_stage": stage,
                "resolved": [
                    {
                        "ticket": row.get("ticket"),
                        "module": row.get("module"),
                        "module_label": row.get("module_label"),
                        "affected": row.get("affected"),
                        "action": row.get("action"),
                    }
                    for row in resolved
                ],
            }

    def registry_stage(self, relic: str) -> str:
        rows = [
            row for row in store.rows(self.MODULE)
            if str(row.get("文物名称", "")).strip() == relic.strip()
        ]
        if not rows:
            return ""
        for row in rows:
            if row.get("status") == "已登记":
                return "已登记"
        return str(rows[-1].get("status", ""))
