import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

import mobile


class MobileWindow(unittest.TestCase):
    def test_changed_window_blocks_pointer_action(self):
        def screenshot(cmd, check):
            self.assertEqual(cmd[0], "/usr/sbin/screencapture")
            Image.new("RGB", (1478, 859)).save(cmd[-1])

        with tempfile.TemporaryDirectory() as folder, patch.object(mobile, "ROOT", Path(folder)), \
                patch.object(sys, "argv", ["mobile.py", "click", "34", "36"]), \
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
        import dashen_ios
        with patch.object(dashen_ios, "window", return_value={"pid": 42}), \
                patch.object(dashen_ios.subprocess, "run") as run:
            run.side_effect = [Mock(stdout=str(dashen_ios.APP / "godlike_iOS")), None, Mock(stdout=""), None]
            dashen_ios.action("close", None)
            self.assertEqual(run.call_args_list[1].args[0][0], "osascript")
            run.assert_called_with([mobile.GAME, "close-host"], check=True)
