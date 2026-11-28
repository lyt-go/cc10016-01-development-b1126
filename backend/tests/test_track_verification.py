"""迁徙路线验证验收测试：疑点处置单 + 佩戴期隔离 + 证据签认回执。

验收场景（与需求逐条对应）：
  - 同一台设备两个佩戴期：换绑后第一条记录不得拼进前一个个体的路线；
  - 10时至12时缺两个位置点：第一段有现场佐证，补采点仍在上传时研究员再次提交验证，
    回执须说明本次能验证哪段、接下来该补哪段；
  - 无法证实连续性的间隔不得计入已验证迁徙距离；
  - 同一份位置证据重复提交只算一次，不得增加已验证距离；
  - 既有已验证路线查证时仍能看到验证当时采用的记录；
  - 值班员凭处置单领取补采，再按回执接着办理可验证片段或全程路线。

运行方式：python3 backend/tests/test_track_verification.py
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

# 将backend加入搜索路径
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services import service_for
from app.services.track_verification import (
    evidence_view,
    haversine_km,
    verification_history,
    verify_route,
)

DEVICE = "TRAC-7777"
INDIVIDUAL_A = "测试个体甲"
INDIVIDUAL_B = "测试个体乙"
ORDER_NO = "YD-TEST-7777"
DAY = "2026-11-01"

# 第一段四个点（06:00-09:00），第二段两个点（12:00、13:00），10时至12时缺两个位置点
SEGMENT1_COORDS = [
    ("40.00,80.00", "06:00"),
    ("40.02,80.01", "07:00"),
    ("40.04,80.02", "08:00"),
    ("40.06,80.03", "09:00"),
]
SEGMENT2_COORDS = [
    ("40.09,80.06", "12:00"),
    ("40.11,80.07", "13:00"),
]
SUPPLEMENT_COORDS = [
    ("40.07,80.04", "10:00"),
    ("40.08,80.05", "11:00"),
]
AFTER_REBIND_COORDS = [
    ("40.30,80.20", "15:00"),
    ("40.32,80.21", "16:00"),
]


def _segment_distance(coords):
    """按时间顺序累加相邻点球面距离（不四舍五入，供容差比对）。"""
    total = 0.0
    for index in range(len(coords) - 1):
        lat1, lng1 = (float(x) for x in coords[index][0].split(","))
        lat2, lng2 = (float(x) for x in coords[index + 1][0].split(","))
        total += haversine_km((lat1, lng1), (lat2, lng2))
    return total


FULL_COORDS = SEGMENT1_COORDS + SUPPLEMENT_COORDS + SEGMENT2_COORDS


class TestTrackVerificationAcceptance(unittest.TestCase):
    """按验收脚本顺序执行：受理→标记→换绑→验证→补采→再验证→办结。"""

    @classmethod
    def setUpClass(cls):
        cls.device_svc = service_for("tracking_device")
        cls.loc_svc = service_for("location_record")
        cls.track_svc = service_for("migration_track")
        cls.order_svc = service_for("discrepancy_order")

        device, missing = cls.device_svc.create_entry({
            "设备编号": DEVICE,
            "设备类型": "GPS项圈",
            "佩戴对象": INDIVIDUAL_A,
            "信号频率": "1小时",
            "电池续航": "正常",
            "部署日期": f"{DAY} 06:00",
            "负责人": "值班员小周",
            "备注说明": "验收设备",
        })
        assert not missing, missing
        cls.device_id = device["id"]

        cls.segment1_ids = []
        for coord, hhmm in SEGMENT1_COORDS:
            row, _ = cls.loc_svc.create_entry({
                "设备编号": DEVICE,
                "经纬度": coord,
                "海拔高度": "3000",
                "移动速度": "3.0",
                "温度读数": "-2",
                "记录时间": f"{DAY} {hhmm}",
                "数据来源": "常规回传",
                "定位批次": "PL-T01",
                "备注说明": "第一段",
            })
            cls.segment1_ids.append(row["id"])
        cls.segment2_ids = []
        for coord, hhmm in SEGMENT2_COORDS:
            row, _ = cls.loc_svc.create_entry({
                "设备编号": DEVICE,
                "经纬度": coord,
                "海拔高度": "3000",
                "移动速度": "3.0",
                "温度读数": "-2",
                "记录时间": f"{DAY} {hhmm}",
                "数据来源": "常规回传",
                "定位批次": "PL-T02",
                "备注说明": "第二段",
            })
            cls.segment2_ids.append(row["id"])

        route, missing = cls.track_svc.create_entry({
            "追踪个体": INDIVIDUAL_A,
            "起点区域": "(40.00,80.00)",
            "途经区域": "(40.06,80.03)",
            "终点区域": "(40.11,80.07)",
            "迁徙距离": "待核定",
            "记录人": "研究员小林",
            "记录时段": DAY,
            "备注说明": "验收路线",
        })
        assert not missing, missing
        cls.route_id = route["id"]
        entry, message = cls.track_svc.run_action(cls.route_id, "绘制路线")
        assert entry is not None, message

        order, missing = cls.order_svc.create_entry({
            "处置单号": ORDER_NO,
            "追踪个体": INDIVIDUAL_A,
            "关联路线": str(cls.route_id),
            "断点时段": f"{DAY} 10:00-12:00",
            "疑点类型": "轨迹断点",
            "受理研究员": "",
            "可验证片段": "",
            "值班员": "",
            "备注说明": "10时至12时缺两个位置点",
        })
        assert not missing, missing
        cls.order_id = order["id"]

    def test_01_研究员受理断点并核定可验证片段(self):
        """值班员不能受理；研究员受理后处置单记录可验证片段。"""
        entry, message = self.order_svc.run_action(
            self.order_id, "受理断点",
            {"role": "值班员", "operator": "值班员小周"},
        )
        self.assertIsNone(entry)
        self.assertIn("研究员", message)

        entry, message = self.order_svc.run_action(
            self.order_id, "受理断点",
            {"role": "研究员", "operator": "研究员小林", "segments": "全部"},
        )
        self.assertIsNotNone(entry, message)
        self.assertEqual(entry["status"], "已受理")
        self.assertEqual(entry["受理研究员"], "研究员小林")
        self.assertEqual(entry["可验证片段"], "全部")

    def test_02_研究员在位置记录提交标记(self):
        """第一段四个点提交现场佐证；同一证据重复标记只记一次。"""
        for record_id in self.segment1_ids:
            entry, message = self.loc_svc.run_action(
                record_id, "提交标记",
                {"role": "研究员", "operator": "研究员小林", "mark_type": "现场佐证"},
            )
            self.assertIsNotNone(entry, message)
            self.assertEqual(entry["佐证标记"], "现场佐证")
        first = self.segment1_ids[0]
        entry, message = self.loc_svc.run_action(
            first, "提交标记",
            {"role": "研究员", "operator": "研究员小林", "mark_type": "现场佐证"},
        )
        self.assertIsNotNone(entry)
        self.assertIn("重复", message)
        self.assertEqual(len(entry["标记日志"]), 1)
        # 非研究员不能提交标记
        entry, message = self.loc_svc.run_action(
            first, "提交标记", {"role": "值班员", "operator": "值班员小周"},
        )
        self.assertIsNone(entry)

    def test_03_设备换绑后产生新个体记录(self):
        """同一台设备换绑佩戴对象，此后记录归属新个体。"""
        entry, message = self.device_svc.run_action(
            self.device_id, "换绑佩戴",
            {"new_wearer": INDIVIDUAL_B, "time": f"{DAY} 14:00"},
        )
        self.assertIsNotNone(entry, message)
        self.assertEqual(entry["佩戴对象"], INDIVIDUAL_B)
        self.assertEqual(len(entry["佩戴期"]), 2)

        cls = type(self)
        cls.after_rebind_ids = []
        for coord, hhmm in AFTER_REBIND_COORDS:
            row, _ = cls.loc_svc.create_entry({
                "设备编号": DEVICE,
                "经纬度": coord,
                "海拔高度": "2800",
                "移动速度": "4.0",
                "温度读数": "0",
                "记录时间": f"{DAY} {hhmm}",
                "数据来源": "常规回传",
                "定位批次": "PL-T03",
                "备注说明": "换绑后记录",
            })
            cls.after_rebind_ids.append(row["id"])

    def test_04_证据视图按定位批次核定疑点(self):
        """换绑后的第一条记录没有入旧路线；断点与片段按批次呈现。"""
        view, status = evidence_view(self.route_id)
        self.assertEqual(status, 200)
        self.assertEqual(len(view["片段"]), 2)
        self.assertEqual(len(view["断点"]), 1)
        self.assertEqual(view["断点"][0]["缺点数"], 2)
        self.assertIn("PL-T01", view["片段"][0]["批次"])
        self.assertIn("PL-T02", view["片段"][1]["批次"])
        all_ids = {rid for seg in view["片段"] for rid in seg["记录ids"]}
        first_after_rebind = self.after_rebind_ids[0]
        self.assertNotIn(first_after_rebind, all_ids)
        self.assertNotIn(self.after_rebind_ids[1], all_ids)
        excluded_ids = [item["id"] for item in view["排除记录"]]
        self.assertIn(first_after_rebind, excluded_ids)
        reason = next(
            item["原因"] for item in view["排除记录"] if item["id"] == first_after_rebind
        )
        self.assertIn(INDIVIDUAL_B, reason)

    def test_05_验证回执区分候选片段与本次签认距离(self):
        """第一段有佐证可签认；断点间隔不计入已验证距离。"""
        receipt, status = verify_route(
            self.route_id, order_no=ORDER_NO, operator="研究员小林", role="研究员",
        )
        self.assertEqual(status, 200)
        expected = _segment_distance(SEGMENT1_COORDS)
        self.assertAlmostEqual(receipt["本次签认距离"], expected, delta=0.01)
        self.assertEqual(receipt["本次签认片段"], ["片段1"])
        self.assertAlmostEqual(receipt["累计已验证距离"], expected, delta=0.01)
        self.assertEqual(len(receipt["候选片段"]), 1)
        self.assertEqual(receipt["缺证据片段"], ["片段2"])
        self.assertEqual(len(receipt["待补断点"]), 1)
        self.assertEqual(receipt["待补断点"][0]["缺点数"], 2)
        self.assertNotEqual(receipt["接下来该补"], "无")
        self.assertIn("断点", receipt["可继续办理范围"])
        excluded_ids = [item["id"] for item in receipt["排除记录"]]
        self.assertIn(self.after_rebind_ids[0], excluded_ids)
        # 断点未补，路线不能置为已验证
        self.assertEqual(receipt["路线状态"], "已绘制")

    def test_06_重复提交验证不增加已验证距离(self):
        """同一份位置证据重复提交只算一次。"""
        receipt, status = verify_route(
            self.route_id, order_no=ORDER_NO, operator="研究员小林", role="研究员",
        )
        self.assertEqual(status, 200)
        self.assertEqual(receipt["本次签认距离"], 0)
        self.assertEqual(receipt["重复证据忽略"], len(self.segment1_ids))
        self.assertAlmostEqual(
            receipt["累计已验证距离"], _segment_distance(SEGMENT1_COORDS), delta=0.01,
        )

    def test_07_值班员凭处置单领取补采(self):
        """研究员不能发起补采；值班员领取后核定应补两点。"""
        entry, message = self.order_svc.run_action(
            self.order_id, "发起补采",
            {"role": "研究员", "operator": "研究员小林"},
        )
        self.assertIsNone(entry)
        self.assertIn("值班员", message)

        entry, message = self.order_svc.run_action(
            self.order_id, "发起补采",
            {"role": "值班员", "operator": "值班员小周"},
        )
        self.assertIsNotNone(entry, message)
        self.assertEqual(entry["status"], "补采中")
        self.assertEqual(entry["值班员"], "值班员小周")
        self.assertEqual(entry["补采任务"]["应补点数"], 2)
        self.assertEqual(entry["补采任务"]["状态"], "补采中")

    def test_08_补采点仍在上传时再次验证(self):
        """回执告诉值班员：本次只能签认已有的第一段，接下来补10时至12时断点。"""
        receipt, status = verify_route(
            self.route_id, order_no=ORDER_NO, operator="研究员小林", role="研究员",
        )
        self.assertEqual(status, 200)
        self.assertEqual(receipt["本次签认距离"], 0)
        self.assertEqual(receipt["上传中补采点"], 2)
        self.assertEqual(len(receipt["待补断点"]), 1)
        self.assertEqual(receipt["待补断点"][0]["补采状态"], "补采中")
        self.assertNotEqual(receipt["接下来该补"], "无")
        self.assertIn("补采", receipt["可继续办理范围"])
        self.assertEqual(receipt["路线状态"], "已绘制")

    def test_09_补采到位后验证全程路线(self):
        """补采点到达并标记后，断点间隔计入，全程路线验证通过。"""
        supplement_ids = []
        for coord, hhmm in SUPPLEMENT_COORDS:
            row, _ = self.loc_svc.create_entry({
                "设备编号": DEVICE,
                "经纬度": coord,
                "海拔高度": "3000",
                "移动速度": "3.0",
                "温度读数": "-2",
                "记录时间": f"{DAY} {hhmm}",
                "数据来源": "补采",
                "定位批次": "PL-T04",
                "备注说明": "补采点",
            })
            supplement_ids.append(row["id"])
            entry, message = self.loc_svc.run_action(
                row["id"], "提交标记",
                {"role": "研究员", "operator": "研究员小林", "mark_type": "补采佐证"},
            )
            assert entry is not None, message

        receipt, status = verify_route(
            self.route_id, order_no=ORDER_NO, operator="研究员小林", role="研究员",
        )
        self.assertEqual(status, 200)
        full = _segment_distance(FULL_COORDS)
        signed_before = _segment_distance(SEGMENT1_COORDS)
        self.assertAlmostEqual(receipt["本次签认距离"], full - signed_before, delta=0.01)
        self.assertAlmostEqual(receipt["累计已验证距离"], full, delta=0.01)
        self.assertEqual(receipt["待补断点"], [])
        self.assertEqual(receipt["接下来该补"], "无")
        self.assertEqual(receipt["路线状态"], "已验证")
        self.assertIn("办结", receipt["可继续办理范围"])
        order = self.order_svc.get_entry(self.order_id)
        self.assertEqual(order["补采任务"]["状态"], "已收齐")
        self.assertEqual(order["补采任务"]["已收点数"], 2)

    def test_10_全程验证后重复证据仍只算一次(self):
        receipt, status = verify_route(
            self.route_id, order_no=ORDER_NO, operator="研究员小林", role="研究员",
        )
        self.assertEqual(status, 200)
        self.assertEqual(receipt["本次签认距离"], 0)
        self.assertEqual(receipt["重复证据忽略"], 8)
        self.assertAlmostEqual(receipt["累计已验证距离"], _segment_distance(FULL_COORDS), delta=0.01)

    def test_11_查证时能看到验证当时采用的记录(self):
        """每次验证的快照都在台账里，含记录时间、经纬度与定位批次。"""
        history, status = verification_history(self.route_id)
        self.assertEqual(status, 200)
        self.assertEqual(len(history["历史"]), 5)
        first = history["历史"][0]
        self.assertEqual(
            sorted(item["id"] for item in first["采用记录"]),
            sorted(self.segment1_ids),
        )
        for item in first["采用记录"]:
            self.assertTrue(item["记录时间"])
            self.assertTrue(item["经纬度"])
            self.assertEqual(item["定位批次"], "PL-T01")
        fourth = history["历史"][3]
        adopted_batches = {item["定位批次"] for item in fourth["采用记录"]}
        self.assertIn("PL-T04", adopted_batches)

    def test_12_路线全程验证后值班员办结处置单(self):
        entry, message = self.order_svc.run_action(
            self.order_id, "办结处置",
            {"role": "值班员", "operator": "值班员小周"},
        )
        self.assertIsNotNone(entry, message)
        self.assertEqual(entry["status"], "已办结")
        # 办结后不再受理验证
        receipt, status = verify_route(
            self.route_id, order_no=ORDER_NO, operator="研究员小林", role="研究员",
        )
        self.assertEqual(status, 400)
        self.assertIn("已办结", receipt["error"])


class TestVerificationGuards(unittest.TestCase):
    """角色与处置单的前置校验。"""

    @classmethod
    def setUpClass(cls):
        cls.track_svc = service_for("migration_track")
        cls.order_svc = service_for("discrepancy_order")
        cls.loc_svc = service_for("location_record")
        cls.device_svc = service_for("tracking_device")

    def _new_route(self, individual):
        route, _ = self.track_svc.create_entry({
            "追踪个体": individual,
            "起点区域": "甲地",
            "途经区域": "乙地",
            "终点区域": "丙地",
            "迁徙距离": "待核定",
            "记录人": "研究员小林",
            "记录时段": DAY,
            "备注说明": "",
        })
        self.track_svc.run_action(route["id"], "绘制路线")
        return route["id"]

    def test_verify_requires_researcher(self):
        route_id = self._new_route("无单个体甲")
        receipt, status = verify_route(route_id, operator="值班员小周", role="值班员")
        self.assertEqual(status, 400)
        self.assertIn("研究员", receipt["error"])

    def test_verify_requires_accepted_order(self):
        route_id = self._new_route("无单个体乙")
        receipt, status = verify_route(route_id, operator="研究员小林", role="研究员")
        self.assertEqual(status, 400)
        self.assertIn("处置单", receipt["error"])

    def test_verify_rejects_undrawn_route(self):
        route, _ = self.track_svc.create_entry({
            "追踪个体": "无单个体丙",
            "起点区域": "甲地",
            "途经区域": "乙地",
            "终点区域": "丙地",
            "迁徙距离": "待核定",
            "记录人": "研究员小林",
            "记录时段": DAY,
            "备注说明": "",
        })
        receipt, status = verify_route(route["id"], operator="研究员小林", role="研究员")
        self.assertEqual(status, 400)
        self.assertIn("绘制", receipt["error"])

    def test_designated_segments_scope(self):
        """处置单核定片段2时，片段1即使有佐证也不签认。"""
        device, _ = self.device_svc.create_entry({
            "设备编号": "TRAC-8888",
            "设备类型": "GPS项圈",
            "佩戴对象": "核定个体",
            "信号频率": "1小时",
            "电池续航": "正常",
            "部署日期": f"{DAY} 06:00",
            "负责人": "值班员小周",
            "备注说明": "",
        })
        record_ids = []
        for coord, hhmm in (
            ("41.00,81.00", "06:00"), ("41.02,81.01", "07:00"),
            ("41.09,81.06", "12:00"), ("41.11,81.07", "13:00"),
        ):
            row, _ = self.loc_svc.create_entry({
                "设备编号": "TRAC-8888",
                "经纬度": coord,
                "海拔高度": "3000",
                "移动速度": "3.0",
                "温度读数": "-2",
                "记录时间": f"{DAY} {hhmm}",
                "数据来源": "常规回传",
                "定位批次": "PL-T88",
                "备注说明": "",
            })
            record_ids.append(row["id"])
        for record_id in record_ids[:2]:
            self.loc_svc.run_action(
                record_id, "提交标记",
                {"role": "研究员", "operator": "研究员小林", "mark_type": "现场佐证"},
            )
        route_id = self._new_route("核定个体")
        order, _ = self.order_svc.create_entry({
            "处置单号": "YD-TEST-8888",
            "追踪个体": "核定个体",
            "关联路线": str(route_id),
            "断点时段": f"{DAY} 10:00-12:00",
            "疑点类型": "轨迹断点",
            "受理研究员": "",
            "可验证片段": "",
            "值班员": "",
            "备注说明": "",
        })
        entry, message = self.order_svc.run_action(
            order["id"], "受理断点",
            {"role": "研究员", "operator": "研究员小林", "segments": "片段2"},
        )
        self.assertIsNotNone(entry, message)
        receipt, status = verify_route(
            route_id, order_no="YD-TEST-8888", operator="研究员小林", role="研究员",
        )
        self.assertEqual(status, 200)
        self.assertEqual(receipt["本次签认距离"], 0)
        self.assertEqual(receipt["候选片段"][0]["片段"], "片段1")
        self.assertFalse(receipt["候选片段"][0]["在处置单范围内"])
        # 未全程验证的处置单不能办结
        entry, message = self.order_svc.run_action(
            order["id"], "办结处置", {"role": "值班员", "operator": "值班员小周"},
        )
        self.assertIsNone(entry)
        self.assertIn("不能办结", message)


class TestSeedDemoScenario(unittest.TestCase):
    """随系统下发的演示数据：雪豹A路线、双佩戴期设备与10时至12时断点。"""

    def test_seed_evidence_view(self):
        view, status = evidence_view(4)
        self.assertEqual(status, 200)
        self.assertEqual(view["追踪个体"], "雪豹A")
        self.assertEqual(len(view["片段"]), 2)
        self.assertEqual(len(view["断点"]), 1)
        self.assertEqual(view["断点"][0]["缺点数"], 2)
        excluded_ids = [item["id"] for item in view["排除记录"]]
        self.assertIn(10, excluded_ids)  # 换绑岩羊B后的第一条记录
        all_ids = {rid for seg in view["片段"] for rid in seg["记录ids"]}
        self.assertNotIn(10, all_ids)
        self.assertNotIn(11, all_ids)
        self.assertEqual(len(view["处置单"]), 1)
        self.assertEqual(view["处置单"][0]["处置单号"], "YD-20260903-01")


def run_unittest():
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for cls in [
        TestTrackVerificationAcceptance,
        TestVerificationGuards,
        TestSeedDemoScenario,
    ]:
        suite.addTests(loader.loadTestsFromTestCase(cls))
    # unittest 默认按方法名排序执行，test_01..test_12 即验收脚本顺序
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(run_unittest())
