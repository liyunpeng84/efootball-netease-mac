from runtime_paths import TEAM
import tempfile
import unittest
from unittest.mock import Mock

from PIL import Image

from coach_tools.navigation import Screen
from modes import championship
from run_state import RunState


def screen(*labels):
    words = [dict(text=t, x=x-1, y=y-1, w=2, h=2) for t, x, y in labels]
    return Screen(Image.new("RGB", (1120, 655)), words)


class TournamentTests(unittest.TestCase):
    def test_schedule_only_clicks_the_explicit_next_button(self):
        heading = [("冠军杯", 110, 63), ("西班牙联赛冠军赛", 267, 63), ("小组赛1", 155, 137), ("重置", 494, 615)]
        self.assertIsNone(championship.entry(screen(*heading), None).point)
        schedule = screen(*heading, ("下一步>", 1045, 615))
        self.assertEqual(championship.entry(schedule, None).point, (1045, 615))

    def test_never_reenters_completed_round_or_manual_entry(self):
        heading = [("决战32强", 680, 140), ("下个对手", 520, 360), ("下场比赛:小组赛第2场", 548, 207)]
        detail = screen(*heading, ("手动入场>", 1040, 615))
        self.assertIsNone(championship.entry(detail, None).point)
        with tempfile.TemporaryDirectory() as tmp:
            log = RunState(tmp, mode="championship", target="current-entry")
            log.save("cup-home", matches=[{"stage": "小组赛第2场"}])
            game = Mock()
            with self.assertRaises(RuntimeError):
                championship.start(game, log, detail, (1040, 615))
            game.action.assert_not_called()

    def test_results_belong_to_pending_round_and_modal_precedes_background_schedule(self):
        results = screen(("小组赛1", 124, 97), ("2000-01-0112:00:00", 558, 244),
                         ("3:0", 561, 280), ("下一步>", 1047, 615))
        self.assertEqual(championship.round_results(results, "小组赛第1场").point, (1047, 615))
        self.assertIsNone(championship.round_results(results, "小组赛第2场"))
        points = screen(("冠军杯", 110, 63), ("西班牙联赛冠军赛", 267, 63), ("小组赛1", 155, 137),
                        ("下一步>", 1045, 615), ("获得的活动积分", 556, 361), ("继续", 560, 485))
        self.assertEqual(championship.entry(points, None).point, (560, 485))

    def test_knockout_outcome_needs_final_score_or_penalty_winner(self):
        score = {"home": "对手", "away": TEAM, "goals": [1, 1]}
        self.assertIsNone(championship.knockout_outcome("决赛", score))
        win = {**score, "penalties": [3, 4]}
        loss = {**score, "penalties": [4, 3]}
        self.assertIsNone(championship.knockout_outcome("小组赛第3场", loss))
        self.assertIsNone(championship.knockout_outcome("半決赛", win))
        self.assertEqual(championship.knockout_outcome("半決赛", loss), "淘汰")
        self.assertEqual(championship.knockout_outcome("决赛", win), "冠军")
        self.assertEqual(championship.knockout_outcome("决赛", loss), "亚军")
