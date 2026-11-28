"""疑点处置单领域服务：研究员受理轨迹断点、核定可验证片段，值班员凭单发起补采。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class DiscrepancyOrderService(BaseModuleService):
    MODULE = "discrepancy_order"
    ENTITY = "疑点处置单"
    OPERATION_TERM = "受理断点"
    LIST_FIELDS = ["处置单号", "追踪个体", "关联路线", "断点时段", "疑点类型", "受理研究员", "可验证片段", "值班员", "备注说明"]
    REQUIRED_FIELDS = ["处置单号", "追踪个体", "断点时段"]
    STATUS_ORDER = ["待受理", "已受理", "补采中", "已办结"]
    ACTION_RULES = {"受理断点": "已受理", "发起补采": "补采中", "办结处置": "已办结"}
    NEGATIVE_ACTIONS = []

    def run_action(
        self,
        entry_id: int,
        action: str,
        params: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        params = params or {}
        if action == "受理断点":
            return self._accept(entry_id, params)
        if action == "发起补采":
            return self._start_collection(entry_id, params)
        if action == "办结处置":
            return self._close(entry_id, params)
        return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

    def _accept(
        self, entry_id: int, params: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        """研究员受理轨迹断点，并核定可以验证的片段。"""
        row = store.find(self.MODULE, entry_id)
        if row is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if row.get("status") != "待受理":
            return None, f"处置单当前状态为{row.get('status')}，不能重复受理"
        if str(params.get("role") or params.get("角色") or "").strip() != "研究员":
            return None, "受理断点须由研究员操作，请在参数中说明操作角色"
        operator = str(params.get("operator") or params.get("操作人") or "").strip()
        if not operator:
            return None, "受理断点需要登记受理研究员"
        segments = str(
            params.get("segments") or params.get("可验证片段") or ""
        ).strip() or "全部"
        row["受理研究员"] = operator
        row["可验证片段"] = segments
        row["status"] = "已受理"
        row["pending"] = True
        return row, f"疑点处置单 {row.get('处置单号')} 已由{operator}受理，可验证片段：{segments}"

    def _start_collection(
        self, entry_id: int, params: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        """值班员凭处置单领取补采任务，核定应补点数。"""
        row = store.find(self.MODULE, entry_id)
        if row is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if row.get("status") != "已受理":
            return None, f"处置单当前状态为{row.get('status')}，须先由研究员受理"
        if str(params.get("role") or params.get("角色") or "").strip() != "值班员":
            return None, "发起补采须由值班员操作，请在参数中说明操作角色"
        operator = str(params.get("operator") or params.get("操作人") or "").strip()
        if not operator:
            return None, "发起补采需要登记值班员"
        from app.services.track_verification import expected_missing_points

        expected = expected_missing_points(row)
        if expected <= 0:
            return None, "当前没有需要补采的断点，无需发起补采"
        row["值班员"] = operator
        row["补采任务"] = {
            "断点时段": row.get("断点时段"),
            "应补点数": expected,
            "已收点数": 0,
            "状态": "补采中",
            "领取人": operator,
            "领取时间": datetime.now().isoformat(timespec="seconds"),
        }
        row["status"] = "补采中"
        row["pending"] = True
        return row, (
            f"值班员{operator}已领取补采任务：{row.get('断点时段')}，"
            f"应补{expected}个位置点"
        )

    def _close(
        self, entry_id: int, params: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        """路线全程验证后，值班员办结处置单。"""
        row = store.find(self.MODULE, entry_id)
        if row is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if row.get("status") not in ("已受理", "补采中"):
            return None, f"处置单当前状态为{row.get('status')}，不能办结"
        if str(params.get("role") or params.get("角色") or "").strip() != "值班员":
            return None, "办结处置须由值班员操作，请在参数中说明操作角色"
        from app.services.track_verification import find_route_for_order, route_fully_verified

        route = find_route_for_order(row)
        ok, detail = route_fully_verified(route)
        if not ok:
            return None, f"{detail}，不能办结处置单"
        row["status"] = "已办结"
        row["pending"] = False
        return row, f"疑点处置单 {row.get('处置单号')} 已办结：{detail}"
