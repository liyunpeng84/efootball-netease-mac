from runtime_paths import TEAM
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import ImageDraw

from modes.ladder import score_text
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

    def test_count_reminder_is_not_a_limit_and_never_clicks_through(self):
        from modes import ladder
        home = [("教练模式", 246, 59), ("传奇之路", 1032, 147), ("前往比赛", 1031, 615)]
        for text, point in [("今日已经参加了5场教练天样,还可以尝试其余教练模式的玩法哦", (559, 379)),
                            ("今日已经参加了5场教练天梯,已达上限", None)]:
            frame = menu(*home, (text, 560, 283), ("确定", 559, 379))
            self.assertEqual(ladder.exit_receipt(frame).point, point)
            self.assertEqual(legend.open_task(frame).point, point)
        self.assertEqual(legend.open_task(menu(*home)).page, "legend-road")
        self.assertEqual(score_text("因掉线被判负（未显示比分）"), "因掉线被判负（未显示比分）")

    def test_ladder_home_opens_legend_and_daily_header_is_required(self):
        home = menu(("教练模式", 249, 58), ("传奇之路", 1023, 145), ("前往比赛>", 1038, 614))
        self.assertEqual(legend.open_task(home).point, (1023, 145))
        self.assertIsNone(legend.read_task(home))
        task = legend.read_task(card("资金"))
        self.assertEqual((task["state"], task["condition"], task["reward"], task["amount"], task["refresh"]),
                         ("pending", "单场比赛的进球数>=2", "资金", "8000", True))

    def test_inspect_does_not_refresh_or_claim_by_default(self):
        for state in ("pending", "claimable", "complete"):
            game, log = Mock(), Mock(data={}, phase="starting")
            log.event.return_value = {"image": "card.jpg"}
            with patch.object(legend, "navigate"), patch.object(legend, "current_task",
                    return_value=(menu(), dict(state=state, reward="经验值", condition="示例", amount="1", refresh=True))), patch.object(inbox, "collect") as claim:
                legend.inspect(game, log)
                game.action.assert_not_called()
                claim.assert_not_called()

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
                self.assertEqual(legend.inspect(game, log, refresh_if="经验")["reward"], "资金")
                game.action.assert_not_called()
                self.assertEqual(legend.inspect(game, log, refresh_if="经验")["reward"], "资金")
                resumed = RunState(log.directory, mode="legend-daily")
                legend.inspect(game, resumed, refresh_if="经验")
                game.action.assert_called_once_with(legend.REFRESH)

    def test_away_penalties_are_reported_from_our_side(self):
        score = dict(home="西班牙", away=TEAM, goals=[0, 0], penalties=[2, 4])
        self.assertEqual(score_text(score), f"{TEAM} 0–0 西班牙（点球 4–2）")
        score = dict(home="中国", away="中国", goals=[0, 3], our_side="away")
        self.assertEqual(score_text(score), "我方 3–0 中国")

    def test_mail_requires_exact_date_title_and_amount_in_the_same_row(self):
        tabs = [("收件箱", 442, 75), ("最新消息", 675, 75)]
        row = [("天梯赛随机任务奖励", 417, 164), ("8,000资金", 392, 185), ("2000/12/04", 817, 163)]
        other = [("天梯赛赛季目标奖励", 417, 252), ("8,000资金", 392, 274), ("2000/12/04", 817, 252)]
        task = {"reward": "资金", "amount": "8000"}
        screen = menu(*tabs, *row, *other)
        self.assertEqual(inbox.matching_row(screen, task, "2000-12-04"), (417, 164))
        self.assertIsNone(inbox.matching_row(screen, task, "2000-12-03"))
        self.assertIsNone(inbox.matching_row(screen, {**task, "amount": "800"}, "2000-12-04"))
        self.assertIsNone(inbox.matching_row(menu(*tabs, *other), task, "2000-12-04"))
        self.assertIsNone(inbox.matching_row(menu(*tabs, row[0], row[2], *other), task, "2000-12-04"))

    def test_scrolls_past_unrelated_mail_and_stops_if_list_does_not_move(self):
        tabs = [("收件箱", 442, 75), ("最新消息", 675, 75)]
        first = menu(*tabs, ("兑换礼包奖励", 453, 165), ("8,000资金", 392, 185), ("2000/12/06", 817, 164))
        second = menu(*tabs, ("天梯赛随机任务奖励", 418, 537), ("8,000资金", 392, 557), ("2000/12/06", 817, 537))
        for screen, top in ((first, 138), (second, 170)):
            ImageDraw.Draw(screen.image).line((906, top, 906, top + 303), fill=(136, 136, 136))
        task = {"reward": "资金", "amount": "8000"}
        game, log = Mock(), Mock()
        with patch.object(inbox.time, "sleep"):
            game.capture.return_value = second
            self.assertEqual(inbox.locate_mail(game, log, first, task, "2000-12-06"), (second, (418, 537)))
            game.scroll_down.assert_called_once_with((740, 430))
            game.capture.return_value = first
            with self.assertRaisesRegex(RuntimeError, "列表未向下移动"):
                inbox.locate_mail(game, log, first, task, "2000-12-06")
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


if __name__ == "__main__":
    unittest.main()
