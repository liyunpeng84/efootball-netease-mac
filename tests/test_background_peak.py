import unittest
from unittest.mock import patch, Mock

import background_peak as bg


class BackgroundTests(unittest.TestCase):
    def setUp(self):
        self.w = dict(owner=bg.power.GAME, pid=100, id=22, onscreen=True,
                      bounds=dict(X=10, Y=30, Width=1280, Height=748))

    def test_only_pinned_background(self):
        self.assertEqual(bg.checked(self.w, dict(windows=[self.w], front=7)), self.w)
        for change in (dict(pid=101), dict(id=23), dict(onscreen=False),
                       dict(bounds=dict(self.w["bounds"], X=11))):
            with self.assertRaises(RuntimeError):
                bg.checked(self.w, dict(windows=[dict(self.w, **change)], front=7))
        with self.assertRaises(RuntimeError):
            bg.checked(self.w, dict(windows=[self.w], front=100))

    def test_only_targeted_input(self):
        game = object.__new__(bg.Background)
        game.window = self.w
        game.tool = "local-helper"
        game.guard = Mock()
        with patch.object(bg.session, "read_info", return_value=dict(windows=[self.w], front=7)), \
                patch.object(bg.power, "ensure_input_allowed"), patch.object(bg.subprocess, "run") as run:
            game.action((560, 327.5))
            self.assertEqual(run.call_args.args[0], ["local-helper", "click", "100", bg.power.GAME,
                                                   "22", "10", "30", "1280", "748", "640.0", "374.0"])
            game.action()
            self.assertEqual(run.call_args.args[0][1], "pause")
            with self.assertRaises(ValueError):
                game.action(key=0)
            self.assertEqual(run.call_count, 2)

    def test_sdk_requires_current_success_pair(self):
        import base64
        import json
        import tempfile
        from pathlib import Path
        from datetime import datetime
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "sdk"
            def row(step, code=200):
                data = dict(timestamp="2025-01-02 00:00:00", gameid="ma172", step=step, res_code=code)
                return base64.b64encode(json.dumps(data).encode()) + b"\n"
            stamp = datetime(2025, 1, 2).timestamp()
            good = row("loginDone_base") + row("get_channelversions")
            path.write_bytes(good)
            self.assertTrue(bg.title_ready(path, stamp - 1))
            self.assertFalse(bg.title_ready(path, stamp + 1))
            for bad in (good + row("login_start"), good + b"partial", row("get_channelversions"),
                        row("loginDone_base", 403) + row("get_channelversions")):
                path.write_bytes(bad)
                self.assertFalse(bg.title_ready(path, stamp - 1))

    def test_slider_rechecks_quota(self):
        game = object.__new__(bg.Background)
        game.log = Mock(phase="peak-home", data={"before": {"remaining": 15}})
        game.window = self.w
        game.send = Mock()
        game.capture = Mock()
        screen = game.capture.return_value
        with patch.object(bg.peak, "batch_menu", return_value=Mock(page="batch-selector")), \
                patch.object(bg.peak, "selector_quota", return_value=15) as quota:
            screen.value.return_value = "2/5"
            game.action((558, 307))
            game.send.assert_called_once_with(self.w, "slider", (602, 306))
            quota.return_value = 14
            with self.assertRaises(RuntimeError):
                game.action((558, 307))
            self.assertEqual(game.send.call_count, 1)

    def test_no_capture_while_login_pending(self):
        game = object.__new__(bg.Background)
        game.window = self.w
        game.guard = Mock()
        game.log = Mock(phase="entering", data={"title_clicked": True})
        with patch.object(bg.session, "read_info", return_value=dict(windows=[self.w], front=7)), \
                patch.object(bg.power, "status", return_value={}), \
                patch.object(bg.session, "capture_preview") as capture:
            with self.assertRaises(RuntimeError):
                game.capture()
            capture.assert_not_called()

    def test_coach_card_requires_all_labels(self):
        from pathlib import Path
        game = object.__new__(bg.Background)
        game.window = self.w
        game.guard = Mock()
        game.authenticated = Mock(return_value=True)
        game.log = Mock(phase="entering")
        game.tmp = game.image = Path(".")
        labels = [dict(text=t, x=x, y=y, w=140, h=25) for t, x, y in (
            ("天梯赛-救练", 620, 207), ("天梯巅峰赛-教练", 622, 403), ("天梯巅峰赛-手动", 130, 405))]
        game.scanner = Mock(return_value=bg.Screen(None, labels))
        with patch.object(bg.session, "read_info", return_value=dict(windows=[self.w], front=7)), \
                patch.object(bg.session, "capture_preview", return_value=(1120, 655)):
            self.assertEqual(bg.peak.from_lobby(game.capture()).page, "peak-coach-card")
            labels.pop()
            self.assertNotEqual(bg.peak.from_lobby(game.capture()).page, "peak-coach-card")

    def test_dialog_blocks_input(self):
        dialog = dict(self.w, id=24, bounds=dict(X=10, Y=10, Width=400, Height=300))
        with self.assertRaises(RuntimeError):
            bg.checked(self.w, dict(windows=[self.w, dialog], front=7))

    def test_single_requires_matching_history_and_quota(self):
        from pathlib import Path
        log = Mock(phase="peak-playing", directory=Path("."),
                   data={"pending": {"matches": 1, "tap_sessions": 1, "before": 12},
                         "before": {"points": 2100}})
        screen = Mock()
        screen.value.return_value = "0-1"
        with patch.object(bg.peak, "peak_home", return_value=True), \
                patch.object(bg.peak, "quota", return_value=11) as quota, \
                patch.object(bg.peak, "batch_scores", return_value={1: {"goals": [0, 1]}}), \
                patch.object(bg.peak, "recent_results", return_value={"unknown": 0}), \
                patch.object(bg.peak, "home_values", return_value={"points": 2103}):
            self.assertEqual(bg.single_result(screen, log)["delta"], 3)
            screen.value.return_value = "1-0"
            self.assertIsNone(bg.single_result(screen, log))
            screen.value.return_value = "0-1"
            quota.return_value = 10
            self.assertIsNone(bg.single_result(screen, log))
            quota.return_value = 11
            log.phase = "peak-credited"
            self.assertIsNone(bg.single_result(screen, log))
