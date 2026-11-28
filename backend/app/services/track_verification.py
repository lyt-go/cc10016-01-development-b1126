"""迁徙路线验证引擎：按佩戴期归集位置证据，依据疑点处置单签认可验证片段。

业务规则：
  - 同一台设备换绑佩戴对象后，后一个个体的位置记录不得拼进前一个个体的路线；
  - 相邻记录间隔超过 GAP_THRESHOLD_HOURS 视为轨迹断点，断点两侧拆成不同片段；
  - 无法证实连续性的间隔（断点）不计入已验证迁徙距离；
  - 片段具备佐证标记且在处置单核定范围内才可签认；
  - 同一份位置证据重复提交只算一次，不得增加已验证距离；
  - 每次验证把当时采用的记录快照进台账，供既有路线查证。
"""
from __future__ import annotations

import math
import re
from datetime import datetime
from typing import Any

from app.services.tracking_device import device_periods
from app.store import store

EXPECTED_INTERVAL_HOURS = 1.0  # 设备标称回传间隔
GAP_THRESHOLD_HOURS = 1.5      # 相邻记录超过该间隔视为轨迹断点

_TIME_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
)


def parse_time(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    text = text.replace("T", " ").replace("/", "-")
    for fmt in _TIME_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _fmt(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M")


def parse_coord(row: dict[str, Any]) -> tuple[float, float] | None:
    text = str(row.get("经纬度", ""))
    nums = re.findall(r"-?\d+(?:\.\d+)?", text)
    if len(nums) < 2:
        return None
    lat, lng = float(nums[0]), float(nums[1])
    upper = text.upper()
    if "S" in upper:
        lat = -abs(lat)
    if "W" in upper:
        lng = -abs(lng)
    return lat, lng


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lng1 = a
    lat2, lng2 = b
    radius = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    h = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlng / 2) ** 2
    )
    return radius * 2 * math.atan2(math.sqrt(h), math.sqrt(1 - h))


def _within(moment: datetime, period: dict[str, Any]) -> bool:
    start = parse_time(period.get("起始"))
    end = parse_time(period.get("结束"))
    if start and moment < start:
        return False
    if end and moment >= end:
        return False
    return True


def collect_individual_records(
    individual: str,
) -> tuple[list[dict[str, Any]], list[tuple[dict[str, Any], str]]]:
    """归集追踪个体的位置记录：只取佩戴期内的数据，换绑后的记录列入排除清单。"""
    individual = str(individual or "").strip()
    own_periods: dict[str, list[dict[str, Any]]] = {}
    all_periods: dict[str, list[dict[str, Any]]] = {}
    for device in store.rows("tracking_device"):
        code = str(device.get("设备编号", ""))
        periods = device_periods(device)
        all_periods[code] = periods
        for period in periods:
            if str(period.get("佩戴对象", "")).strip() == individual:
                own_periods.setdefault(code, []).append(period)

    included: list[dict[str, Any]] = []
    excluded: list[tuple[dict[str, Any], str]] = []
    for row in store.rows("location_record"):
        code = str(row.get("设备编号", ""))
        if code not in own_periods:
            continue
        moment = parse_time(row.get("记录时间"))
        if moment is None:
            excluded.append((row, "记录时间无法解析"))
            continue
        if any(_within(moment, period) for period in own_periods[code]):
            included.append(row)
            continue
        wearer = next(
            (
                str(period.get("佩戴对象", ""))
                for period in all_periods.get(code, [])
                if _within(moment, period) and period.get("佩戴对象")
            ),
            "",
        )
        reason = f"设备已换绑至{wearer}，记录归属新个体" if wearer else "不在该个体佩戴期内"
        excluded.append((row, reason))
    return included, excluded


def split_segments(
    records: list[dict[str, Any]],
) -> tuple[list[list[dict[str, Any]]], list[dict[str, Any]]]:
    """按记录时间排序后在断点处拆段，返回片段列表与断点列表。"""
    timed = [
        (moment, row)
        for row in records
        if (moment := parse_time(row.get("记录时间"))) is not None
    ]
    timed.sort(key=lambda item: (item[0], int(item[1].get("id", 0))))
    segments: list[list[dict[str, Any]]] = []
    gaps: list[dict[str, Any]] = []
    current: list[dict[str, Any]] = []
    prev_moment: datetime | None = None
    for moment, row in timed:
        if prev_moment is not None:
            hours = (moment - prev_moment).total_seconds() / 3600
            if hours > GAP_THRESHOLD_HOURS:
                segments.append(current)
                current = []
                missing = max(int(round(hours / EXPECTED_INTERVAL_HOURS)) - 1, 1)
                gaps.append({"开始": prev_moment, "结束": moment, "缺点数": missing})
        current.append(row)
        prev_moment = moment
    if current:
        segments.append(current)
    return segments, gaps


def _segment_pairs(
    segment: list[dict[str, Any]],
) -> tuple[float, list[tuple[dict[str, Any], dict[str, Any], float]]]:
    """片段内相邻有效坐标的距离明细（断点已在拆段时排除）。"""
    pairs: list[tuple[dict[str, Any], dict[str, Any], float]] = []
    total = 0.0
    prev_row: dict[str, Any] | None = None
    prev_coord: tuple[float, float] | None = None
    for row in segment:
        coord = parse_coord(row)
        if coord is None:
            continue
        if prev_row is not None and prev_coord is not None:
            km = haversine_km(prev_coord, coord)
            pairs.append((prev_row, row, km))
            total += km
        prev_row, prev_coord = row, coord
    return total, pairs


def _has_evidence(row: dict[str, Any]) -> bool:
    return bool(row.get("佐证标记") or row.get("标记日志"))


def _segment_info(index: int, segment: list[dict[str, Any]]) -> dict[str, Any]:
    total, _ = _segment_pairs(segment)
    times = [parse_time(row.get("记录时间")) for row in segment]
    times = [moment for moment in times if moment is not None]
    batches = sorted({str(row.get("定位批次", "")) for row in segment if row.get("定位批次")})
    return {
        "片段": f"片段{index}",
        "时段": f"{_fmt(min(times))}~{_fmt(max(times))}" if times else "",
        "批次": batches,
        "记录数": len(segment),
        "记录ids": [int(row.get("id", 0)) for row in segment],
        "片段距离": round(total, 2),
        "具备证据": any(_has_evidence(row) for row in segment),
    }


def _snapshot(row: dict[str, Any]) -> dict[str, Any]:
    """验证当时采用的记录快照，供既有路线查证。"""
    return {
        "id": row.get("id"),
        "设备编号": row.get("设备编号"),
        "记录时间": row.get("记录时间"),
        "经纬度": row.get("经纬度"),
        "定位批次": row.get("定位批次"),
        "数据来源": row.get("数据来源"),
        "佐证标记": row.get("佐证标记"),
    }


def _parse_designated(text: Any) -> set[str] | None:
    """处置单核定的可验证片段；空或「全部」表示不限定。"""
    value = str(text or "").strip()
    if not value or value in ("全部", "所有", "全程"):
        return None
    parts = re.split(r"[,，、;；\s]+", value)
    return {part for part in parts if part}


def _resolve_order(
    individual: str, order_no: str | None
) -> tuple[dict[str, Any] | None, str | None]:
    orders = [
        row for row in store.rows("discrepancy_order")
        if str(row.get("追踪个体", "")).strip() == individual
    ]
    if order_no:
        order = next(
            (row for row in orders if str(row.get("处置单号", "")) == str(order_no).strip()),
            None,
        )
        if order is None:
            return None, f"未找到追踪个体 {individual} 的疑点处置单 {order_no}"
    else:
        active = [row for row in orders if row.get("status") in ("已受理", "补采中")]
        if not active:
            if orders:
                return None, "疑点处置单尚未受理，需研究员先受理断点"
            return None, f"追踪个体 {individual} 没有疑点处置单，请先登记并受理"
        order = active[-1]
    status = str(order.get("status", ""))
    if status == "待受理":
        return None, f"疑点处置单 {order.get('处置单号')} 尚未受理，需研究员先受理断点"
    if status == "已办结":
        return None, f"疑点处置单 {order.get('处置单号')} 已办结，不再受理验证"
    return order, None


def _ledger(route: dict[str, Any]) -> dict[str, Any]:
    return route.setdefault(
        "验证台账", {"已验证距离": 0.0, "已计记录": [], "历史": []}
    )


def verify_route(
    route_id: int,
    order_no: str | None = None,
    operator: str | None = None,
    role: str | None = None,
) -> tuple[dict[str, Any], int]:
    """验证接口：读取疑点处置单，回执区分具备证据的候选片段与本次签认的距离。"""
    route = store.find("migration_track", int(route_id))
    if route is None:
        return {"ok": False, "error": f"迁徙路径 {route_id} 不存在或已归档"}, 404
    if str(role or "").strip() != "研究员":
        return {"ok": False, "error": "验证须由研究员提交，请说明操作角色"}, 400
    if route.get("status") == "待绘制":
        return {"ok": False, "error": "路线尚未绘制，不能提交验证"}, 400
    individual = str(route.get("追踪个体", "")).strip()
    if not individual:
        return {"ok": False, "error": "路线缺少追踪个体，无法归集位置证据"}, 400
    order, error = _resolve_order(individual, order_no)
    if error:
        return {"ok": False, "error": error}, 400
    assert order is not None

    included, excluded = collect_individual_records(individual)
    segments, gaps = split_segments(included)
    ledger = _ledger(route)
    verified_ids = {int(rid) for rid in ledger.get("已计记录", [])}
    designated = _parse_designated(order.get("可验证片段"))
    operator_name = str(operator or "").strip() or "研究员"

    segment_infos: list[dict[str, Any]] = []
    new_distance = 0.0
    newly_counted: list[dict[str, Any]] = []
    duplicate_records = 0
    signed_names: list[str] = []
    for index, segment in enumerate(segments, start=1):
        info = _segment_info(index, segment)
        name = info["片段"]
        allowed = designated is None or name in designated
        info["在处置单范围内"] = allowed
        info["本次签认"] = False
        info["本次签认距离"] = 0.0
        if not info["具备证据"]:
            info["说明"] = "缺位置证据，需研究员提交标记"
        elif not allowed:
            info["说明"] = "不在处置单核定的可验证片段内"
        else:
            _, pairs = _segment_pairs(segment)
            segment_new = 0.0
            for first, second, km in pairs:
                if int(first.get("id", 0)) in verified_ids and int(second.get("id", 0)) in verified_ids:
                    continue  # 同一份位置证据重复提交只算一次
                segment_new += km
            for row in segment:
                rid = int(row.get("id", 0))
                if rid in verified_ids:
                    duplicate_records += 1
                else:
                    verified_ids.add(rid)
                    newly_counted.append(row)
            info["本次签认"] = True
            info["本次签认距离"] = round(segment_new, 2)
            info["说明"] = (
                f"本次签认 {segment_new:.2f} 公里"
                if segment_new > 0
                else "此前已签认，重复证据不再计入"
            )
            new_distance += segment_new
            signed_names.append(name)
        segment_infos.append(info)

    # 断点与补采进度：迟到的补采点未到位时，断点间隔不计入已验证距离
    task = order.get("补采任务") if isinstance(order.get("补采任务"), dict) else None
    gap_infos = [
        {
            "断点时段": f"{_fmt(gap['开始'])}~{_fmt(gap['结束'])}",
            "缺点数": gap["缺点数"],
            "补采状态": (task or {}).get("状态", "未发起"),
        }
        for gap in gaps
    ]
    missing_now = sum(gap["缺点数"] for gap in gaps)
    uploading = missing_now if task and task.get("状态") == "补采中" else 0
    if task:
        expected = int(task.get("应补点数", 0) or 0)
        task["已收点数"] = max(expected - missing_now, 0)
        if expected and missing_now == 0:
            task["状态"] = "已收齐"

    candidates = [info for info in segment_infos if info["具备证据"]]
    lacking = [info["片段"] for info in segment_infos if not info["具备证据"]]
    if gap_infos:
        next_step = "、".join(
            f"{gap['断点时段']}（缺{gap['缺点数']}个位置点）" for gap in gap_infos
        )
    elif lacking:
        next_step = f"连续性已满足，{ '、'.join(lacking) }尚缺位置证据"
    else:
        next_step = "无"

    all_evidence = bool(segment_infos) and not lacking
    full_verified = all_evidence and not gap_infos
    if full_verified:
        route["status"] = "已验证"
        route["pending"] = False
        scope = "全程路线已验证，值班员可凭处置单办结"
    elif gap_infos:
        scope = (
            f"本次可办理{ '、'.join(signed_names) or '无新签认片段'}；"
            f"尚有{len(gap_infos)}处断点待补采，到位后可继续办理余下片段或全程路线"
        )
    else:
        scope = "连续性已满足，待研究员为剩余片段补充佐证后再次提交验证"

    ledger["已验证距离"] = float(ledger.get("已验证距离", 0.0)) + new_distance
    ledger["已计记录"] = sorted(verified_ids)
    route["迁徙距离"] = f"{ledger['已验证距离']:.2f}公里"
    history = ledger.setdefault("历史", [])
    history.append({
        "序号": len(history) + 1,
        "时间": datetime.now().isoformat(timespec="seconds"),
        "操作人": operator_name,
        "处置单号": order.get("处置单号"),
        "本次签认距离": round(new_distance, 2),
        "签认片段": signed_names,
        "采用记录": [_snapshot(row) for row in newly_counted],
        "重复证据忽略": duplicate_records,
    })

    receipt = {
        "ok": True,
        "route_id": route.get("id"),
        "追踪个体": individual,
        "处置单号": order.get("处置单号"),
        "处置单状态": order.get("status"),
        "操作人": operator_name,
        "本次签认距离": round(new_distance, 2),
        "本次签认片段": signed_names,
        "累计已验证距离": round(ledger["已验证距离"], 2),
        "候选片段": candidates,
        "缺证据片段": lacking,
        "待补断点": gap_infos,
        "上传中补采点": uploading,
        "接下来该补": next_step,
        "可继续办理范围": scope,
        "排除记录": [
            {
                "id": row.get("id"),
                "设备编号": row.get("设备编号"),
                "记录时间": row.get("记录时间"),
                "原因": reason,
            }
            for row, reason in excluded
        ],
        "重复证据忽略": duplicate_records,
        "路线状态": route.get("status"),
        "message": (
            f"本次签认{round(new_distance, 2)}公里"
            f"（{ '、'.join(signed_names) if signed_names else '无新签认片段'}），"
            f"累计已验证{round(ledger['已验证距离'], 2)}公里；接下来该补：{next_step}"
        ),
    }
    return receipt, 200


def evidence_view(route_id: int) -> tuple[dict[str, Any], int]:
    """证据视图：按定位批次核定疑点，列出片段、断点、排除记录与处置单。"""
    route = store.find("migration_track", int(route_id))
    if route is None:
        return {"ok": False, "error": f"迁徙路径 {route_id} 不存在或已归档"}, 404
    individual = str(route.get("追踪个体", "")).strip()
    included, excluded = collect_individual_records(individual)
    segments, gaps = split_segments(included)
    ledger = _ledger(route)
    orders = [
        {
            "处置单号": row.get("处置单号"),
            "status": row.get("status"),
            "断点时段": row.get("断点时段"),
            "可验证片段": row.get("可验证片段"),
            "受理研究员": row.get("受理研究员"),
            "值班员": row.get("值班员"),
            "补采任务": row.get("补采任务"),
        }
        for row in store.rows("discrepancy_order")
        if str(row.get("追踪个体", "")).strip() == individual
    ]
    segment_views = []
    for index, segment in enumerate(segments, start=1):
        info = _segment_info(index, segment)
        info["记录"] = [
            {
                "id": row.get("id"),
                "记录时间": row.get("记录时间"),
                "经纬度": row.get("经纬度"),
                "定位批次": row.get("定位批次"),
                "数据来源": row.get("数据来源"),
                "佐证标记": row.get("佐证标记") or "",
            }
            for row in segment
        ]
        segment_views.append(info)
    return {
        "ok": True,
        "route_id": route.get("id"),
        "追踪个体": individual,
        "路线状态": route.get("status"),
        "已验证距离": round(float(ledger.get("已验证距离", 0.0)), 2),
        "片段": segment_views,
        "断点": [
            {
                "断点时段": f"{_fmt(gap['开始'])}~{_fmt(gap['结束'])}",
                "缺点数": gap["缺点数"],
            }
            for gap in gaps
        ],
        "排除记录": [
            {
                "id": row.get("id"),
                "设备编号": row.get("设备编号"),
                "记录时间": row.get("记录时间"),
                "定位批次": row.get("定位批次"),
                "原因": reason,
            }
            for row, reason in excluded
        ],
        "处置单": orders,
        "验证历史": ledger.get("历史", []),
    }, 200


def verification_history(route_id: int) -> tuple[dict[str, Any], int]:
    """查证接口：既有路线可回看每次验证当时采用的记录。"""
    route = store.find("migration_track", int(route_id))
    if route is None:
        return {"ok": False, "error": f"迁徙路径 {route_id} 不存在或已归档"}, 404
    ledger = _ledger(route)
    return {
        "ok": True,
        "route_id": route.get("id"),
        "追踪个体": route.get("追踪个体"),
        "路线状态": route.get("status"),
        "累计已验证距离": round(float(ledger.get("已验证距离", 0.0)), 2),
        "历史": ledger.get("历史", []),
    }, 200


def route_fully_verified(route: dict[str, Any] | None) -> tuple[bool, str]:
    """处置单办结前核对：路线须已全程验证。"""
    if route is None:
        return False, "未找到关联路线"
    if route.get("status") == "已验证":
        return True, "路线已全程验证"
    return False, f"路线当前状态为{route.get('status')}，尚未全程验证"


def find_route_for_order(order: dict[str, Any]) -> dict[str, Any] | None:
    linked = str(order.get("关联路线", "") or "").strip()
    if linked.isdigit():
        route = store.find("migration_track", int(linked))
        if route is not None:
            return route
    individual = str(order.get("追踪个体", "")).strip()
    matches = [
        row for row in store.rows("migration_track")
        if str(row.get("追踪个体", "")).strip() == individual
    ]
    return matches[-1] if matches else None


def expected_missing_points(order: dict[str, Any]) -> int:
    """发起补采时核定应补点数：取与处置单断点时段重叠的断点缺点数。"""
    individual = str(order.get("追踪个体", "")).strip()
    included, _ = collect_individual_records(individual)
    _, gaps = split_segments(included)
    if not gaps:
        return 0
    window = _parse_window(order.get("断点时段"))
    if window is None:
        return sum(gap["缺点数"] for gap in gaps)
    start, end = window
    overlapped = [
        gap["缺点数"] for gap in gaps
        if gap["开始"] <= end and gap["结束"] >= start
    ]
    return sum(overlapped) if overlapped else sum(gap["缺点数"] for gap in gaps)


def _parse_window(text: Any) -> tuple[datetime, datetime] | None:
    """解析「2026-09-03 10:00-12:00」这类断点时段。"""
    value = str(text or "").strip()
    if not value:
        return None
    match = re.search(
        r"(\d{4}[-/]\d{1,2}[-/]\d{1,2})\s+(\d{1,2}:\d{2})"
        r"(?::\d{2})?\s*[-~—至]+\s*"
        r"(?:(\d{4}[-/]\d{1,2}[-/]\d{1,2})\s+)?(\d{1,2}:\d{2})",
        value,
    )
    if not match:
        return None
    date1, time1, date2, time2 = match.groups()
    start = parse_time(f"{date1} {time1}")
    end = parse_time(f"{date2 or date1} {time2}")
    if start is None or end is None:
        return None
    return start, end
