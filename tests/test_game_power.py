import base64
import json
from datetime import datetime
import unittest
from contextlib import ExitStack
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import call, patch

import game_power


class LauncherTests(unittest.TestCase):
    def test_only_latest_success_from_current_game_session_counts(self):
        started = datetime(2025, 1, 1)
        event = dict(gameid="ma172", step="ntGameLoginSuccess_sauthCallback",
                     res_code=200, timestamp="2025-01-01 01:00:00")
        with TemporaryDirectory() as folder:
            path = Path(folder) / "log"
            def append(**changes):
                with path.open("ab") as f:
                    f.write(base64.b64encode(json.dumps(dict(event, **changes)).encode()) + b"\r\n")
            append()
            self.assertEqual(game_power.login_callback(path, started), "2025-01-01T01:00:00")
            self.assertIsNone(game_power.login_callback(path, datetime(2025, 1, 2)))
            for changes in [dict(step="login_start"), dict(gameid="other"), dict(res_code=401)]:
                append(**changes)
                self.assertIsNone(game_power.login_callback(path, started))


    @patch.object(game_power.subprocess, "run")
    def test_restore_only_a_single_hidden_fever_window(self, run):
        window = dict(owner=game_power.FEVER, pid=123, onscreen=False, title="网易发烧游戏",
                      bounds={"Width": 1299, "Height": 751})
        for windows in ([], [dict(window, title="公告")], [window, window],
                        [dict(window, onscreen=True)], [window, dict(window, owner=game_power.GAME)]):
            self.assertFalse(game_power._restore_minimized_launcher({"windows": windows}))
        run.assert_not_called()
        self.assertTrue(game_power._restore_minimized_launcher({"windows": [window]}))
        run.assert_called_once()
        self.assertIn("unix id is 123", run.call_args.args[0][-1])
        self.assertIn('attribute "AXMinimized"', run.call_args.args[0][-1])

    @patch.object(game_power.time, "sleep")
    @patch.object(game_power.session, "read_info")
    @patch.object(game_power.subprocess, "run")
    def test_shortcut_only_reopens_if_same_window_stays_minimized(self, run, read_info, sleep):
        hidden = dict(id=9, owner=game_power.FEVER, pid=123, onscreen=False, title="网易发烧游戏",
                      bounds={"Width": 1299, "Height": 751})
        run.return_value.stdout = "minimized\n"
        with TemporaryDirectory() as tmp, patch.object(game_power, "LAUNCHER", Path(tmp)):
            for current in ([dict(hidden, onscreen=True)], [dict(hidden, id=10)],
                            [hidden, dict(hidden, owner=game_power.GAME)], [hidden]):
                run.reset_mock()
                read_info.return_value = {"windows": current}
                game_power._restore_minimized_launcher({"windows": [hidden]})
                if current == [hidden]:
                    run.assert_called_with(["/usr/bin/open", Path(tmp)], check=True, timeout=20)
                else:
                    run.assert_called_once()

    def test_stalled_mac_shortcut_retries_once_only_if_no_game_or_launcher_started(self):
        for process in (None, game_power.FEVER, game_power.GAME):
            with self.subTest(process=process), TemporaryDirectory() as tmp, ExitStack() as stack:
                root = Path(tmp)
                cxstart, shortcut = root / "cxstart", root / "网易发烧游戏.lnk"
                cxstart.touch()
                shortcut.touch()
                for name, path in (("ROOT", root), ("LAUNCHER", root), ("CXSTART", cxstart),
                                   ("BOTTLE_SHORTCUT", shortcut)):
                    stack.enter_context(patch.object(game_power, name, path))
                observed = [{"command": process}] if process else []
                stack.enter_context(patch.object(game_power, "ensure_input_allowed",
                                                 side_effect=[{"processes": []}, {"processes": observed}]))
                stack.enter_context(patch.object(game_power, "ensure_no_controller"))
                stack.enter_context(patch.object(game_power.session, "read_info", return_value={"windows": []}))
                stack.enter_context(patch.object(game_power.time, "monotonic", side_effect=count(step=2)))
                stack.enter_context(patch.object(game_power.time, "sleep"))
                run = stack.enter_context(patch.object(game_power.subprocess, "run"))
                with self.assertRaisesRegex(RuntimeError, "未捕获到游戏或启动器画面"):
                    game_power.start()
                expected = [call(["/usr/bin/open", root], check=True, timeout=20)]
                if not process:
                    expected.append(call([cxstart, "--bottle", game_power.LAUNCHER_BOTTLE,
                                          "--no-wait", shortcut], check=True, timeout=20))
                self.assertEqual(run.call_args_list, expected)

    def test_start_requires_verified_efootball_selection(self):
        start = [(">开始游戏", (860, 518))]
        self.assertEqual(game_power._start_control(start), (None, None))
        self.assertEqual(
            game_power._start_control([("实况足球ONLINE", (135, 130)), *start]),
            ("start", (860, 518)),
        )

    def test_triangle_play_icon(self):
        button = ("▶开始游戏", (858, 519))
        self.assertEqual(game_power._start_control([button]), (None, None))
        self.assertEqual(game_power._start_control([("实况足球ONLINE", (135, 134)), button]),
                         ("start", button[1]))

    def test_small_tab_ocr_error_requires_large_title_and_online_subtitle(self):
        labels = [("实沉足球ONLINE", (135, 134)), ("实况足球", (197, 201)),
                  ("ONLINE", (198, 225)), ("开始游戏", (869, 517))]
        self.assertEqual(game_power._start_control(labels), ("start", (869, 517)))
        for n in range(3):
            self.assertEqual(game_power._start_control(labels[:n] + labels[n + 1:]), (None, None))

    def test_selected_launcher_update_is_recognized_without_clicking(self):
        selected = [("实况足球ONLINE", (135, 134)), ("我的游戏", (315, 96))]
        self.assertEqual(game_power._start_control([*selected, ("公更新", (857, 519))]),
                         ("update", (857, 519)))
        self.assertEqual(game_power._start_control([*selected, ("更新", (110, 280))])[0], "library")

    def test_ambiguous_start_buttons_are_ignored(self):
        items = [
            ("实况足球ONLINE", (135, 130)),
            (">开始游戏", (860, 518)),
            ("开始游戏", (820, 600)),
        ]
        self.assertEqual(game_power._start_control(items), (None, None))


class StopTests(unittest.TestCase):
    @patch.object(game_power, "_cancel_stale_launcher_warning", return_value=True)
    @patch.object(game_power, "_wait_for_exit")
    @patch.object(game_power, "_quit")
    @patch.object(game_power, "session")
    @patch.object(game_power, "ensure_no_controller")
    @patch.object(game_power, "ensure_input_allowed")
    @patch.object(game_power, "task_processes")
    def test_stale_launcher_warning_is_retried_before_crossover(
        self, processes, _allowed, _controller, session, quit_app, wait_for_exit, cancel,
    ):
        game = {"pid": 1, "command": "C:\\games\\eFootballOnline.exe"}
        fever = {"pid": 2, "command": "C:\\FeverGamesInstaller.exe"}
        crossover = {"pid": 3, "command": "/Applications/CrossOver.app/Contents/MacOS/CrossOver"}
        shortcut = {"pid": 4, "command": str(game_power.LAUNCHER / "Contents/MacOS/Menu Helper")}
        processes.side_effect = [[game, fever, shortcut, crossover], [fever, shortcut, crossover],
                                 [shortcut, crossover], [crossover], []]
        session.read_info.return_value = {"windows": []}
        wait_for_exit.side_effect = [
            (False, [fever, shortcut, crossover]), (True, [fever, shortcut, crossover]),
            (False, [shortcut, crossover]), (False, [crossover]), (False, []),
        ]
        with patch.object(game_power.time, "sleep"):
            result = game_power.stop()
        self.assertEqual(result["state"], "STOPPED")
        cancel.assert_called_once_with(2)
        self.assertEqual(quit_app.call_args_list, [
            call(1, game_power.GAME), call(2, game_power.FEVER),
            call(2, game_power.FEVER), call(4, game_power.SHORTCUT_HELPER), call(3, game_power.CROSSOVER),
        ])


if __name__ == "__main__":
    unittest.main()
