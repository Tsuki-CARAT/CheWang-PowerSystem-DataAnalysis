"""Offline regression tests. Only real domain metadata, no mocked query output."""
import re
import unittest

from domain import catalog, DISTRICTS, METRICS, ROOT, STREETS
from resolver import parse_slot, QueryError, resolve


def required_questions():
    book = (ROOT / "任务书.md").read_text(encoding="utf-8-sig")
    return re.findall("“([^”]+)”", book.split("### 3.8")[1].split("## 四、")[0])


class ResolverTests(unittest.TestCase):
    def check(self, text, **expected):
        actual = resolve(text, {}, {})
        self.assertEqual({k: actual[k] for k in expected}, expected, text)

    def test_task_book_verbatim(self):
        questions = required_questions()
        self.assertEqual(len(questions), 9)
        expected = [
            dict(metric="pile_count", intent="aggregate"),
            dict(metric="grid_with_pile_count", intent="aggregate"),
            dict(metric="pile_count", intent="rank", top=5, rank_street=False),
            dict(metric="energy_kwh", intent="rank", top=10, rank_street=True),
            dict(metric="load_ratio", areas=["杨浦区"]),
            dict(metric="load_ratio", threshold={"op": ">", "ratio": .01}),
            dict(metric="charge_load", slot=72),
            dict(metric="energy_kwh", week=True),
            dict(metric="pile_count", areas=["浦东新区", "杨浦区"], intent="compare"),
        ]
        for text, params in zip(questions, expected, strict=True):
            with self.subTest(text=text):
                self.check(text, **params)

    def test_actual_catalog(self):
        tables = catalog()
        self.assertEqual(len(tables), 18)
        self.assertEqual(tables["ads_kpi"]["columns"]["dt"], "CHAR(8)")
        self.assertEqual(tables["rt_rule_config"]["columns"]["threshold"], "DECIMAL(16,8)")
        for m in METRICS.values():
            self.assertTrue(any(m.column in t["columns"] for t in tables.values()))
        self.assertIn("charge_load_kw", tables["ads_region_series"]["columns"])

    def test_every_street_and_district(self):
        for district in DISTRICTS:
            self.check(district + "的桩数", areas=[district], street=None)
        for name, s in STREETS.items():
            with self.subTest(name=name):
                self.check(name + "桩数", areas=[s.district], street=name, street_id=s.code,
                           metric="pile_count", ranking=False)
                self.check(s.district + name + "的负荷曲线", areas=[s.district], street=name)
        self.check("宝山路街道用电量", areas=["静安区"])
        self.check("桃浦镇的桩数", street_id="06004", areas=["普陀区"])
        self.check("定位到杨浦区长海路街道18点", intent="jump", street_id="07011", slot=72)

    def test_aggregate_variants(self):
        for text in ("全市有桩网格数", "有充电桩的网格有多少个", "上海有多少个网格装有充电桩",
                     "多少个网格有充电桩", "设有充电桩的网格数量"):
            self.check(text, metric="grid_with_pile_count")
        self.check("正常充电桩有几根", metric="normal_pile_count")
        self.check("上海有多少个网格", metric="grid_count")
        self.check("全市日均充电功率", metric="avg_load_kw")
        self.check("充电桩额定容量", metric="capacity_kw")
        self.check("浦东与杨浦哪个区桩多", intent="compare", areas=["浦东新区", "杨浦区"])

    def test_dates_and_slots(self):
        for q in ("18点", "18 点", "十八点", "下午六点", "１７：４５", "第七十二时段", "slot = 72"):
            self.assertEqual(parse_slot(q), 72, q)
        for s in range(1, 97):
            self.assertEqual(parse_slot(f"{(s-1)//4:02d}:{(s-1)%4*15:02d}"), s)
        self.check("2026-09-07 18:00 负荷", dt="2026-09-07", slot=73)
        self.check("九月六日十八点负荷", dt="2026-09-06", slot=72)
        self.check("全天快照桩数", slot=0)
        self.check("slot 0 充电量", slot=0)
        self.check("网格92_131日充电量", grid="92_131", dt=None, explicit_dt=False, metric="energy_kwh")
        self.check("网格92_131 9月6日充电量", grid="92_131", dt="2026-09-06", metric="energy_kwh")
        self.check("网格100_119 18点负荷", grid="100_119", slot=72)

    def test_rank_variants(self):
        for q in ("充电桩最多的五个区", "桩数排名前五的行政区", "按桩数排名前5的区", "充电桩TOP 5个区"):
            self.check(q, rank_street=False, top=5, ranking=True)
        self.check("全市各区桩数排名", top=16)
        self.check("杨浦区日充电量最高的街道", top=1, rank_street=True, areas=["杨浦区"])
        self.check("街道日充电量前十名", top=10, rank_street=True)
        self.check("电量最高的30个街道", top=20, capped=True)

    def test_thresholds(self):
        for phrase, op, value in (("大于百分之一", ">", .01), ("不超过1％", "<=", .01),
                                  ("1%以上", ">=", .01), ("≥0.5%", ">=", .005),
                                  ("低于百分之一点五", "<", .015), ("等于0%", "=", 0)):
            self.check("负载率" + phrase + "的网格有几个", threshold=dict(op=op, ratio=value))

    def test_reject_ambiguous_scopes(self):
        for q in ("杨浦区桃浦镇负荷", "不存在镇桩数", "北京市充电量", "未知街道桩数", "全市17:13负荷",
                  "9月2日和9月3日的电量", "slot97负荷", "18点和19点负荷", "前0个区桩数",
                  "负载率超过1的网格数量", "负载率1%到2%的网格有几个", "实时负荷与预测对比",
                  "某网格的桩数", "杨浦区桩数与电量", "9月33日电量", "查询无桩网格数量"):
            with self.subTest(text=q), self.assertRaises(QueryError) as caught:
                resolve(q, {}, {})
            self.assertEqual(caught.exception.status, "clarify")
        with self.assertRaises(QueryError) as caught:
            resolve("2026-10-01全市用电量", {}, {})
        self.assertEqual(caught.exception.status, "empty")

    def test_follow_up(self):
        previous = resolve("杨浦区9月6日18点充电负荷", {}, {})
        current = resolve("浦东新区呢", {}, previous)
        self.assertEqual((current["areas"], current["slot"], current["metric"], current["dt"]),
                         (["浦东新区"], 72, "charge_load", "2026-09-06"))
        self.assertEqual(resolve("再看全天负荷", {}, current)["slot"], 0)
        self.assertFalse(resolve("全市桩数", {}, previous)["areas"])
        self.assertIsNone(resolve("全市桩数", {}, previous)["slot"])


if __name__ == "__main__":
    unittest.main()
