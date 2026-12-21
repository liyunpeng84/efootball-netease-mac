import unittest
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch
from xml.etree.ElementTree import Element

from dashen_rewards import Board, Reward, TIERS, VideoTask, collect, finish_clips, parse_board
import dashen_webview as webview


def node(text, bounds):
    return Element("node", text=text), bounds


def board(rewards=(), clips=None, position=0):
    return Board({r.seconds: r for r in rewards}, clips, (1080, 1920), (position,))


def row(seconds, button, points=30, watched=None):
    return Reward(seconds, seconds if watched is None else watched, button, points, (937, seconds))


class VideoRewardsTests(unittest.TestCase):
    def test_compact_board_rejects_a_reward_covered_by_the_exchange_header(self):
        screen = [node("大神", (0, 0, 1080, 1920)),
                  node("12月实况积分收益：3110", (126, 179, 654, 251)),
                  node("去兑换", (854, 191, 978, 239)),
                  node("每日累计观看1分钟比赛", (178, 172, 606, 214)),
                  node("已完成60/60", (312, 234, 510, 276)), node("20", (234, 234, 280, 276)),
                  node("领奖励", (838, 180, 1036, 274)),
                  node("每日累计观看3分钟比赛", (178, 410, 606, 452)),
                  node("已完成180/180", (314, 472, 550, 514)), node("30", (234, 472, 280, 514)),
                  node("领奖励", (838, 418, 1036, 512))]
        self.assertEqual(set(parse_board(screen).rewards), {180})
        with self.assertRaisesRegex(RuntimeError, "福利中心"):
            parse_board(screen[:3])
        overview = [node("我的12月实况积分", (96, 76, 380, 116)), node("做任务赚12月实况积分", (50, 929, 510, 971))]
        self.assertIn(180, parse_board([screen[0], *overview, *screen[7:]]).rewards)
        with self.assertRaisesRegex(RuntimeError, "福利中心"):
            parse_board([screen[0], overview[0], *screen[7:]])

    def test_recorded_layout_ignores_the_exchange_weekly_and_clipped_buttons(self):
        # Exact bounds from the December 7 visible board before the first clip.
        nodes = [node("大神", (0, 0, 1080, 1920)), node("实况足球福利中心", (80, 74, 1000, 118)),
                 node("兑换", (718, 776, 952, 864)), node("看10个视频", (178, 1146, 388, 1188)),
                 node("60", (234, 1206, 280, 1254)), node("0/10个，已赚0", (314, 1208, 546, 1250)),
                 node("看视频", (838, 1154, 1036, 1248)), node("每日观看30s比赛", (178, 1384, 488, 1426)),
                 node("30", (234, 1444, 280, 1492)), node("已完成30/30", (314, 1446, 510, 1488)),
                 node("领奖励", (838, 1392, 1036, 1486)), node("每周观看45分钟比赛", (178, 1622, 548, 1664)),
                 node("已完成626/2700", (336, 1684, 592, 1726)), node("去完成", (838, 1630, 1036, 1724)),
                 node("每日累计观看1分钟比赛", (178, 1860, 606, 1902)), node("领奖励", (838, 1868, 1036, 1920))]
        page = parse_board(nodes)
        self.assertEqual(page.rewards, {30: Reward(30, 30, "领奖励", 30, (937, 1439))})
        self.assertEqual(page.clips, VideoTask(0, 0, 60, (937, 1201)))
        with self.assertRaisesRegex(RuntimeError, "福利中心"):
            parse_board(nodes[2:])
        duplicated = nodes + [node("领奖励", (877, 1386, 1011, 1476))]
        self.assertEqual(parse_board(duplicated).rewards, {})

    @patch("dashen_rewards.time.sleep")
    def test_six_claims_follow_rows_that_move_and_confirm_before_reporting(self, _sleep):
        amounts = [30, 20, 30, 40, 80, 120]
        available = dict(zip(TIERS, amounts))
        confirmed = {}
        def read():
            rows = [row(s, "已完成", v) for s, v in confirmed.items()]
            rows += [row(s, "领奖励", v) for s, v in reversed(list(available.items()))]
            return board(rows)

        def tap(point):
            confirmed[point[1]] = available.pop(point[1])

        self.assertEqual(sum(collect(read, tap, Mock()).values()), 320)
        later_tap = Mock()
        self.assertEqual(collect(read, later_tap, Mock()), {})
        later_tap.assert_not_called()

    @patch("dashen_rewards.time.sleep")
    def test_unconfirmed_reward_and_short_counter_never_get_a_second_tap(self, _sleep):
        visible = [row(s, "已完成") for s in TIERS[2:]] + [row(30, "领奖励"), row(60, "领奖励", watched=51)]
        tap = Mock()
        with self.assertRaisesRegex(RuntimeError, "30 秒档已点，待回读.*60 秒档还差 9 秒"):
            collect(lambda: board(visible), tap, Mock())
        tap.assert_called_once_with((937, 30))

    @patch("dashen_rewards.time.sleep")
    def test_clips_use_the_remaining_official_count_then_recheck_the_earnings(self, _sleep):
        hit = (937, 1201)
        views = [board(), board(clips=VideoTask(7, 42, 60, hit)), board(clips=VideoTask(9, 54, 60, hit)),
                 board(clips=VideoTask(10, 60, 60, None))]
        watch, tap = Mock(), Mock()
        done = finish_clips(Mock(side_effect=views), tap, Mock(), watch, Mock())
        self.assertEqual(done.earned, 60)
        self.assertEqual([c.args[0] for c in watch.call_args_list], [3, 1])
        self.assertEqual(tap.call_count, 2)
        watch.reset_mock()
        with self.assertRaisesRegex(RuntimeError, "10/10"):
            finish_clips(lambda: board(clips=VideoTask(10, 54, 60, hit)), tap, Mock(), watch, Mock())
        watch.assert_not_called()


class WelfareRendererTests(unittest.TestCase):
    def test_scoped_setting_restores_on_error_and_nightly_owner_survives_a_retry(self):
        value = ["Default"]
        def select(current, box, desired):
            self.assertEqual(value[0], current)
            value[0] = desired

        with tempfile.TemporaryDirectory() as temp, patch.object(webview, "RECORD", Path(temp)/"state.json"), \
                patch.object(webview, "LOCK", Path(temp)/"settings.lock"), \
                patch.object(webview, "open_flag", side_effect=lambda: (value[0], (0, 5, 15, 20))), \
                patch.object(webview, "set_flag", side_effect=select), patch.object(webview, "require_app"), \
                patch.object(webview, "adb") as adb:
            with self.assertRaisesRegex(RuntimeError, "界面变化"):
                with webview.temporary_renderer():
                    self.assertEqual(value[0], "Enabled")
                    self.assertEqual(webview.saved()["original"], "Default")
                    raise RuntimeError("界面变化")
            self.assertEqual(value[0], "Default")
            self.assertFalse(webview.RECORD.exists())
            webview.prepare()
            webview.prepare()
            with webview.temporary_renderer():
                self.assertEqual(webview.saved()["owner"], "night")
            self.assertEqual(value[0], "Enabled")
            value[0] = "Disabled"
            with self.assertRaisesRegex(RuntimeError, "其他操作"):
                webview.restore()
            self.assertTrue(webview.RECORD.exists())
            value[0] = "Enabled"
            webview.restore()
            self.assertEqual(value[0], "Default")
            self.assertEqual(sum("force-stop" in c.args for c in adb.call_args_list), 2)

    def test_flag_must_be_the_only_result_with_a_state_below_it(self):
        def setting(text, name, bounds):
            element = Element("node", text=text, attrib={"resource-id": webview.WEBVIEW + ":id/"+name})
            return element, bounds
        target = setting(webview.FLAG, "flag_name", (10, 205, 200, 260))
        state = setting("Default", "flag_states", (10, 280, 200, 332))
        self.assertEqual(webview.flag_state([target, state]), ("Default", state[1]))
        with self.assertRaises(RuntimeError):
            webview.flag_state([target, state, setting("another", "flag_name", (10, 55, 200, 105))])
        home = [setting("WebView version", "text1", (10, 150, 200, 200)),
                setting("Flags", "navigation_flags_ui", (713, 1814, 1060, 1900))]
        flags = [target, state, setting(webview.FLAG, "flag_search_bar", (8, 105, 190, 180))]
        with patch.object(webview, "start_activity"), patch.object(webview, "tap") as tap, \
                patch.object(webview, "adb") as adb, patch.object(webview, "screen", side_effect=[home, flags]):
            self.assertEqual(webview.open_flag(), ("Default", state[1]))
            tap.assert_called_once_with(home[1][1])
            adb.assert_not_called()


if __name__ == "__main__":
    unittest.main()
