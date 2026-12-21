"""Offline regression tests for the official skip controls."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

import coach_skip
from coach_tools import session


def word(text, x, y):
    return {"text": text, "x": x - 1, "y": y - 1, "w": 2, "h": 2}


def frame(*badges):
    image = Image.new("RGB", coach_skip.PREVIEW, "black")
    draw = ImageDraw.Draw(image)
    for x, y in badges:
        draw.ellipse((x - 10, y - 10, x + 10, y + 10), fill=(40, 169, 71))
    return image


class ClassificationTests(unittest.TestCase):
    def test_hud_needs_clock_text_and_green_check(self):
        clock = word("81:13", 292, 81)
        skip = word("B 跳过比赛", 955, 64)
        self.assertEqual(coach_skip.classify(frame((1087, 62)), [clock, skip]).page, "eligible-hud")
        self.assertEqual(coach_skip.classify(frame(), [clock, skip]).page, "no-eligible-control")
        self.assertEqual(coach_skip.classify(frame((1087, 62)), [skip]).page, "no-eligible-control")
        self.assertEqual(coach_skip.classify(frame((1087, 62)), [clock, word("请求暂停", 955, 64)]).page,
                         "no-eligible-control")

    def test_replay_title_overrides_shared_b_label(self):
        words = [word("比赛回放", 150, 89), word("B 跳过比赛", 955, 64), word("52:09", 293, 81)]
        self.assertEqual(coach_skip.classify(frame((1087, 62)), words).page, "replay")

    def test_pause_click_is_skip_card_label_and_requires_win(self):
        skip = word("跳过比赛", 144, 125)
        replay = word("比赛回放", 144, 266)
        win = word("对局获胜", 143, 151)
        decision = coach_skip.classify(frame(), [skip, replay, win, word("放弃", 145, 535)])
        self.assertEqual(decision, coach_skip.Decision("pause-skip-card", (144, 125)))
        self.assertEqual(coach_skip.classify(frame(), [skip, replay]).page, "no-eligible-control")

    def test_confirm_requires_unique_control_winning_text_and_green_condition(self):
        control = word("确认跳过", 558, 441)
        condition = word("累计进球３个且领先", 405, 288)
        win = word("以当前比分跳过，对局获胜", 562, 230)
        words = [control, condition, win]
        eligible = frame((783, 288))
        self.assertEqual(coach_skip.classify(eligible, words), coach_skip.Decision("confirm-win", (558, 441)))
        self.assertEqual(coach_skip.classify(frame(), words).page, "unverified-confirmation")
        self.assertEqual(coach_skip.classify(eligible, [control, condition]).page, "unverified-confirmation")
        self.assertEqual(coach_skip.classify(eligible, [*words, control]).page, "unverified-confirmation")
        self.assertEqual(coach_skip.classify(eligible, [control, win, word("累计进球2个", 405, 288)]).page,
                         "unverified-confirmation")

    def test_unknown_preview_never_offers_an_action(self):
        self.assertEqual(coach_skip.classify(Image.new("RGB", (640, 360)), []).page,
                         "unsupported-window-size")


class AttemptTests(unittest.TestCase):
    def simulate(self, decisions, **options):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            game = Mock()
            game.image = root / "existing.jpg"
            game.image.touch()
            game.capture.side_effect = decisions
            with patch.object(coach_skip.time, "sleep"), patch.object(
                coach_skip.time, "monotonic", side_effect=[0, *range(len(decisions)), 10]
            ):
                result = coach_skip.attempt(game, len(decisions) + 1, root, **options)
            return result, [call.args for call in game.action.call_args_list]

    def test_pending_instructions_get_pause_before_clicking_card(self):
        result, actions = self.simulate([
            coach_skip.Decision("eligible-hud"),
            coach_skip.Decision("pause-skip-card", (143, 125)),
        ], defer_for_instructions=True)
        self.assertEqual(actions, [()])
        self.assertEqual(result["status"], "instructions-first")
        self.assertFalse(result["settled"])

    def test_waits_through_replay_after_key_and_confirms_once(self):
        result, actions = self.simulate([
            coach_skip.Decision("eligible-hud"),
            coach_skip.Decision("replay"),
            coach_skip.Decision("eligible-hud"),
            coach_skip.Decision("pause-skip-card", (143, 125)),
            coach_skip.Decision("confirm-win", (558, 441)),
        ])
        self.assertEqual(actions, [(), (), ((143, 125),), ((558, 441),)])
        self.assertEqual(result["status"], "confirmation-sent")
        self.assertFalse(result["settled"])

    def test_never_retries_confirmation_or_accepts_unobserved_pause(self):
        result, actions = self.simulate([
            coach_skip.Decision("pause-skip-card", (143, 125)),
            coach_skip.Decision("confirm-win", (558, 441)),
            coach_skip.Decision("confirm-win", (558, 441)),
        ])
        self.assertFalse(actions)
        self.assertEqual(result["status"], "no-confirmation")

    def test_key_attempts_are_bounded_even_when_hud_stays_visible(self):
        result, actions = self.simulate([coach_skip.Decision("eligible-hud")] * 5)
        self.assertEqual(actions, [()] * coach_skip.MAX_KEY_ATTEMPTS)
        self.assertEqual(result["status"], "no-confirmation")


class HelperTests(unittest.TestCase):
    def test_window_capture_retries_only_the_original_foreground_window(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(coach_skip.time, "sleep"):
            scan = Mock(return_value="new frame")
            game = coach_skip.GameWindow(coach_skip.PROJECT_HELPERS, Path(directory), scanner=scan)
            w = dict(owner=coach_skip.WINDOW_OWNER, pid=33, id=12, bounds={"X": 8}, onscreen=True)
            game.pinned = (w["pid"], w["id"], w["bounds"])
            game.metadata.write_text(json.dumps(w))
            failed = subprocess.CalledProcessError(1, "shot", stderr="could not create image from window")
            current = json.dumps(dict(windows=[w], front=w["pid"]))
            with patch.object(coach_skip, "run", side_effect=[failed, current, ""]) as run:
                self.assertEqual(game.capture(), "new frame")
                self.assertEqual([c.args for c in run.call_args_list], [
                    (*game.session, "shot"), (game.window_info,), (*game.session, "shot")
                ])
            scan.reset_mock()
            for front, window in [(12, w), (33, dict(w, id=13)), (33, dict(w, bounds={"X": 9}))]:
                other = json.dumps(dict(windows=[window], front=front))
                with patch.object(coach_skip, "run", side_effect=[failed, other]):
                    with self.assertRaises(RuntimeError):
                        game.capture()
            with patch.object(coach_skip, "run", side_effect=[failed, current] * 3 + [""]):
                self.assertEqual(game.capture(), "new frame")
            timeout = subprocess.CalledProcessError(
                1, "shot", stderr="Command '/usr/sbin/screencapture' timed out after 7 seconds")
            with patch.object(coach_skip, "run", side_effect=[timeout, current, ""]):
                self.assertEqual(game.capture(), "new frame")
            scan.reset_mock()
            for failures in ([failed, current] * 3 + [failed], [timeout, current, timeout],
                             [subprocess.CalledProcessError(1, "shot", stderr="denied")]):
                with patch.object(coach_skip, "run", side_effect=failures):
                    with self.assertRaises(subprocess.CalledProcessError):
                        game.capture()
            scan.assert_not_called()

    def test_uses_project_helpers_for_new_evidence_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            self.assertEqual(coach_skip.select_helpers(run_dir), coach_skip.PROJECT_HELPERS)
            (run_dir / "session.py").touch()
            self.assertEqual(coach_skip.select_helpers(run_dir), coach_skip.PROJECT_HELPERS)
            (run_dir / "window_info").touch()
            self.assertEqual(coach_skip.select_helpers(run_dir), run_dir)

    def test_does_not_use_other_run_if_evidence_directory_missing(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(RuntimeError, "本轮证据目录不存在"):
                coach_skip.select_helpers(Path(directory) / "missing")

    def test_fallback_checks_foreground_size_and_coordinate_projection(self):
        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            bounds = {"X": 100, "Y": 200, "Width": 1280, "Height": 748}
            window = {"owner": session.OWNER, "pid": 333, "id": 451, "onscreen": True, "bounds": bounds}
            (run_dir / "game.json").write_text(json.dumps({**window, "preview": [1120, 655]}))
            current = {"front": 222, "windows": [window]}
            with patch.object(session, "HERE", run_dir), patch.object(
                session, "read_info", return_value=current
            ), patch.object(session.sys, "argv", ["session.py", "game", "direct", "560", "327.5"]), patch.object(
                session.subprocess, "run"
            ) as command, patch.object(session, "screen_point_owner", side_effect=[222, None, 333]) as owner:
                with self.assertRaises(SystemExit):
                    session.main()
                current["front"] = 333
                window["bounds"] = {**bounds, "X": 101}
                with self.assertRaises(SystemExit):
                    session.main()
                command.assert_not_called()
                window["bounds"] = bounds
                for _ in range(2):
                    with self.assertRaisesRegex(RuntimeError, "无法核实点击对象"):
                        session.main()
                command.assert_not_called()
                session.main()
                owner.assert_called_with(740.0, 574.0)
                command.assert_called_once_with([session.MACTL, "click", "740.0", "574.0"], check=True, timeout=5)


if __name__ == "__main__":
    unittest.main()
