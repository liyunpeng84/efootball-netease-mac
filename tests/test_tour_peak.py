import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import peak_pending
from coach_skip import Decision
from modes import peak, tour
from run_state import RunState
from test_ladder_run import menu


class PendingTests(unittest.TestCase):
    def test_pending_only_routes_from_lobby_and_stops_before_new_entry(self):
        lobby = menu(("推荐", 300, 77), ("比赛", 430, 77), ("俱乐部", 560, 77))
        self.assertEqual(peak_pending.route(lobby).page, "match-tab")
        home = menu(("教练天梯巅峰赛", 210, 70), ("本周可参赛场次:15", 190, 191))
        self.assertEqual(peak_pending.route(home), Decision("peak-home"))
        self.assertEqual(peak.home_values(menu(("天棉积分：2567", 550, 480)))["points"], 2567)
        for screen in [menu(("菜单", 990, 70), ("开始游戏", 610, 550)),
                       menu(("连续比赛", 510, 199)), menu(("重新连接", 530, 360))]:
            with self.assertRaises(RuntimeError):
                peak_pending.route(screen)

    def test_pending_receipt_is_not_confirmed_by_probe(self):
        receipt = menu(("连续比赛已完成", 550, 320), ("已完成5场连续比赛", 550, 390),
                       ("确定", 550, 475))
        self.assertEqual(peak_pending.route(receipt), Decision("peak-receipt"))


class TourTests(unittest.TestCase):
    def test_match_probe_can_start_above_the_requested_points_target(self):
        state = {"target": 1000, "latest_points": 1100, "matches": [], "options": {"goal": "points"}}
        self.assertTrue(tour.goal_reached(state))
        state.update(target=1, options={"goal": "matches"})
        self.assertFalse(tour.goal_reached(state))
        state["matches"].append({})
        self.assertTrue(tour.goal_reached(state))

    def test_ordinary_lineup_footer_and_live_hud_cannot_trigger_intro_probe(self):
        tabs = [("门将", 413, 589), ("后场", 486, 589), ("中场", 558, 589), ("替补", 700, 589)]
        self.assertTrue(tour.roster_intro(menu(*tabs)))
        self.assertFalse(tour.roster_intro(menu(*tabs, ("0:08", 290, 81))))
        self.assertFalse(tour.roster_intro(menu(("首发阵容", 205, 109), ("替补球员", 700, 589))))

    def test_fading_receipt_cannot_take_the_score_behind_it(self):
        screen = menu(("获得的活动积分", 550, 358), ("确定", 560, 477))
        screen.words.append({"text": "13,174", "x": 410, "y": 168, "w": 103, "h": 42})
        self.assertEqual(tour.settle_page(screen).page, "loading")
        screen.words.append({"text": "1882", "x": 428, "y": 182, "w": 264, "h": 104})
        self.assertEqual(tour.receipt_points(screen), 1882)
        self.assertEqual(tour.settle_page(screen).page, "tour-receipt")

    def test_multiple_tour_cards_require_name(self):
        screen = menu(("对阵电脑", 435, 72), ("对阵玩家", 675, 76), ("英格兰联赛巡回赛", 95, 198),
                      ("西班牙联赛巡回赛", 422, 198), ("进入", 219, 529), ("继续", 549, 529))
        with self.assertRaisesRegex(RuntimeError, "多个巡回赛"):
            tour.event_home(screen)
        self.assertEqual(tour.event_home(screen, "西班牙联赛巡回赛"), Decision("enter-tour-card", (549, 529)))


class PeakTests(unittest.TestCase):
    def test_match_scores_follow_kickoffs_across_multiple_tap_sessions(self):
        score = dict(home="中国", away="阿森纳", goals=[2, 1], penalties=None)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            date = "2000-01-01T"
            for index, clock in enumerate(("01:00", "01:15"), 1):
                directory = root / f"match-{index:02d}" / "individual-instructions"
                directory.mkdir(parents=True)
                (directory / "progress.json").write_text(json.dumps({"started_at": date + clock + ":00+08:00"}))
            for index, clock in enumerate(("01:01", "01:09", "01:16"), 1):
                directory = root / f"tap-{index:02d}" / "coach-advance-test"
                directory.mkdir(parents=True)
                (directory / "taps.jsonl").write_text(json.dumps({"time": date + clock + ":00+08:00"}) + "\n")
            def read(directory):
                return None if directory.parent.name == "tap-03" else score
            with patch.object(peak.ladder, "read_final_score", side_effect=read):
                self.assertEqual(peak.batch_scores(root, 2), {1: score})

    def test_continuous_choice_does_not_select_single_match(self):
        screen = menu(("请选择参赛模式", 554, 204), ("单场比赛", 559, 347), ("连续比赛", 559, 411))
        self.assertEqual(peak.batch_menu(screen), Decision("choose-continuous", (559, 411)))

    def test_selector_uses_its_own_quota_and_requires_a_verified_partial_button(self):
        heading = ("教练天梯巅峰赛", 234, 74)
        home = menu(heading, ("本周可参资场次：16", 180, 194))
        self.assertTrue(peak.peak_home(home))
        self.assertEqual(peak.quota(home), 16)
        dialog = [heading, ("本周可参赛场次：1", 180, 194), ("连续比赛", 560, 190),
                  ("一步", 567, 370), ("返回", 560, 431)]
        self.assertIsNone(peak.quota(menu(*dialog)))
        screen = menu(*dialog, ("当前剩余参赛场次：16", 560, 260), ("5/5", 761, 305))
        self.assertEqual(peak.quota(screen), 16)
        self.assertIsNone(peak.batch_confirmation(screen))
        screen.image.paste((0, 174, 219), (405, 354, 512, 387))
        self.assertEqual(peak.batch_confirmation(screen), (567, 370))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        game, log = Mock(), Mock(directory=Path(tmp.name), data={"before": {"remaining": 15}, "batches": []})
        with patch.object(peak, "navigate", return_value=(screen, None)), self.assertRaisesRegex(RuntimeError, "先对账"):
            peak.begin_batch(game, log)
        game.action.assert_not_called()

    def test_reconciliation_waits_for_committed_quota(self):
        credit = {"number": 1, "before": 20, "matches": 3}
        heading = ("教练天梯巅峰赛", 234, 74)

        def navigate(game, log, classify, destinations, seconds):
            early = classify(menu(heading, ("本周可参赛场次：20", 180, 194)))
            self.assertNotIn(early.page, destinations)
            done = menu(heading, ("本周可参赛场次：17", 182, 194), ("天梯积分：", 531, 492), ("2506", 606, 492))
            self.assertEqual(classify(done).page, "verified-peak-home")
            return done, classify(done)

        with tempfile.TemporaryDirectory() as directory:
            log = RunState(directory, mode="peak", target=20, options={})
            log.save("peak-credited", credit=credit, batches=[])
            game = Mock(image=Path(directory) / "frame.jpg")
            with patch.object(peak, "navigate", side_effect=navigate):
                game.image.touch()
                peak.reconcile_batch(game, log)
            self.assertEqual(log.data["settled_matches"], 3)
            self.assertEqual(log.data["batches"][0]["points"], 2506)
            self.assertIsNone(log.data["pending"])


if __name__ == "__main__":
    unittest.main()
