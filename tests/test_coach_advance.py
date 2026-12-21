"""Offline acceptance tests for coach match page advancement."""

import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

import coach_advance as advance
from coach_skip import Decision, PREVIEW
from coach_tools import match_taps


def word(text, x, y):
    return {"text": text, "x": x - 1, "y": y - 1, "w": 2, "h": 2}


def frame(button=None):
    image = Image.new("RGB", PREVIEW)
    draw = ImageDraw.Draw(image)
    if button == "right":
        draw.rectangle((875, 592, 1090, 635), fill=(20, 18, 155))
    elif button == "left":
        draw.rectangle((30, 40, 268, 578), fill="white")
    elif button == "clock":
        draw.rectangle((256, 67, 330, 94), fill=(237, 220, 8))
    elif button == "replay":
        draw.rounded_rectangle((948, 52, 1085, 94), radius=20, fill="black", outline=(230, 10, 152), width=2)
        draw.rectangle((969, 65, 1003, 83), fill=(151, 151, 151))
        draw.rectangle((1042, 65, 1070, 82), fill="white")
        draw.polygon(((1052, 68), (1063, 74), (1052, 80)), fill="black")
    return image


def stats(title, *extra):
    return [word(title, 559, 183), word("控球率", 559, 206), word("射门", 559, 231), *extra]


class PageTests(unittest.TestCase):
    def test_half_time_needs_both_statistics_and_active_next(self):
        title = "半场时间"
        label = word("下一歩＞", 1047, 614)
        self.assertEqual(advance.classify(frame("right"), stats(title, label)),
                         Decision("half-time", (1047, 614)))
        self.assertEqual(advance.classify(frame(), stats(title, label)), Decision("half-time"))
        self.assertEqual(advance.classify(frame("right"), stats(title)), Decision("half-time"))
        self.assertEqual(advance.classify(frame("right"), [word(title, 559, 183), label]),
                         Decision("statistics-wait"))
        self.assertEqual(advance.classify(frame("right"), stats(title, label, label)), Decision("half-time"))

    def test_recognizes_extra_time_and_pens_as_distinct_pages(self):
        label = word("下一步", 1047, 614)
        replay = word("精彩回放", 507, 614)
        self.assertEqual(advance.classify(frame("right"), stats("加时賽结束", label)).page, "extra-time")
        self.assertEqual(advance.classify(frame("right"), stats("全场", label, word("球队阵容", 658, 615))).page,
                         "regulation")
        self.assertEqual(advance.classify(frame("right"), stats("全场", label, replay)).page, "full-time")
        self.assertEqual(advance.classify(frame("right"), stats("全场", label, replay, word("5点球3", 559, 158))).page,
                         "penalties-result")

    def test_ratings_click_left_next_and_ignore_suggestion(self):
        words = [word("球员评价", 694, 222), word("5.0", 610, 269),
                 word("6.0", 610, 290), word("5.5", 610, 310), word("建议", 129, 532)]
        label = word("下一步", 147, 341)
        self.assertEqual(advance.classify(frame("left"), words + [label]), Decision("player-rating", (147, 341)))
        upper_card = word("下一步", 147, 206)
        self.assertEqual(advance.classify(frame("left"), words + [upper_card]),
                         Decision("player-rating", (147, 206)))
        self.assertEqual(advance.classify(frame("left"), words), Decision("player-rating"))
        self.assertEqual(advance.classify(frame(), words + [label]), Decision("player-rating"))

    def test_rating_arrow_requires_full_time_and_white_card(self):
        words = [word("球员评价", 694, 222)] + [word("6.0", 610, y) for y in range(269, 390, 22)]
        card = frame()
        draw = ImageDraw.Draw(card)
        draw.rectangle((62, 60, 242, 524), fill="white")
        draw.line([(134, 275), (163, 294), (134, 315)], fill=(0, 150, 250), width=7)
        self.assertIsNone(advance.classify(card, words).point)
        words.append(word("全场", 693, 72))
        self.assertEqual(advance.classify(card, words), Decision("player-rating", (148, 340)))
        self.assertIsNone(advance.classify(frame(), words).point)

    def test_pause_and_replay_override_visible_next(self):
        words = stats("半场时间", word("下一步", 1047, 614))
        for label, expected in (("放弃比赛", "pause-or-dialog"), ("比赛回放", "replay-wait")):
            with self.subTest(label=label):
                self.assertEqual(advance.classify(frame("right"), words + [word(label, 150, 90)]),
                                 Decision(expected))

    def test_short_replay_requires_title_and_the_icon_inside_colored_control(self):
        title = word("比赛回放", 182, 90)
        self.assertEqual(advance.classify(frame("replay"), [title]), Decision("short-replay", (1056.5, 74)))
        self.assertEqual(advance.classify(frame("replay"), []), Decision("replay-wait"))
        key_only = frame("replay")
        ImageDraw.Draw(key_only).rectangle((1042, 65, 1070, 82), fill="black")
        self.assertEqual(advance.classify(key_only, [title]), Decision("replay-wait"))

    def test_replay_controls_are_ignored_on_conflicting_pages(self):
        title = word("比赛回放", 182, 90)
        for conflict in [word("精彩回放", 515, 611), word("隐藏", 162, 600), word("1/23", 560, 588),
                         word("B 跳过比赛", 967, 65), word("16:43", 318, 80)]:
            with self.subTest(conflict=conflict["text"]):
                self.assertEqual(advance.classify(frame("replay"), [title, conflict]), Decision("replay-wait"))

    def test_settlement_and_start_are_only_handoffs(self):
        label = word("下一步", 1047, 614)
        self.assertEqual(advance.classify(frame("right"), [label, word("前往比賽", 145, 182)]),
                         Decision("outside-match"))
        self.assertEqual(advance.classify(frame("right"), [label, word("积分+22", 710, 526), word("退出", 1053, 615)]),
                         Decision("settlement"))
        self.assertEqual(advance.classify(frame("clock"), [label, word("83:52", 265, 70)]), Decision("match-hud"))
        self.assertEqual(advance.classify(frame(), [word("83:52", 265, 70)]), Decision("unknown-wait"))


class AdvanceTests(unittest.TestCase):
    def simulate(self, observed):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            game = Mock()
            game.image = root / "temporary.jpg"
            game.image.touch()

            def captures():
                for sample in observed:
                    if isinstance(sample, tuple):
                        decision, frame_bytes = sample
                        game.image.write_bytes(frame_bytes)
                        yield decision
                    else:
                        yield sample

            game.capture.side_effect = captures()
            with patch.object(advance.time, "monotonic", return_value=0), patch.object(advance.time, "sleep"):
                result = advance.advance(game, 40, 2, root)
            proof = sorted(path.name for path in root.glob("*.jpg") if path.name not in {"temporary.jpg", "last-frame.jpg"})
            events = [json.loads(line) for line in (root / "events.jsonl").read_text().splitlines()]
            clicks = [event for event in events if event["event"] == "click-sent"]
            self.assertEqual([event["page"] for event in clicks], result["clicked"])
            self.assertTrue(all(event["screenshot"] in proof for event in clicks))
            self.assertEqual(events[-1]["event"], result["status"])
            return result, game.action.call_args_list, proof

    def test_no_repeat_after_unknown_frames_and_settlement_handoff(self):
        half = Decision("half-time", (1047, 614))
        rating = Decision("player-rating", (147, 341))
        result, calls, proof = self.simulate(
            [half, half, Decision("unknown-wait"), half, rating, rating, Decision("settlement")]
        )
        self.assertEqual([call.args for call in calls], [((1047, 614),), ((147, 341),)])
        self.assertEqual(result["clicked"], ["half-time", "player-rating"])
        self.assertEqual(result["status"], "handoff")
        self.assertEqual(result["page"], "settlement")
        self.assertEqual(proof, ["01-half-time.jpg", "02-player-rating.jpg"])

    def test_active_hud_after_rating_yields_control(self):
        rating = Decision("player-rating", (147, 341))
        result, calls, _ = self.simulate([rating, Decision("match-hud")])
        self.assertEqual(result["page"], "next-match-hud")
        self.assertEqual(len(calls), 1)

    def test_replay_is_saved_as_evidence_without_input(self):
        replay = Decision("replay-wait")
        _, calls, proof = self.simulate([replay, replay, Decision("settlement")])
        self.assertEqual(proof, ["replay-observed.jpg"])
        self.assertEqual(calls, [])

    def test_second_replay_requires_a_fresh_frame_after_play_has_resumed(self):
        replay = Decision("short-replay", (1056.5, 74))
        hud = Decision("match-hud")
        result, calls, _ = self.simulate(
            [(replay, b"first"), (replay, b"first later"), Decision("unknown-wait"),
             (replay, b"second"), hud, (replay, b"first"), (replay, b"second"), Decision("settlement")]
        )
        self.assertEqual(result["clicked"], ["short-replay", "short-replay"])
        self.assertEqual([call.args for call in calls], [((1056.5, 74),), ((1056.5, 74),)])


class FixedTapTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.stop_file = self.directory / "STOP_TAPS"
        self.window = {"owner": "eFootballOnline.exe", "id": 7, "pid": 9, "onscreen": True,
                       "bounds": {"X": 359, "Y": 167, "Width": 1280, "Height": 748}}
        self.info = {"front": 9, "windows": [self.window]}
        self.enter_patch(match_taps.session, "read_info", return_value=self.info)
        self.click = self.enter_patch(match_taps.session, "click_at")

    def enter_patch(self, target, name, **kwargs):
        patcher = patch.object(target, name, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_timer_only_clicks_on_schedule_and_expires_without_any_capture(self):
        now = 0
        samples = []

        def wait(seconds):
            nonlocal now
            now += seconds

        self.enter_patch(advance.GameWindow, "capture", side_effect=AssertionError("unexpected screenshot"))
        self.enter_patch(match_taps.time, "monotonic", side_effect=lambda: now)
        self.enter_patch(threading.Event, "wait", side_effect=wait)
        self.click.side_effect = lambda window, point, size: samples.append((now, point))
        result = advance.run_match(None, 6, 2, self.directory, self.stop_file)
        self.assertEqual(samples, [(0, (200, 300)), (2, (1020, 614)), (4, (200, 300))])
        self.assertEqual((result["status"], result["tap_count"], now), ("time-limit", 3, 6))
        self.assertEqual(len((self.directory / "taps.jsonl").read_text().splitlines()), 3)

    def test_slow_end_observer_does_not_delay_clicks_and_settlement_stops_them(self):
        three_taps = threading.Event()
        game = Mock()
        game.image = self.directory / "sample.jpg"
        game.image.touch()

        def slow_capture():
            if not three_taps.wait(1):
                self.fail("timer waited for screen recognition")
            return Decision("settlement")

        def tap(*args):
            if self.click.call_count == 3:
                three_taps.set()

        game.capture.side_effect = slow_capture
        self.click.side_effect = tap
        result = advance.run_match(game, 2, 0.05, self.directory, self.stop_file)
        self.assertEqual((result["status"], result["page"], result["tap_count"]), ("handoff", "settlement", 3))
        self.assertTrue((self.directory / "stop-frame.jpg").is_file())
        game.action.assert_not_called()

    def test_stop_file_before_or_during_a_window_check_sends_no_click(self):
        self.stop_file.touch()
        result = advance.run_match(None, 2, 0.05, self.directory, self.stop_file)
        self.assertEqual(result["tap_count"], 0)
        self.stop_file.unlink()

        def request_stop():
            self.stop_file.touch()
            return self.info

        self.enter_patch(match_taps.session, "read_info", side_effect=request_stop)
        result = advance.run_match(None, 2, 0.05, self.directory, self.stop_file)
        self.assertEqual(result["status"], "stopped")
        self.click.assert_not_called()

    def test_losing_foreground_stops_instead_of_clicking_the_desktop(self):
        self.click.side_effect = lambda *args: self.info.update(front=22)
        with self.assertRaisesRegex(RuntimeError, "失去前台"):
            advance.run_match(None, 2, 0.01, self.directory, self.stop_file)
        self.click.assert_called_once()

    def test_frozen_window_identity_rejects_replacement(self):
        self.click.side_effect = lambda *args: self.info.update(windows=[{**self.window, "id": 19}])
        with self.assertRaisesRegex(RuntimeError, "窗口或尺寸已改变"):
            advance.run_match(None, 2, 0.01, self.directory, self.stop_file)
        self.click.assert_called_once()

    def test_use_skip_pause_for_pending_instructions_then_recheck_live_game(self):
        game = Mock()
        order = []
        def segment(game, *_args):
            order.append(game.scanner)
            return {"status": "handoff", "page": "eligible-hud", "tap_count": 1}
        prepare = self.enter_patch(advance.individual_instructions, "prepare",
                                   side_effect=["pause-pending", "verified"])
        self.enter_patch(advance, "run_match", side_effect=segment)
        skip = self.enter_patch(advance.coach_skip, "attempt", side_effect=[
            {"status": "instructions-first", "page": "pause-skip-card"},
            {"status": "confirmation-sent"}])
        result = advance.play_one(game, self.directory, self.stop_file)
        self.assertEqual(prepare.call_count, 2)
        self.assertEqual(order, [advance.scan_for_pending_instructions, advance.scan_end_or_skip])
        self.assertEqual([c.kwargs["defer_for_instructions"] for c in skip.call_args_list], [True, False])
        self.assertEqual(result["individual_instructions"], "verified")
        self.assertNotEqual(result["instruction_pause"], result["official_skip"]["evidence"])
        self.assertEqual(result["official_skip"]["status"], "confirmation-sent")

    def test_ratings_finish_this_match_and_leave_official_settlement_visible(self):
        game = Mock()
        game.image = self.directory / "sample.jpg"
        game.image.touch()
        game.capture.side_effect = [Decision("player-rating"), Decision("player-rating", (147, 208)),
                                    Decision("settlement")]
        result = advance.run_match(game, 2, 0.01, self.directory, self.stop_file)
        self.assertEqual((result["status"], result["page"], result["clicked"]),
                         ("handoff", "settlement", ["player-rating"]))
        game.action.assert_called_once_with((147, 208))


if __name__ == "__main__":
    unittest.main()
