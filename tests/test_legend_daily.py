from runtime_paths import TEAM
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import ImageDraw

import daily_ladder
from modes import legend_daily as legend, legend_inbox as inbox
from coach_tools.navigation import Screen
from run_state import RunState
from test_ladder_run import menu


def card(reward, condition="单场比赛的进球数>=2"):
    s = menu(("天梯赛任务", 158, 97), (condition, 195, 178), (reward, 225, 240), ("X8000", 230, 285))
    ImageDraw.Draw(s.image).ellipse((1005, 254, 1027, 277), fill=(0, 130, 244))
    return s


class DailyTaskTests(unittest.TestCase):
    def test_coach_count_notice_blocks_underlying_legend_and_match(self):
        from modes import ladder
        labels = [("教练模式", 246, 59), ("传奇之路", 1032, 147), ("前往比赛", 1031, 615),
                  ("今日已经参加了5场教练天梯,还可以尝试其余教练模式的玩法哦", 560, 283)]
        for route in (legend.open_task, ladder.entry, ladder.exit_receipt):
            self.assertIsNone(route(menu(*labels)).point)
            self.assertIsNone(route(menu(*labels, ("确定", 559, 379), ("购买额外场次", 510, 320))).point)
            self.assertEqual(route(menu(*labels, ("确定", 559, 379))).point, (559, 379))

    def test_ladder_home_opens_legend_and_daily_header_is_required(self):
        home = menu(("教练模式", 249, 58), ("传奇之路", 1023, 145), ("前往比赛>", 1038, 614))
        self.assertEqual(legend.open_task(home).point, (1023, 145))
        self.assertIsNone(legend.read_task(home))
        task = legend.read_task(card("资金"))
        self.assertEqual((task["state"], task["condition"], task["reward"], task["amount"], task["refresh"]),
                         ("pending", "单场比赛的进球数>=2", "资金", "8000", True))

    def test_funds_never_reroll_and_xp_rerolls_once_across_restarts(self):
        with tempfile.TemporaryDirectory() as tmp:
            game = Mock()
            game.image = Path(tmp) / "frame.jpg"
            game.image.touch()
            log = RunState(Path(tmp) / "day", mode="legend-daily")
            xp, funds = card("经验值"), card("资金")
            def observe(s):
                return s, legend.read_task(s)
            with patch.object(legend, "navigate"), patch.object(legend.time, "sleep"), \
                    patch.object(legend, "current_task", side_effect=[observe(funds), observe(xp),
                                                                    observe(funds), observe(xp)]):
                self.assertEqual(legend.inspect(game, log)["reward"], "资金")
                game.action.assert_not_called()
                self.assertEqual(legend.inspect(game, log)["reward"], "资金")
                resumed = RunState(log.directory, mode="legend-daily")
                legend.inspect(game, resumed)
                game.action.assert_called_once_with(legend.REFRESH)

    def test_required_count_and_official_task_both_control_when_to_stop(self):
        def play(count, states):
            with tempfile.TemporaryDirectory() as tmp:
                day = Path(tmp)
                def settled(n):
                    one = RunState(day / f"ladder-{n}")
                    (one.directory / "receipt.jpg").touch()
                    one.save("complete", settled_matches=1, after={"meter": 60}, official={"evidence": "receipt.jpg"},
                             scoreline={"home": TEAM, "away": "客队", "goals": [2, 0]})
                for n in range(1, count + 1):
                    settled(n)
                with patch.object(daily_ladder, "exclusive", side_effect=lambda path: nullcontext()), \
                        patch.object(daily_ladder, "open_window", return_value={"pid": 2}), patch.object(daily_ladder, "navigate"), \
                        patch.object(legend, "inspect", side_effect=[{"state": state} for state in states]), \
                        patch.object(daily_ladder, "finish_one", side_effect=lambda game, one: settled(int(one.directory.name[7:]))), \
                        patch.object(daily_ladder.game_power, "stop", return_value={"state": "STOPPED", "processes": []}):
                    result = daily_ladder.session_run(day)
                return len(result["matches"])
        self.assertEqual(play(2, ["claimed"]), 2)
        self.assertEqual(play(2, ["pending", "claimed"]), 3)
        self.assertEqual(play(1, ["claimed", "claimed"]), 2)

    def test_away_penalties_are_reported_from_our_side(self):
        score = dict(home="西班牙", away=TEAM, goals=[0, 0], penalties=[2, 4])
        self.assertEqual(daily_ladder.score_text(score), f"{TEAM} 0–0 西班牙（点球 4–2）")
        score = dict(home="中国", away="中国", goals=[0, 3], our_side="away")
        self.assertEqual(daily_ladder.score_text(score), "我方 3–0 中国")

    def test_mail_requires_exact_date_title_and_amount_in_the_same_row(self):
        tabs = [("收件箱", 442, 75), ("最新消息", 675, 75)]
        row = [("天梯赛随机任务奖励", 417, 164), ("8,000资金", 392, 185), ("2026/12/04", 817, 163)]
        other = [("天梯赛赛季目标奖励", 417, 252), ("8,000资金", 392, 274), ("2026/12/04", 817, 252)]
        task = {"reward": "资金", "amount": "8000"}
        screen = menu(*tabs, *row, *other)
        self.assertEqual(inbox.matching_row(screen, task, "2026-12-04"), (417, 164))
        self.assertIsNone(inbox.matching_row(screen, task, "2026-12-03"))
        self.assertIsNone(inbox.matching_row(screen, {**task, "amount": "800"}, "2026-12-04"))
        self.assertIsNone(inbox.matching_row(menu(*tabs, *other), task, "2026-12-04"))
        self.assertIsNone(inbox.matching_row(menu(*tabs, row[0], row[2], *other), task, "2026-12-04"))

    def test_scrolls_past_unrelated_mail_and_stops_if_list_does_not_move(self):
        tabs = [("收件箱", 442, 75), ("最新消息", 675, 75)]
        first = menu(*tabs, ("兑换礼包奖励", 453, 165), ("8,000资金", 392, 185), ("2026/12/06", 817, 164))
        second = menu(*tabs, ("天梯赛随机任务奖励", 418, 537), ("8,000资金", 392, 557), ("2026/12/06", 817, 537))
        for screen, top in ((first, 138), (second, 170)):
            ImageDraw.Draw(screen.image).line((906, top, 906, top + 303), fill=(136, 136, 136))
        task = {"reward": "资金", "amount": "8000"}
        game, log = Mock(), Mock()
        with patch.object(inbox.time, "sleep"):
            game.capture.return_value = second
            self.assertEqual(inbox.locate_mail(game, log, first, task, "2026-12-06"), (second, (418, 537)))
            game.scroll_down.assert_called_once_with((740, 430))
            game.capture.return_value = first
            with self.assertRaisesRegex(RuntimeError, "列表未向下移动"):
                inbox.locate_mail(game, log, first, task, "2026-12-06")
        game.action.assert_not_called()

    def test_differentiate_card_from_receipt_and_close_merged_esc_label(self):
        s = menu(("天梯赛任务", 165, 96), ("单场比赛的进球数>=2", 192, 177),
                 ("资金", 224, 240), ("X8000", 234, 285), ("已完成", 999, 266))
        self.assertEqual(legend.read_task(s)["state"], "complete")
        popup = menu(("已领取物品", 560, 341), ("8,000资金", 560, 402), ("确定", 560, 466))
        self.assertTrue(inbox.item_popup(popup))
        self.assertTrue(inbox.attachment(popup, {"reward": "资金", "amount": "8000"}, (278, 373, 852, 433)))
        empty = menu(("收件箱", 442, 75), ("最新消息", 675, 75), ("Esc关闭", 1004, 74))
        self.assertEqual(inbox.return_to_hub(empty).point, (1004, 74))

    def test_agent_receipt_can_include_signing_category_but_must_match_tier_and_count(self):
        receipt = menu(("已领取物品", 560, 341), ("签约3星+经纪人×1", 559, 402), ("确定", 561, 465))
        task = {"reward": "3星+经纪人", "amount": "1"}
        area = (278, 373, 852, 433)
        self.assertTrue(inbox.attachment(receipt, task, area))
        self.assertFalse(inbox.attachment(receipt, {**task, "amount": "2"}, area))
        self.assertFalse(inbox.attachment(receipt, {**task, "reward": "4星+经纪人"}, area))
        self.assertFalse(inbox.attachment(menu(("签约3星+经纪人×1", 559, 402)), task, area))

    def test_monday_checks_before_peak_then_normal_matches(self):
        order = []
        def inspect(game, log):
            order.append("check")
            task = {"state": "claimed" if len(order) >= 6 else "pending"}
            log.save("inspected", prechecked_at="today", task=task)
            return task

        def peak_play(game, log):
            order.append(("peak", log.data["target"]))
            (log.directory / "quota.jpg").touch()
            log.save("peak-done", final={"evidence": "quota.jpg", "remaining": 0})

        def finish(game, log):
            order.append(log.directory.name)
            (log.directory / "receipt.jpg").touch()
            log.save("complete", settled_matches=1, after={"meter": 1}, official={"evidence": "receipt.jpg"},
                     scoreline={"home": "我方", "away": "对手", "goals": [2, 0]})

        with tempfile.TemporaryDirectory() as tmp, patch.object(daily_ladder, "ROOT", Path(tmp)), \
                patch.object(daily_ladder, "open_window") as start, \
                patch.object(legend, "inspect", side_effect=inspect), \
                patch.object(daily_ladder, "navigate", return_value=(menu(), None)), \
                patch.object(daily_ladder.peak, "play", side_effect=peak_play), \
                patch.object(daily_ladder, "finish_one", side_effect=finish), \
                patch.object(daily_ladder.game_power, "stop", return_value={"state":"STOPPED","processes":[]}) as stop:
            start.return_value = {"pid": 1}
            day = Path(tmp)
            daily_ladder.run_day(day, with_peak=True)
            daily_ladder.run_day(day, with_peak=True)
            start.assert_called_once()
            stop.assert_called_once()
            self.assertEqual(order, ["check", ("peak", 20), "check", "ladder-1", "check", "ladder-2", "check"])
            peak_state = daily_ladder.read_json(day / "peak/progress.json")
            self.assertTrue(peak_state["shared_session"])
            self.assertNotIn("closed", peak_state)

    def test_in_flight_peak_resumes_without_a_second_request_or_precheck(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(daily_ladder, "ROOT", Path(tmp)):
            day = Path(tmp)
            daily = RunState(day / "legend-daily", mode="legend-daily")
            daily.save("inspected", prechecked_at="already")
            log = RunState(day / "peak", mode="peak", target=20, options={})
            log.save("peak-playing", pending={"number": 2, "matches": 5})
            with patch.object(daily_ladder, "open_window", side_effect=RuntimeError("原窗口关闭")) as start, \
                    patch.object(legend, "inspect") as inspect:
                with self.assertRaisesRegex(RuntimeError, "with-peak"):
                    daily_ladder.run_day(day)
                with self.assertRaisesRegex(RuntimeError, "原窗口关闭"):
                    daily_ladder.run_day(day, with_peak=True)
                self.assertEqual(start.call_args.args[1].data["pending"], log.data["pending"])
                inspect.assert_not_called()
            with patch.object(daily_ladder, "navigate") as nav, \
                    patch.object(daily_ladder.peak, "play", side_effect=RuntimeError("resume")) as play:
                with self.assertRaisesRegex(RuntimeError, "resume"):
                    daily_ladder.play_daily_peak(Mock(), log, {})
                play.assert_called_once()
                nav.assert_not_called()

    def test_between_peak_groups_checks_quota_and_accepts_a_saved_final_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = RunState(Path(tmp), mode="peak", target=20, options={})
            log.save("peak-home", batches=[{"remaining": 15}], before={"remaining": 20})
            wrong = menu(("教练天梯巅峰赛", 234, 74), ("本周可参赛场次：10", 182, 194))
            with patch.object(daily_ladder, "navigate", return_value=(wrong, None)), \
                    patch.object(daily_ladder.peak, "play") as play:
                with self.assertRaisesRegex(RuntimeError, "名额"):
                    daily_ladder.play_daily_peak(Mock(), log, {})
                play.assert_not_called()
            log.save("closing", final={"evidence": "quota.jpg", "remaining": 0})
            with patch.object(daily_ladder, "navigate") as navigate, patch.object(daily_ladder.peak, "play") as play:
                with self.assertRaisesRegex(RuntimeError, "缺少官方"):
                    daily_ladder.play_daily_peak(Mock(), log, {})
                (log.directory / "quota.jpg").touch()
                daily_ladder.play_daily_peak(Mock(), log, {})
                self.assertEqual(log.phase, "complete")
                navigate.assert_not_called()
                play.assert_not_called()


if __name__ == "__main__":
    unittest.main()
