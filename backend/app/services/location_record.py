"""位置记录领域服务：在通用骨架上增加「提交标记」，供研究员把位置点登记为路线佐证。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class LocationRecordService(BaseModuleService):
    MODULE = "location_record"
    ENTITY = "位置数据"
    OPERATION_TERM = "清洗数据"
    LIST_FIELDS = ["设备编号", "经纬度", "海拔高度", "移动速度", "温度读数", "记录时间", "数据来源", "定位批次", "备注说明"]
    REQUIRED_FIELDS = ["设备编号", "经纬度", "海拔高度"]
    STATUS_ORDER = ["已接收", "已清洗", "已标注", "异常数据"]
    ACTION_RULES = {"清洗数据": "已清洗", "标注异常": "已标注", "重采样数据": "异常数据"}
    NEGATIVE_ACTIONS = []
    EXTRA_ACTIONS = ["提交标记"]
    MARK_TYPES = ("现场佐证", "补采佐证")

    def run_action(
        self,
        entry_id: int,
        action: str,
        params: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        if action == "提交标记":
            return self._submit_mark(entry_id, params or {})
        return super().run_action(entry_id, action, params)

    def _submit_mark(
        self, entry_id: int, params: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        """研究员把位置点标记为迁徙路线的位置证据；同一证据重复提交只记一次。"""
        row = store.find(self.MODULE, entry_id)
        if row is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        role = str(params.get("role") or params.get("角色") or "").strip()
        if role != "研究员":
            return None, "提交标记须由研究员操作，请在参数中说明操作角色"
        mark_type = str(params.get("mark_type") or params.get("标记类型") or "现场佐证").strip()
        if mark_type not in self.MARK_TYPES:
            return None, f"标记类型须为{'、'.join(self.MARK_TYPES)}之一"
        operator = str(params.get("operator") or params.get("操作人") or "").strip() or "研究员"
        marks = row.setdefault("标记日志", [])
        if any(mark.get("类型") == mark_type for mark in marks):
            return row, f"{self.ENTITY} {entry_id} 已存在{mark_type}标记，重复提交不再记录"
        mark = {
            "类型": mark_type,
            "标记人": operator,
            "时间": datetime.now().isoformat(timespec="seconds"),
        }
        marks.append(mark)
        row["佐证标记"] = mark_type
        return row, f"{self.ENTITY} {entry_id} 已提交{mark_type}标记"
