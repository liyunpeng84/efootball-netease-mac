import unittest
from unittest.mock import Mock, patch

from league_shop import next_item, page_point, refresh


def screen(*names, team=False):
    return [dict(text=name, x=90 if team else 700, y=790 if team else 410, w=40, h=20)
            for name in names]


HOME = screen("市场", "推进日程", "阵容实力", "球队阵容")
TEAM = screen("整体实力", "〈返回", team=True)


class LeagueShop(unittest.TestCase):
    def test_full_screen_return(self):
        words = [dict(text="整体实力", x=1120, y=156, w=98, h=28),
                 dict(text="＜返回", x=46, y=700, w=98, h=38)]
        self.assertEqual(page_point(words, True, (1280, 800)), (95, 719))

    def test_priority_and_season_limit(self):
        def plan(*counts, funds=1800):
            return next_item(counts, 4, funds, 100, 900)
        self.assertEqual(plan("10/10","10/10","10/10"), "前场升级")
        self.assertEqual(plan("9/10","10/10","10/10"), "中场升级")
        self.assertEqual(plan("6/10","6/10","7/10"), "后场升级")
        self.assertEqual(plan("5/10","6/10","6/10"), "属性加成")
        self.assertIsNone(plan("6/10","6/10","6/10",funds=899))
        self.assertIsNone(plan("10/10","10/10","10/10",funds=99))
        for bad in ("?", "11/10","-1/10","1/2"):
            with self.assertRaises(ValueError):
                plan("6/10",bad,"6/10")

    @patch("league_shop.time.sleep")
    def test_refresh_waits_for_team_then_home(self, sleep):
        click = Mock()
        frames = [HOME,HOME,HOME,[],TEAM,TEAM,TEAM,HOME,HOME]
        self.assertEqual(refresh(Mock(side_effect=frames),click,(1478,859)),HOME)
        self.assertEqual([c.args[0] for c in click.call_args_list],[(720,420),(110,800)])

    @patch("league_shop.time.sleep")
    def test_no_retry_after_click_or_payment_prompt(self, sleep):
        for frames, count in [([HOME]*12,1),([HOME,HOME,screen("确认购买")],1),
                              ([HOME,HOME]+[TEAM+screen("前往比赛 ＞")]*10,1),
                              ([HOME,HOME]+[TEAM]*12,2),([HOME+screen("球队阵容")],0)]:
            click = Mock()
            with self.assertRaises(SystemExit):
                refresh(Mock(side_effect=frames),click,(1478,859))
            self.assertEqual(click.call_count,count)

    @patch("league_shop.time.sleep")
    def test_refresh_accepts_strength_variant_and_rechecks_balance(self, sleep):
        team = screen("整体实カ", "＜返回", team=True)
        def balance(amount):
            return HOME + [dict(x=75, y=58, text=f"{amount}.0万")]
        good, stale = balance(750), balance(1550)
        click = Mock()
        frames = [HOME]*2 + [team]*2 + [good, stale, good, good]
        read = Mock(side_effect=frames)
        self.assertEqual(refresh(read, click, (1478,859), 750), good)
        self.assertEqual(read.call_count, len(frames))
        self.assertEqual(click.call_count, 2)
        with self.assertRaisesRegex(SystemExit, "不要重付"):
            refresh(Mock(side_effect=[HOME]*2 + [team]*2 + [stale]*10), click, (1478,859), 750)
        self.assertEqual(click.call_count, 4)

    def test_no_squad_click_behind_away_receipt(self):
        modal = screen("客场比赛", "该日程比分结果需等待主场队伍比赛。", "已为您推进下一个日程。", "确认")
        self.assertIsNone(page_point(HOME + modal, False, (1478,859)))
