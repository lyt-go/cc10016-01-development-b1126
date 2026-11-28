"""追踪设备领域服务：维护设备佩戴期，同一台设备换绑后数据归属新个体。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


def device_periods(device: dict[str, Any]) -> list[dict[str, Any]]:
    """返回设备的佩戴期列表；老数据没有佩戴期时按当前佩戴对象兜底。"""
    periods = device.get("佩戴期")
    if isinstance(periods, list) and periods:
        return periods
    return [{
        "佩戴对象": str(device.get("佩戴对象", "")),
        "起始": str(device.get("部署日期", "") or ""),
        "结束": None,
    }]


class TrackingDeviceService(BaseModuleService):
    MODULE = "tracking_device"
    ENTITY = "设备档案"
    OPERATION_TERM = "确认部署"
    LIST_FIELDS = ["设备编号", "设备类型", "佩戴对象", "信号频率", "电池续航", "部署日期", "负责人", "备注说明"]
    REQUIRED_FIELDS = ["设备编号", "设备类型", "佩戴对象"]
    STATUS_ORDER = ["待部署", "已部署", "信号正常", "已回收"]
    ACTION_RULES = {"确认部署": "已部署", "标记正常": "信号正常", "回收设备": "已回收"}
    NEGATIVE_ACTIONS = []
    EXTRA_ACTIONS = ["换绑佩戴"]

    def run_action(
        self,
        entry_id: int,
        action: str,
        params: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        if action == "换绑佩戴":
            return self._rebind(entry_id, params or {})
        return super().run_action(entry_id, action, params)

    def _rebind(
        self, entry_id: int, params: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        """换绑佩戴对象：封闭当前佩戴期，自换绑时刻起归属新个体。"""
        row = store.find(self.MODULE, entry_id)
        if row is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        new_wearer = str(
            params.get("new_wearer") or params.get("新佩戴对象") or ""
        ).strip()
        if not new_wearer:
            return None, "换绑佩戴需要提供新佩戴对象"
        if new_wearer == str(row.get("佩戴对象", "")).strip():
            return None, f"设备 {row.get('设备编号')} 当前佩戴对象已是{new_wearer}，无需换绑"
        moment = str(
            params.get("time") or params.get("换绑时间") or ""
        ).strip() or datetime.now().isoformat(timespec="minutes")
        periods = [dict(period) for period in device_periods(row)]
        for period in periods:
            if not period.get("结束"):
                period["结束"] = moment
        periods.append({"佩戴对象": new_wearer, "起始": moment, "结束": None})
        row["佩戴期"] = periods
        row["佩戴对象"] = new_wearer
        row["pending"] = True
        return row, f"设备 {row.get('设备编号')} 已自 {moment} 起换绑至{new_wearer}"
