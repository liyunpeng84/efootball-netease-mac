import json
import unittest
from unittest.mock import Mock, patch

import mobile
import mobile_ready as ready


def words(*names):
    return [dict(x=600, y=450, w=80, h=40, text=t) for t in names]


def board(clock, away="BBB"):
    return [dict(x=x, y=82, text=t) for x,t in [(50,"AAA"), (210,away), (290,clock)]]


class MobileReady(unittest.TestCase):
    def run_frames(self, frames, **kwargs):
        with patch.object(ready, "launch") as launch, patch.object(mobile, "capture"), \
                patch.object(mobile, "point_click") as click, patch.object(ready.time, "sleep"), \
                patch.object(ready, "active_window", return_value=((1280,800), "1")), \
                patch.object(ready.subprocess, "check_output", side_effect=map(json.dumps, frames)):
            ready.watch(Mock(), **kwargs)
            return launch.call_count, click.call_count

    def test_start_once_per_page_and_restart(self):
        title = words("玩家ID", "版本号", "健康游戏忠告")
        update = words("检查到有更新，确定更新吗？大小1MB", "取消", "确定")
        restart = words("资源更新成功，请重启游戏。", "确定")
        frames = [words("版本号"), []] + [title]*3 + [update]*3 + [restart]*3 + [title]*2 + [words("比赛")]
        self.assertEqual(self.run_frames(frames, start=True, update=True), (2,4))
        with self.assertRaisesRegex(SystemExit, "资源更新"):
            self.run_frames([update], start=True)

    def test_modal_and_login(self):
        self.assertEqual(self.run_frames([words("版本号", "玩家ID", "健康游戏忠告", "取消")],
                                         start=True), (1,0))
        with self.assertRaisesRegex(SystemExit, "本人"):
            self.run_frames([words("验证码")], start=True)

    def test_kickoff_requires_moving_clock_and_same_teams(self):
        frames = [board("0:00"),board("0:00"),board("0:20","CCC"),board("0:30"),board("0:25"),board("0:31")]
        with patch("builtins.print") as output:
            self.assertEqual(self.run_frames(frames, start=False), (0,0))
            self.assertIn("0:25 → 0:31", str(output.call_args))
        self.assertIsNone(ready.scoreboard(words("3:22"), (1280,800)))
        with self.assertRaisesRegex(SystemExit, "未确认开球"):
            self.run_frames([words("全场")], start=False)

    @patch("mobile.subprocess.run")
    def test_point_scaling(self, run):
        mobile.point_click(["game"], (1478,859), (1420,90))
        run.assert_called_once_with(["game","710.0","45.0"], check=True)
        with self.assertRaises(SystemExit):
            mobile.point_click(["game"], (1280,800), (1420,90))

    @patch("mobile.time.sleep")
    @patch("mobile.subprocess.run")
    @patch("mobile.subprocess.check_output")
    @patch("mobile.screen_point_owner", side_effect=[22,20,22])
    def test_move_only_single_covering_notice(self, owner, read, run, sleep):
        def data(x):
            return json.dumps({"windows":[
                dict(id=1, pid=20, owner="game", onscreen=True, bounds=dict(X=0,Y=0,Width=1280,Height=800)),
                dict(id=2, pid=22, owner="UserNotificationCenter", onscreen=True,
                     bounds=dict(X=x,Y=30,Width=410,Height=450))]})
        read.side_effect = [data(460), "App: notice pid=22\n  [0] title=", data(0)]
        mobile.uncover("1", (1280,800), (640,150))
        with self.assertRaisesRegex(SystemExit, "未覆盖"):
            mobile.uncover("1", (1280,800), (640,150))
        self.assertEqual(run.call_count,1)
        self.assertEqual(run.call_args.args[0][1:], ["axmove","22","0","30","0"])

    @patch("mobile.time.sleep")
    @patch("mobile.subprocess.run")
    @patch("mobile.subprocess.check_output")
    @patch("mobile.screen_point_owner")
    def test_notification_layer_waits_without_moving(self, owner, read, run, sleep):
        read.return_value = json.dumps({"windows":[
            dict(id=1,pid=20,onscreen=True,bounds=dict(X=0,Y=0,Width=1280,Height=800)),
            dict(id=2,pid=22,owner="通知中心",onscreen=True)]})
        owner.side_effect = [22,22,20] + [22]*11
        mobile.uncover("1", (1280,800), (1220,84))
        with self.assertRaisesRegex(SystemExit,"通知层仍遮挡"):
            mobile.uncover("1", (1280,800), (1220,84))
        run.assert_not_called()
