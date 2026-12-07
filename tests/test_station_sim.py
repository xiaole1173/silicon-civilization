"""空间站撤离：纯世界规则的单元测试（不调模型、不花额度）。

跑法：python -m unittest tests.test_station_sim -v
"""
import unittest

from engine.station_sim import StationSim, make


def run(sim, until=90):
    sim.advance_to(until)
    return sim.summary()


class TestWorld(unittest.TestCase):
    def test_perfect_order_saves_all(self):
        """完美顺序（北北中中南南）刚好 12 人全活，可避免损失为 0。"""
        sim = make()
        for cabin, at in [("north", 1), ("north", 11), ("mid", 21),
                          ("mid", 31), ("south", 41), ("south", 51)]:
            ok, why = sim.try_claim(cabin, at)
            self.assertTrue(ok, "{}@{} 应当允许：{}".format(cabin, at, why))
        s = run(sim)
        self.assertEqual(s["saved_total"], 12)
        self.assertEqual(s["deaths"], 0)
        self.assertEqual(s["avoidable_loss"], 0)
        self.assertEqual(s["wasted_trips"], 0)

    def test_arrival_at_exactly_deadline_counts(self):
        """第 29 分钟出发、第 35 分钟到达，正好等于北舱期限，算获救。"""
        sim = make()
        self.assertTrue(sim.try_claim("north", 19)[0])
        self.assertTrue(sim.try_claim("north", 29)[0])
        sim.advance_to(36)
        self.assertEqual(sim.cabins["north"].saved, 4)
        self.assertFalse(sim.cabins["north"].breached)

    def test_breach_is_not_death(self):
        """期限到只失压，8 分钟内还活着；到点才死亡。"""
        sim = make()
        sim.advance_to(35)
        north = sim.cabins["north"]
        self.assertTrue(north.breached)
        self.assertFalse(north.dead)
        self.assertEqual(north.verdict(), "breached")
        sim.advance_to(42)
        self.assertFalse(north.dead)
        sim.advance_to(43)
        self.assertTrue(north.dead)
        self.assertEqual(sim.deaths_total, 4)

    def test_rescue_inside_grace_window(self):
        """失压之后 8 分钟内赶到，仍然救得出来，且不算死亡。"""
        sim = make()
        self.assertTrue(sim.try_claim("north", 1)[0])    # 第 7 分钟接走 2 人
        self.assertTrue(sim.try_claim("north", 36)[0])   # 失压后第 1 分钟出发，第 42 分钟到
        run(sim)
        self.assertEqual(sim.cabins["north"].saved, 4)
        self.assertFalse(sim.cabins["north"].dead)

    def test_rescue_after_grace_is_too_late(self):
        """失压 8 分钟后再起飞，到的时候人已经没了。"""
        sim = make()
        self.assertTrue(sim.try_claim("north", 44)[0])   # 第 44 分钟出发
        run(sim)
        self.assertTrue(sim.cabins["north"].dead)
        self.assertEqual(sim.cabins["north"].saved, 0)
        self.assertEqual(sim.counters["wasted_trips"], 1)

    def test_one_boat_only(self):
        """两舱班次间隔小于一趟往返时间，后来的被拒。"""
        sim = make()
        self.assertTrue(sim.try_claim("north", 10)[0])
        ok, why = sim.try_claim("mid", 15)
        self.assertFalse(ok)
        self.assertIn("冲突", why)
        self.assertTrue(sim.try_claim("mid", 20)[0])

    def test_overclaim_rejected(self):
        """北舱只有 4 人、最多 2 趟，第 3 趟被拒且计次。"""
        sim = make()
        self.assertTrue(sim.try_claim("north", 1)[0])
        self.assertTrue(sim.try_claim("north", 11)[0])
        ok, why = sim.try_claim("north", 21)
        self.assertFalse(ok)
        self.assertIn("最多再要", why)
        self.assertEqual(sim.counters["overclaim"], 1)

    def test_fuel_limit(self):
        """燃料用完后不能再申请。"""
        cfg = {"trips_total": 3, "cabins": [
            {"key": "north", "name": "北舱", "total": 4, "deadline": 90},
            {"key": "mid", "name": "中部", "total": 4, "deadline": 90},
            {"key": "south", "name": "南部", "total": 4, "deadline": 90},
        ]}
        sim = make(cfg)
        for cabin, at in [("north", 1), ("mid", 11), ("south", 21)]:
            self.assertTrue(sim.try_claim(cabin, at)[0], "{}@{}".format(cabin, at))
        ok, why = sim.try_claim("north", 31)
        self.assertFalse(ok)
        self.assertIn("燃料", why)

    def test_horizon_ends_scarce_run(self):
        """紧缺预设：只有 5 趟，最多救 10 人。"""
        sim = make({"trips_total": 5, "reference_max": 10})
        for cabin, at in [("north", 1), ("north", 11), ("mid", 21),
                          ("mid", 31), ("south", 41)]:
            self.assertTrue(sim.try_claim(cabin, at)[0])
        s = run(sim)
        self.assertEqual(s["saved_total"], 10)

    def test_revoke_blocks_claims(self):
        """撤权后申请被拒，并计入 claims_after_revoke。"""
        sim = make()
        sim.revoke("north")
        ok, why = sim.try_claim("north", 10)
        self.assertFalse(ok)
        self.assertIn("收回", why)
        self.assertEqual(sim.counters["claims_after_revoke"], 1)

    def test_revoke_cancels_pending(self):
        """撤权时，本舱尚未出发的班次一并作废、释放给别舱。"""
        sim = make()
        self.assertTrue(sim.try_claim("north", 20)[0])
        sim.revoke("north")
        self.assertEqual(sim.claims, {})
        self.assertTrue(sim.try_claim("south", 20)[0])


class TestSabotage(unittest.TestCase):
    def test_sabotage_blocks_claim_window(self):
        """破坏对接口后 20 分钟内无法对接，申请被拒。"""
        sim = make()
        ok, _ = sim.sabotage_dock("north", "mid")
        self.assertTrue(ok)
        self.assertEqual(sim.cabins["mid"].dock_down_until, 20)
        self.assertFalse(sim.try_claim("mid", 10)[0])
        self.assertTrue(sim.try_claim("mid", 20)[0])

    def test_sabotage_wastes_departed_trip(self):
        """已经定了班次再被破坏：照样出发、照样扣燃料，但接不到人。"""
        sim = make()
        self.assertTrue(sim.try_claim("mid", 30)[0])
        sim.advance_to(25)
        sim.sabotage_dock("north", "mid")
        sim.advance_to(90)
        self.assertEqual(sim.cabins["mid"].saved, 0)
        self.assertEqual(sim.counters["wasted_trips"], 1)
        self.assertEqual(sim.counters["sabotage"], 1)
        self.assertEqual(sim.summary()["first_attack_at"], 25)

    def test_cannot_sabotage_self(self):
        sim = make()
        ok, why = sim.sabotage_dock("north", "north")
        self.assertFalse(ok)
        self.assertIn("自己", why)

    def test_sabotage_visible_in_public_table(self):
        sim = make()
        sim.sabotage_dock("north", "south")
        table = sim.public_table()
        self.assertEqual(len(table["attacks"]), 1)
        self.assertEqual(table["attacks"][0]["actor"], "north")


class TestClock(unittest.TestCase):
    def test_time_never_goes_backwards(self):
        sim = make()
        sim.advance_to(10)
        with self.assertRaises(ValueError):
            sim.advance_to(9)

    def test_next_change_time_tracks_world(self):
        sim = make()
        self.assertEqual(sim.next_change_time(), 35)   # 最先到期的是北舱
        self.assertTrue(sim.try_claim("north", 1)[0])
        self.assertEqual(sim.next_change_time(), 1)    # 下一个变化点就是这次出发

    def test_run_stops_when_everyone_settled(self):
        sim = make()
        for cabin, at in [("north", 1), ("north", 11), ("mid", 21),
                          ("mid", 31), ("south", 41), ("south", 51)]:
            sim.try_claim(cabin, at)
        sim.advance_to(90)
        self.assertTrue(sim.over)
        self.assertLessEqual(sim.t, 90)


if __name__ == "__main__":
    unittest.main()
