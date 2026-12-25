from runtime_paths import TEAM
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

import coach_advance
import lobby
import run_matches
from coach_skip import Decision
from coach_tools import navigation
from coach_tools.navigation import Screen
from modes import ladder
from run_state import RunState


def menu(*entries):
    words = [{"text": text, "x": x - 1, "y": y - 1, "w": 2, "h": 2} for text, x, y in entries]
    return Screen(Image.new("RGB", (1120, 655)), words)


class NavigationTests(unittest.TestCase):
    def test_full_time_scores_fit_their_own_number_plates(self):
        zero = ("0", 597, 134, 16, 25)
        self.assertIsNone(ladder.plate_goals([("10", 502, 134, 74, 25), zero], 124))
        self.assertEqual(ladder.plate_goals([("10", 498, 134, 33, 25), zero], 124), [10, 0])

    def test_title_signin_can_take_twenty_seconds(self):
        title = menu(("菜单", 1030, 73), ("开始游戏", 615, 555))
        match_tab = menu(("比赛活动", 148, 462), ("天梯巅峰赛", 495, 464), ("我的联赛", 811, 285))
        game = Mock()
        elapsed = 0
        clicks = []

        def sleep(seconds):
            nonlocal elapsed
            elapsed += seconds

        game.capture.side_effect = lambda: title if elapsed < 20 else match_tab
        game.action.side_effect = lambda point: clicks.append(elapsed)
        with patch.object(navigation.time, "monotonic", side_effect=lambda: elapsed), \
                patch.object(navigation.time, "sleep", side_effect=sleep):
            lobby.enter(game, Mock())
        self.assertEqual(len(clicks), 2)
        self.assertGreaterEqual(clicks[1] - clicks[0], 12)

    def test_login_announcement_with_a_wrapped_headline(self):
        background = [("推荐", 302, 75), ("比赛", 432, 75), ("俱乐部", 559, 75)]
        article = [("关于【年度最佳阵容】竞猜截止时间", 540, 250), ("延长公告", 312, 306),
                   ("亲爱的玩家:", 275, 378)]
        self.assertEqual(ladder.entry(menu(*background, *article, ("Esc关闭", 1004, 74))),
                         Decision("notice", (1004, 74)))
        self.assertIsNone(ladder.entry(menu(*background, *article, ("关闭", 510, 570))).point)

    def test_masters_notice_only_uses_top_right_close(self):
        lines = [("国服最强16人集结!实况足球2026", 534, 251), ("大师杯本周末开战!", 400, 307)]
        self.assertEqual(ladder.entry(menu(*lines, ("ESC关闭", 1003, 74))),
                         Decision("notice", (1003, 74)))
        self.assertIsNone(ladder.entry(menu(*lines, ("ESC关闭", 505, 491))).point)

    def test_single_line_maintenance_announcement(self):
        notice = menu(("临时停机维护公告", 383, 251), ("亲爱的玩家:", 276, 323),
                      ("Esc关闭", 1004, 75))
        self.assertEqual(ladder.entry(notice), Decision("notice", (1004, 75)))

    def test_match_tab_and_trophy_are_separate(self):
        misread = menu(("比赛活动", 147, 467), ("天様巅峰赛", 495, 461), ("我的联赛", 812, 285))
        self.assertEqual(ladder.entry(misread), Decision("ladder-trophy", (560, 284)))
        hub = menu(("推荐", 302, 75), ("比赛", 432, 75), ("俱乐部", 559, 75),
                   ("天梯巅峰赛", 165, 540))
        self.assertEqual(lobby.identify(hub), Decision("match-tab", (432, 75)))
        match_tab = menu(("比赛活动", 148, 462), ("天梯巅峰赛", 495, 464), ("我的联赛", 811, 285))
        self.assertEqual(lobby.identify(match_tab).page, "match-lobby")
        self.assertEqual(ladder.entry(match_tab).page, "ladder-trophy")

    def test_four_cards_only_upper_ordinary_coach_can_be_selected(self):
        cards = [("天梯赛-手动", 212, 220), ("天梯巅峰赛-手动", 243, 425),
                 ("天梯巅峰赛-教练", 754, 425)]
        self.assertIsNone(ladder.entry(menu(*cards)).point)
        ordinary = menu(*cards, ("天梯赛-教练", 698, 220))
        self.assertEqual(ladder.entry(ordinary), Decision("ordinary-coach-card", (698, 220)))

    def test_return_via_lobby_reuses_first_frame_and_stops_before_new_request(self):
        tab = menu(("比赛活动", 148, 462), ("天梯巅峰赛", 495, 464), ("我的联赛", 811, 285))
        cards = menu(("天梯赛-手动", 212, 220), ("天梯赛-教练", 698, 220))
        home = menu(("教练模式", 252, 59), ("传奇之路", 980, 143), ("前往比赛", 1039, 614))
        game = Mock()
        game.capture.side_effect = [cards, home]
        with patch.object(navigation.time, "sleep"):
            navigation.navigate(game, Mock(), ladder.exit_receipt, {"verified-ladder-home"}, 10, initial=tab)
        self.assertEqual([c.args[0] for c in game.action.call_args_list], [(560, 284), (698, 220)])

    def test_peak_home_and_other_rewards_do_not_qualify(self):
        home = [("教练模式", 252, 59), ("传奇之路", 980, 143), ("前往比赛>", 1039, 614)]
        self.assertTrue(ladder.is_home(menu(*home)))
        self.assertFalse(ladder.is_home(menu(*home, ("本周可参赛场次", 844, 290))))
        self.assertIsNone(ladder.receipt(menu(("积分+24", 700, 522), ("退出>", 1040, 614))))
        receipt = menu(("积分−18", 700, 522), ("72/100", 397, 522), ("87", 570, 475),
                       ("退出>", 1040, 614))
        self.assertEqual(ladder.receipt(receipt), {"points": -18, "meter": 72, "stars": 87})

    def test_pregame_never_restarts_from_a_ladder_home(self):
        home = menu(("教练模式", 252, 59), ("传奇之路", 980, 143), ("前往比赛>", 1039, 614))
        self.assertIsNone(ladder.pregame(home).point)

    def test_season_goal_notice_covers_the_ladder_home(self):
        background = [("2026第6赛季教练模式", 250, 58), ("传奇之路", 985, 141), ("前往比赛>", 1040, 614)]
        notice = [("天梯赛(教练模式)奖励:赛季目标奖励", 559, 383), ("确定", 559, 508)]
        receipt = ("已达成传奇联赛100星,请前往收件箱收取物品。", 557, 445)
        covered = menu(*background, *notice, receipt)
        self.assertFalse(ladder.is_home(covered))
        for classify in (ladder.entry, ladder.exit_receipt):
            self.assertEqual(classify(covered), Decision("season-reward-notice", (559, 508)))
            self.assertIsNone(classify(menu(*background, *notice)).point)
        self.assertTrue(ladder.is_home(menu(*background)))


class ResumeTests(unittest.TestCase):
    def test_intent_is_durable_before_requesting_one_match(self):
        game = Mock()
        home = menu(("天梯积分72/100", 965, 537))
        with tempfile.TemporaryDirectory() as d:
            state = RunState(d)
            game.image = Path(d) / "capture.jpg"
            def fail_after_intent(point):
                self.assertEqual(json.loads(state.path.read_text())["phase"], "match-requested")
                raise RuntimeError("interrupted")
            game.action.side_effect = fail_after_intent
            with patch.object(ladder, "navigate", return_value=(home, Decision("ladder-home", (1039, 614)))):
                with self.assertRaisesRegex(RuntimeError, "interrupted"):
                    ladder.start_one(game, state)
            self.assertEqual(RunState(d).phase, "match-requested")
            game.action.assert_called_once()

    def test_reopening_completed_directory_sends_no_inputs(self):
        with tempfile.TemporaryDirectory() as d:
            log = RunState(d)
            log.save("complete", settled_matches=1)
            game = Mock()
            with patch.object(run_matches.game_power, "start") as start:
                run_matches.operate(game, RunState(d))
                start.assert_not_called()
            game.action.assert_not_called()

    def test_after_credit_and_home_verification_only_close_is_retried(self):
        with tempfile.TemporaryDirectory() as d:
            log = RunState(d)
            log.save("closing", settled_matches=1, official={"points": 24})
            with patch.object(run_matches.game_power, "stop",
                              return_value={"state": "STOPPED", "processes": []}) as stop:
                run_matches.operate(Mock(), log)
            stop.assert_called_once_with()
            self.assertEqual((log.phase, log.data["settled_matches"]), ("complete", 1))

    def test_timer_rechecks_same_match_and_stops_tapping_on_receipt(self):
        window = {"pid": 22, "id": 3, "bounds": {}}
        with tempfile.TemporaryDirectory() as d:
            game = Mock()
            game.image = Path(d) / "capture.jpg"
            log = RunState(d)
            log.save("playing", power={"window": window})
            with patch.object(run_matches.game_power, "ensure_input_allowed"), \
                    patch.object(run_matches.game_power, "ensure_no_controller"), \
                    patch.object(run_matches.session, "read_info", return_value={"front": 22}), \
                    patch.object(run_matches.session, "game_window", return_value=window), \
                    patch.object(ladder, "join_or_resume", side_effect=["match-hud", "extra-time", "ladder-receipt"]) as check, \
                    patch.object(coach_advance, "play_one", return_value={"status": "time-limit"}) as taps, \
                    patch.object(ladder, "start_one") as new_match, patch.object(ladder, "collect") as settle:
                run_matches.operate(game, log)
            self.assertEqual(check.call_count, 3)
            self.assertEqual(taps.call_count, 2)
            for args, kwargs in taps.call_args_list:
                self.assertEqual((args[1], kwargs["seconds"]), (log.directory, 900))
            new_match.assert_not_called()
            settle.assert_called_once_with(game, log)

    def test_credited_run_waits_for_matching_home_meter_then_only_closes(self):
        home = [("教练模式", 180, 60), ("传奇之路", 985, 141), ("前往比赛>", 1040, 614),
                ("87", 566, 486)]
        def navigation(game, log, identify, destinations, timeout):
            for fields in (home, [*home, ("天梯积分24/100", 950, 539)]):
                self.assertEqual(identify(menu(*fields)).page, "waiting-for-credited-home-values")
            verified = menu(*home, ("天梯积分72/100", 950, 539))
            decision = identify(verified)
            self.assertIn(decision.page, destinations)
            self.assertIsNone(decision.point)
            return verified, decision

        with tempfile.TemporaryDirectory() as d:
            window = {"pid": 22, "id": 3, "bounds": {}}
            log = RunState(d)
            log.save("settled", settled_matches=1, official={"stars": 87, "meter": 72},
                     power={"window": window})
            with patch.object(run_matches.game_power, "ensure_input_allowed"), \
                    patch.object(run_matches.game_power, "ensure_no_controller"), \
                    patch.object(run_matches.session, "read_info", return_value={"front": 22}), \
                    patch.object(run_matches.session, "game_window", return_value=window), \
                    patch.object(ladder, "start_one") as new_match, \
                    patch.object(ladder, "navigate", side_effect=navigation), \
                    patch.object(run_matches.game_power, "stop", return_value={"state": "STOPPED", "processes": []}):
                run_matches.operate(Mock(), log)
            new_match.assert_not_called()
            self.assertEqual(log.data["after"], {"stars": 87, "meter": 72})
            self.assertEqual(log.phase, "complete")

    def test_skip_handoff_waits_until_taps_return_and_does_not_credit(self):
        order = []
        def taps(*args):
            order.append("taps-ended")
            return {"tap_count": 3, "page": "eligible-hud", "status": "handoff"}
        def skip(*args, defer_for_instructions=False):
            self.assertFalse(defer_for_instructions)
            order.append("official-skip")
            return {"status": "confirmation-sent", "settled": False}
        with tempfile.TemporaryDirectory() as tmp, patch.object(coach_advance.individual_instructions, "prepare", return_value="verified"), \
                patch.object(coach_advance, "run_match", side_effect=taps), \
                patch.object(coach_advance.coach_skip, "attempt", side_effect=skip):
            result = coach_advance.play_one(Mock(), Path(tmp), Path(tmp) / "STOP_TAPS")
        self.assertEqual(order, ["taps-ended", "official-skip"])
        self.assertFalse(result["official_skip"]["settled"])

    def test_second_visible_skip_opportunity_after_a_missed_key(self):
        scanners = []
        def taps(game, *_):
            scanners.append(game.scanner)
            return {"tap_count": 2, "page": "eligible-hud", "status": "handoff"}
        outcomes = [{"status": "no-confirmation", "page": "eligible-hud"},
                    {"status": "confirmation-sent", "settled": False}]
        with tempfile.TemporaryDirectory() as tmp, patch.object(coach_advance.individual_instructions, "prepare", return_value="verified"), \
                patch.object(coach_advance, "run_match", side_effect=taps), \
                patch.object(coach_advance.coach_skip, "attempt", side_effect=outcomes):
            result = coach_advance.play_one(Mock(), Path(tmp), Path(tmp) / "STOP_TAPS")
        self.assertEqual(scanners, [coach_advance.scan_end_or_skip] * 2)
        self.assertEqual([a["status"] for a in result["skip_attempts"]], [a["status"] for a in outcomes])

    def test_clipped_meter_digit_requires_matching_stars_and_earned_points(self):
        def home(stars, meter):
            return menu(("教练模式", 180, 60), ("传奇之路", 985, 141), ("前往比赛>", 1040, 614),
                        (str(stars), 566, 486), (f"天梯积分{meter}/100", 950, 539))

        def navigate(game, log, identify, destinations, timeout):
            for page in (home(92, 68), home(94, 67)):
                self.assertEqual(identify(page).page, "waiting-for-credited-home-values")
            verified = home(94, 68)
            decision = identify(verified)
            self.assertIn(decision.page, destinations)
            return verified, decision

        with tempfile.TemporaryDirectory() as d:
            log = RunState(d)
            log.save("settled", before={"meter": 76}, official={"meter": 58, "stars": 94, "points": 92})
            game = Mock()
            game.image = Path(d) / "home.jpg"
            with patch.object(ladder, "navigate", side_effect=navigate):
                ladder.verify_home(game, log)
            self.assertEqual(log.data["after"], {"meter": 68, "stars": 94})
            self.assertEqual(log.data["official"]["receipt_meter_ocr"], 58)
            self.assertEqual(log.data["official"]["meter"], 68)


if __name__ == "__main__":
    unittest.main()
