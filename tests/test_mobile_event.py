import json
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

import mobile_event as event


def word(text, x=500, y=300):
    return dict(text=text, x=x-10, y=y-10, w=20, h=20)


def panel(minutes, balance):
    return [word("获得赛事币", 970, 125), word(str(balance), 1360, 120),
            word(f"今日观赛2分钟 {minutes}/2", 1100, 223), word("赛事币×200", 1050, 255),
            word("每周观赛2天2/2", 1100, 567), word("赛事币x200", 1050, 603)]


class MobileEvent(unittest.TestCase):
    def test_verify_saved_receipt(self):
        folder = Mock()
        folder.glob.return_value = []
        with self.assertRaisesRegex(SystemExit, "缺少"):
            event.verify(folder)
        folder.glob.return_value = [event.ROOT / "event-1-receipt.jpg"]
        with patch.object(event.subprocess, "check_output", return_value=json.dumps(panel(2, 500))), \
             patch.object(event.Image, "open", return_value=Image.new("RGB", event.SIZE)), \
             patch.object(event, "icon", side_effect=["可领取", "已领取"]):
            with self.assertRaisesRegex(SystemExit, "待核"):
                event.verify(folder)
            event.verify(folder)

    def test_open_and_guard_login(self):
        tabs = [word(t) for t in ("每日福利", "登录活动", "每日任务")]
        self.assertEqual(event.page(tabs + [word("X", 1414, 78)])[0], "推荐")
        with self.assertRaises(SystemExit):
            event.page(tabs + [word("请登录")])
        self.assertEqual(event.page([word(t) for t in ("主页", "比赛", "商城", "俱乐部", "签约")])[0], "主页")
        self.assertEqual(event.page([word("赛事总览", 735, 195)])[0], "赛事总览")

    def test_promo_close_without_ocr_x(self):
        tabs = [word(t) for t in ("推荐", "福利", "社区")]
        im = Image.new("RGB", event.SIZE, "white")
        self.assertIsNone(event.page(tabs, im)[1])
        draw = ImageDraw.Draw(im)
        draw.rectangle((1390, 50, 1440, 100), fill="black")
        for dx in (-12, 12):
            draw.line((1416-dx, 65, 1416+dx, 89), fill="white", width=5)
        self.assertEqual(event.page(tabs, im), ("活动公告", (1416, 77)))
        self.assertIsNone(event.page(tabs[:-1], im)[1])
        with self.assertRaises(SystemExit):
            event.page(tabs + [word("验证码")], im)

    def test_only_daily_row(self):
        self.assertEqual(event.page([word("获得賽事币", 970, 125)])[0], "任务")
        words = panel(2, 300)
        self.assertEqual(event.daily(words), (2, 223, 300, 200))
        for index in (1, 2, 3):
            self.assertIsNone(event.daily(words[:index]+words[index+1:]))
        self.assertIsNone(event.daily(words+[words[2]]))
        self.assertIsNone(event.page([word("领取奖励成功，请前往收件箱查看。")])[1])

    def test_arrow_check_and_empty(self):
        im = Image.new("RGB", event.SIZE, "white")
        draw = ImageDraw.Draw(im)
        for y in (236, 351):
            draw.ellipse((1364, y-22, 1408, y+22), outline="dodgerblue", width=4)
        draw.line([(1386, 222), (1386, 247)], fill="dodgerblue", width=4)
        draw.line([(1375, 236), (1386, 247), (1397, 236)], fill="dodgerblue", width=5)
        draw.line([(1375, 351), (1383, 359), (1397, 340)], fill="dodgerblue", width=5)
        self.assertEqual(event.icon(im, 236), "可领取")
        self.assertEqual(event.icon(im, 351), "已领取")
        self.assertIsNone(event.icon(im, 466))

    def test_claim_receipt_then_no_repeated_click(self):
        popup = [word("领取成功"), word("确定", 739, 690), word("请前往收件箱收取物品"),
                 word("赛事币x200", 739, 527)]
        frames = [panel(0, 300), panel(1, 300), panel(2, 300), popup, panel(2, 500), panel(2, 500)]
        with patch.object(event.ready, "active_window", return_value=(event.SIZE, "1")), \
             patch.object(event.mobile, "capture"), patch.object(event.time, "sleep"), \
             patch.object(event.subprocess, "check_output", side_effect=map(json.dumps, frames)), \
             patch.object(event, "icon", side_effect=["可领取", "已领取", "已领取"]), \
             patch.object(event.mobile, "point_click") as click:
            event.run(Mock(), event.ROOT)
            self.assertEqual([call.args[-1] for call in click.call_args_list], [(1386, 236), (739, 690)])
            event.run(Mock(), event.ROOT)
            self.assertEqual(click.call_count, 2)
