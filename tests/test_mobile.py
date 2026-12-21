import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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
