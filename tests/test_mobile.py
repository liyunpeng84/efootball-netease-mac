import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

import mobile
import dashen_ios


class MobileWindow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for module in (mobile, dashen_ios):
            root = patch.object(module, "ROOT", Path(tmp.name))
            root.start()
            self.addCleanup(root.stop)

    def test_changed_window_blocks_pointer_action(self):
        def screenshot(cmd, check, timeout):
            self.assertEqual(cmd[0], "/usr/sbin/screencapture")
            Image.new("RGB", (1478, 859)).save(cmd[-1])

        with patch.object(sys, "argv", ["mobile.py", "click", "34", "36"]), \
                patch.object(mobile.subprocess, "check_output", side_effect=["11", "12"]), \
                patch.object(mobile.subprocess, "run", side_effect=screenshot) as action:
            with self.assertRaisesRegex(SystemExit, "窗口已变化"):
                mobile.main()
            self.assertEqual(action.call_count, 1)

    def test_close_without_screen_capture(self):
        for action in ("close", "close-host"):
            with patch.object(sys, "argv", ["mobile.py", action]), \
                    patch.object(mobile.subprocess, "check_output") as read, \
                    patch.object(mobile.subprocess, "run") as run:
                mobile.main()
                read.assert_not_called()
                run.assert_called_once_with([mobile.GAME, action], check=True)

    def dashen_process(self, start="07:00:00"):
        return Mock(returncode=0, stdout=f"Mon Dec 28 {start} 2026    {dashen_ios.APP / 'godlike_iOS'}")

    def test_dashen_exit_rechecks_missing_path_without_signalling(self):
        alive = self.dashen_process()
        unknown = Mock(returncode=0, stdout="(exiting)")
        gone = Mock(returncode=1, stdout="", stderr="")
        for last in (gone, unknown, alive):
            with patch.object(dashen_ios.subprocess, "run", side_effect=[alive, alive, None, unknown, last]), \
                    patch.object(dashen_ios.time, "sleep"), patch.object(dashen_ios.os, "kill") as kill:
                if last is gone:
                    dashen_ios.quit_app(42)
                else:
                    with self.assertRaisesRegex(RuntimeError, "路径不符"):
                        dashen_ios.quit_app(42)
                kill.assert_not_called()

    def test_dashen_recovery_checks_window_and_process_again_before_signal(self):
        alive = self.dashen_process()
        for windows, last in [([{"pid":42,"onscreen":False}], alive), ([], self.dashen_process("07:01:00"))]:
            with patch.object(dashen_ios.subprocess, "run", side_effect=[alive, alive, None]+[alive]*10+[last]), \
                    patch.object(dashen_ios.subprocess, "check_output", return_value="42"), \
                    patch.object(dashen_ios.session, "read_info", side_effect=[{"windows":[]},{"windows":windows}]), \
                    patch.object(dashen_ios.time, "sleep"), patch.object(dashen_ios.os, "kill") as kill:
                with self.assertRaisesRegex(RuntimeError, "已有窗口|进程已变化"):
                    dashen_ios.quit_app(42, recover=True)
                kill.assert_not_called()

    def test_dashen_recovery_reopens_after_verified_exit(self):
        alive = self.dashen_process()
        args = Mock(pid=42)
        recover = dashen_ios.action
        with patch.object(dashen_ios.subprocess, "run", side_effect=[alive, alive, None]+[alive]*11+
                          [Mock(returncode=1, stdout="", stderr="")]), \
                patch.object(dashen_ios.subprocess, "check_output", return_value="42"), \
                patch.object(dashen_ios.session, "read_info", return_value={"windows":[]}), \
                patch.object(dashen_ios.time, "sleep"), patch.object(dashen_ios.os, "kill") as kill, \
                patch.object(dashen_ios, "action") as action:
            recover("recover", args)
            kill.assert_called_once_with(42, dashen_ios.signal.SIGTERM)
            action.assert_called_with("open", args)

    def test_menu_blocker_identified_without_clicking(self):
        info = {"windows":[{"pid":42,"owner":"CoreServicesUIAgent"}]}
        game = {"pid":12,"bounds":dict(X=53,Y=30,Width=1280,Height=748)}
        with patch.object(dashen_ios.session,"screen_point_owner",return_value=42), \
                patch.object(dashen_ios.session,"click_at") as click:
            with self.assertRaisesRegex(RuntimeError, "CoreServicesUIAgent PID=42"):
                dashen_ios.session.menu_click(info,game,(560,284),(1120,655))
            click.assert_not_called()

    def test_dashen_closes_before_host(self):
        with patch.object(dashen_ios, "window", return_value={"pid": 42}), \
                patch.object(dashen_ios.subprocess, "run") as run:
            alive = self.dashen_process()
            run.side_effect = [alive, alive, None, Mock(returncode=1, stdout="", stderr=""), None]
            dashen_ios.action("close", None)
            self.assertEqual(run.call_args_list[2].args[0][0], "osascript")
            run.assert_called_with([mobile.GAME, "close-host"], check=True)

    def test_unique_label_and_unsafe_pages(self):
        button = dict(text="下一步 ＞", x=100, y=60, w=30, h=20)
        self.assertEqual(mobile.locate([button], "下一步"), (115, 70))
        for other in (button, {"text":"确认购买"}):
            with self.assertRaises(SystemExit):
                mobile.locate([button, other], "下一步")

    def test_fullscreen_tap_rechecks_and_does_not_halve_coordinates(self):
        import json
        def word(x):
            return json.dumps([dict(text="下一步",x=x,y=690,w=120,h=40)])
        for second in (1040, 1080):
            with patch.object(sys, "argv", ["mobile.py","--full","tap","下一步"]), \
                    patch.object(mobile,"capture") as capture, \
                    patch.object(mobile.subprocess, "check_output",
                                 side_effect=["11","11",word(1040),"11","11",word(second),"11"]), \
                    patch.object(mobile.subprocess,"run") as run:
                if second == 1040:
                    mobile.main()
                    run.assert_called_once_with([mobile.GAME,"--full","1100.0","710.0"],check=True)
                else:
                    with self.assertRaisesRegex(SystemExit,"变化"):
                        mobile.main()
                    run.assert_not_called()
                self.assertEqual(capture.call_count,2)

    def test_wait_returns_on_first_match_without_click(self):
        with patch.object(sys,"argv",["mobile.py","wait","全场"]), \
                patch.object(mobile,"capture"), patch.object(mobile.time,"sleep") as sleep, \
                patch.object(mobile.subprocess,"check_output",side_effect=[
                    "11","11","11",'[{"text":"全场","x":1,"y":2,"w":3,"h":4}]']), \
                patch.object(mobile.subprocess,"run") as run:
            mobile.main()
            sleep.assert_not_called()
            run.assert_not_called()

    def test_compact_window_retains_normalized_points(self):
        for scale in (1, 2):
            frame = Image.new("RGB", (1222*scale, 715*scale))
            frame.paste("red", (1120*scale, 650*scale, 1200*scale, 700*scale))
            preview = mobile.preview_image(frame, (1478,859))
            self.assertEqual(preview.size, (1478,859))
            self.assertEqual(preview.getpixel((1403,811)), (255,0,0))
            with self.assertRaises(SystemExit):
                mobile.preview_image(frame, (1280,800))
        with self.assertRaises(SystemExit):
            mobile.preview_image(Image.new("RGB", (1222,716)), (1478,859))
        for width, height in ((1224, 716), (1226, 717)):
            for scale in (1, 2):
                frame = Image.new("RGB", (width*scale, height*scale))
                self.assertEqual(mobile.preview_image(frame, (1478,859)).size, (1478,859))

    def test_transparent_titlebar_needs_exact_offset(self):
        for scale in (1, 2):
            frame = Image.new("RGBA", (1280*scale, 844*scale), "black")
            for height in (0, 43, 45, 44):
                frame.paste("black", (0, 0, frame.width, frame.height))
                if height:
                    frame.paste((0,0,0,0), (0, 0, frame.width, height*scale))
                if height != 44:
                    with self.assertRaisesRegex(SystemExit, "偏移"):
                        mobile.preview_image(frame, (1280,800))
                else:
                    frame.paste("red", (1040*scale, 740*scale, 1160*scale, 790*scale))
                    image = mobile.preview_image(frame, (1280,800))
                    self.assertEqual(image.getpixel((1100,720)), (255,0,0))

    def test_fullscreen_header_requires_a_verified_boundary(self):
        for scale in (1,2):
            frame = Image.new("RGB",(1280*scale,868*scale))
            with self.assertRaisesRegex(SystemExit,"偏移"):
                mobile.preview_image(frame,(1280,800))
            frame.paste("white",(0,0,1280*scale,68*scale))
            frame.paste("red",(1000*scale,756*scale,1200*scale,816*scale))
            normalized = mobile.preview_image(frame,(1280,800))
            self.assertEqual(normalized.getpixel((1100,718)),(255,0,0))


class LeagueSchedule(unittest.TestCase):
    @staticmethod
    def words(*labels):
        return [dict(text=name, x=90, y=64, w=100, h=30) for name in labels]

    def test_away_requires_both_receipts_and_unique_confirmation(self):
        words = self.words("客场比赛", "该日程比分结果需等待主场队伍比赛。", "已为您推进下一个日程。",
                           "确认", "推进日程", "＜返回")
        self.assertEqual(mobile.locate(words, "客场确认"), (140,79))
        for i in range(4):
            self.assertIsNone(mobile.locate(words[:i]+words[i+1:], "客场确认"))
        for button in ("返回", "推进日程", "亲自指挥"):
            self.assertIsNone(mobile.locate(words, button))
        self.assertIsNone(mobile.locate(words+self.words("取消"), "客场确认"))
        for extra in ("确认", "确认购 买"):
            with self.assertRaises(SystemExit):
                mobile.locate(words+self.words(extra), "客场确认")

    def test_calendar_and_new_home_with_unchanged_counter(self):
        calendar = self.words("星期一","星期二","客场比赛","推进日程")
        self.assertEqual(mobile.league_page(calendar), "日历")
        self.assertIsNone(mobile.locate(calendar, "客场确认"))
        self.assertIsNotNone(mobile.locate(calendar, "推进日程"))
        home = self.words("对阵","托管比赛●","亲自指挥","＜返回","推进日程","完成16/38场","750.0万")
        self.assertEqual(mobile.league_info(home,(1280,800),38), ("主场选择",16,750))
        self.assertIsNotNone(mobile.locate(home,"亲自指挥"))
        self.assertIsNotNone(mobile.locate(home,"托管比赛"))
        self.assertIsNone(mobile.locate(self.words("托管比赛"),"托管比赛"))
        with self.assertRaises(SystemExit):
            mobile.locate(home + self.words("托管比赛"),"托管比赛")
        with self.assertRaises(SystemExit):
            mobile.locate(home + self.words("购买"),"托管比赛")
        for button in ("返回","推进日程","客场确认"):
            self.assertIsNone(mobile.locate(home,button))

    def test_reject_bad_counter_and_unstable_balance(self):
        for value in ("16/3","16/31","39/38","16/380"):
            self.assertIsNone(mobile.league_info(self.words("完成"+value),(1280,800),38)[1])
        with patch("builtins.print") as output:
            mobile.league_report(("联赛主页",16,1550), ("联赛主页",16,750),38)
            self.assertEqual(output.call_args_list[0].args[-1],"待核")
        with self.assertRaises(SystemExit):
            mobile.league_report(("客场已推进",16,750), ("日历",16,750),38)
