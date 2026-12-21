import unittest

from PIL import ImageDraw

from modes import challenge
from test_ladder_run import menu


EVENT = "赛季回顾最佳前锋挑战赛"
TABS = [("对阵电脑", 443, 74), ("对阵玩家", 676, 74)]


class ChallengeRunTests(unittest.TestCase):
    def test_reconnect_requires_the_offline_prompt_and_normal_login(self):
        labels = [("未登录", 728, 219), ("请检查你的网络环境并登录游戏。", 725, 281)]
        self.assertEqual(challenge.login_button(menu(*labels, ("登录", 727, 343))), (727, 343))
        self.assertIsNone(challenge.login_button(menu(*labels, ("强制登录", 727, 343))))
        self.assertIsNone(challenge.login_button(menu(("登录", 727, 343))))

    def test_history_puts_the_newest_match_first_and_preserves_older_scores(self):
        s = menu(("0-3", 90, 350), ("3-1", 150, 350), ("2-2", 90, 434))
        self.assertEqual(challenge.history_result(s), "0-3")
        self.assertEqual(challenge.history_result(s, 1), "3-1")
        self.assertIsNone(challenge.history_result(s, 2))
        self.assertEqual(challenge.history_result(s, 5), "2-2")
        first = menu(("3-1", 90, 350))
        self.assertTrue(challenge.unchanged_history(first, first, 1))
        self.assertFalse(challenge.unchanged_history(first, s, 1))

    def test_wrapped_event_title_excludes_other_competitions(self):
        s = menu(*TABS, ("挑战赛", 110, 173), ("赛季回顾最佳前锋", 111, 199),
                 ("挑战赛", 111, 245), ("剩余时间:2天20小时", 110, 268),
                 ("赛季回顾晋级之路", 541, 199), ("进入", 220, 529))
        self.assertEqual(challenge.numbered_events(s), [EVENT])
        self.assertFalse(challenge.catalog_card(s, EVENT)[0])
        ImageDraw.Draw(s.image).ellipse((374, 123, 400, 150), fill=(35, 184, 79))
        self.assertTrue(challenge.catalog_card(s, EVENT)[0])

    def test_unlock_dialog_takes_priority_over_background_list(self):
        s = menu(("挑战清单", 145, 96), ("挑战2已解锁", 558, 277), ("确定", 558, 403))
        d = challenge.arrival(s, EVENT)
        self.assertEqual((d.page, d.point), ("challenge-notice", (558, 403)))

    def test_home_buttons_are_enabled_after_the_control_notice_fades(self):
        s = menu((EVENT, 348, 84), ("完成的条件", 468, 164), ("活动信息", 440, 265),
                 ("前往比赛", 143, 181), ("教练模式", 796, 74))
        draw = ImageDraw.Draw(s.image)
        draw.rectangle((891, 66, 911, 81), fill=(34, 189, 89))
        self.assertEqual(challenge.arrival(s, EVENT), challenge.WAIT)
        draw.rectangle((36, 594, 244, 635), fill=(0, 0, 150))
        self.assertEqual(challenge.arrival(s, EVENT).page, "challenge-home")

    def test_completed_home_identifies_the_number_while_go_is_still_visible(self):
        s = menu((EVENT, 348, 84), ("前往比赛", 143, 181), ("•完成挑战1", 483, 167),
                 ("完成挑战可获得对应的奖励!", 499, 197))
        self.assertEqual(challenge.arrival(s, EVENT).page, "challenge-finished-home")
        self.assertEqual(challenge.credit(s, {"stage": 1}, EVENT).page, "stage-complete")
        with self.assertRaises(RuntimeError):
            challenge.credit(s, {"stage": 2}, EVENT)

    def test_completed_and_locked_cards_are_distinct(self):
        s = menu(("挑战清单", 145, 96), ("01", 129, 202), ("02", 472, 209), ("03", 809, 211))
        draw = ImageDraw.Draw(s.image)
        draw.rectangle((95, 182, 164, 223), fill="white")
        draw.rectangle((441, 190, 502, 222), fill="white")
        draw.ellipse((360, 131, 388, 159), fill=(37, 186, 84))
        self.assertEqual([(n, done, open_) for n, done, open_, _ in challenge.stage_cards(s)],
                         [(1, True, True), (2, False, True), (3, False, False)])
