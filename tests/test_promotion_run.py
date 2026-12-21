import unittest
from unittest.mock import Mock, patch

from PIL import ImageDraw

from modes import promotion, promotion_rewards
from coach_tools import pc_defense
from coach_tools.navigation import Screen
from test_ladder_run import menu


class PromotionTests(unittest.TestCase):
    def test_master_cup_blocks_retry_cost_and_unmarked_difficulty(self):
        s = menu(("球队实力", 166, 124), ("阵容管理", 510, 615),
                 ("通关随机奖励累计领取3/10次", 918, 514), ("阿森纳", 719, 345),
                 ("晋级挑战", 563, 136), ("重试次数0/3", 556, 514), ("重新挑战", 1032, 614))
        ImageDraw.Draw(s.image).rectangle((500, 203, 554, 228), fill=(230, 226, 2))
        game, log = Mock(), Mock()
        game.capture.return_value = s
        log.data = {"options": {"until_before": "顶尖球员"}}
        with self.assertRaisesRegex(RuntimeError, "没有标明难度"):
            promotion.request_stage(game, log)
        log.data = {"options": {"goal": "matches"}}
        with patch.object(promotion, "coach_selected", return_value=True):
            with self.assertRaisesRegex(RuntimeError, "没有显示前往比赛"):
                promotion.request_stage(game, log)
        game.action.assert_not_called()

    def test_difficulty_limit_stops_before_any_input(self):
        s = menu(("球队实力", 166, 124), ("阵容管理", 510, 615),
                 ("通关随机奖励累计领取5/18次", 775, 553), ("多特蒙德", 638, 256),
                 ("顶尖球员", 636, 296), ("6", 591, 105), ("前往比赛>", 1040, 615))
        ImageDraw.Draw(s.image).rectangle((578, 92, 669, 98), fill=(243, 47, 143))
        game, log = Mock(), Mock()
        game.capture.return_value = s
        log.data = {"options": {"until_before": "顶尖球员"}}
        log.event.return_value = {"image": "official-home.jpg"}
        self.assertFalse(promotion.request_stage(game, log))
        self.assertEqual(log.save.call_args.args, ("limit-reached",))
        self.assertEqual(log.save.call_args.kwargs["boundary"]["stage"], 6)
        game.action.assert_not_called()

    def test_missing_effect_number_does_not_undercount_a_card(self):
        words = [("增幅道具", 143, 96), ("选择一个增幅道具", 561, 550)]
        for x in (110, 422, 733):
            words.extend([("道具",x+146,199),("能力加成",x+55,272),("控球",x+42,310),("+4",x+254,310)])
        self.assertEqual([c["values"] for c in promotion.item_cards(menu(*words))], [[4],[4],[4]])
        words.append(("跳起", 153, 357))
        self.assertIsNone(promotion.item_cards(menu(*words)))

    def test_manual_reward_waits_for_the_user(self):
        game, log = Mock(), Mock()
        log.data = {"pending": {}, "options": {"reward": "manual"}}
        game.capture.return_value = menu(("增幅道具", 143, 96))
        with patch.object(promotion, "finish_rewards", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "手动选择"):
                promotion_rewards.advance(game, log)
        game.action.assert_not_called()
