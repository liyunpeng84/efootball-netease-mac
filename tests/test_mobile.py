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

    def test_dashen_closes_before_host(self):
        with patch.object(dashen_ios, "window", return_value={"pid": 42}), \
                patch.object(dashen_ios.subprocess, "run") as run:
            run.side_effect = [Mock(stdout=str(dashen_ios.APP / "godlike_iOS")), None, Mock(stdout=""), None]
            dashen_ios.action("close", None)
            self.assertEqual(run.call_args_list[1].args[0][0], "osascript")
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

    def test_fullscreen_header_requires_a_verified_boundary(self):
        for scale in (1,2):
            frame = Image.new("RGB",(1280*scale,868*scale))
            with self.assertRaisesRegex(SystemExit,"偏移"):
                mobile.preview_image(frame,(1280,800))
            frame.paste("white",(0,0,1280*scale,68*scale))
            frame.paste("red",(1000*scale,756*scale,1200*scale,816*scale))
            normalized = mobile.preview_image(frame,(1280,800))
            self.assertEqual(normalized.getpixel((1100,718)),(255,0,0))
