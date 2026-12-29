import json
import unittest
from unittest.mock import Mock, patch

from PIL import Image
import mobile
import mobile_ready as ready


def words(*names):
    return [dict(x=600, y=450, w=80, h=40, text=t) for t in names]


def board(clock, away="BBB"):
    return [dict(x=x, y=82, text=t) for x,t in [(50,"AAA"), (210,away), (290,clock)]]


class MobileReady(unittest.TestCase):
    def run_frames(self, frames, **kwargs):
        with patch.object(ready, "launch") as launch, patch.object(mobile, "capture"), \
                patch.object(mobile, "point_click") as click, patch.object(ready.time, "sleep"), \
                patch.object(ready, "active_window", return_value=((1280,800), "1")), \
                patch.object(ready.subprocess, "check_output", side_effect=map(json.dumps, frames)):
            ready.watch(Mock(), **kwargs)
            return launch.call_count, click.call_count

    def test_start_once_per_page_and_restart(self):
        title = words("玩家ID", "版本号", "健康游戏忠告")
        update = words("检查到有更新，确定更新吗？大小1MB", "取消", "确定")
        restart = words("资源更新成功，请重启游戏。", "确定")
        frames = [words("版本号"), []] + [title]*3 + [update]*3 + [restart]*3 + [title]*2 + [words("比赛")]
        self.assertEqual(self.run_frames(frames, start=True, update=True), (2,4))
        with self.assertRaisesRegex(SystemExit, "资源更新"):
            self.run_frames([update], start=True)

    def test_modal_and_login(self):
        self.assertEqual(self.run_frames([words("版本号", "玩家ID", "健康游戏忠告", "取消")],
                                         start=True), (1,0))
        with self.assertRaisesRegex(SystemExit, "验证码"):
            self.run_frames([words("验证码")], start=True)

    def test_kickoff_requires_moving_clock_and_same_teams(self):
        frames = [board("0:00"),board("0:00"),board("0:20","CCC"),board("0:30"),board("0:25"),board("0:31")]
        with patch("builtins.print") as output:
            self.assertEqual(self.run_frames(frames, start=False), (0,0))
            self.assertIn("0:25 → 0:31", str(output.call_args))
        self.assertIsNone(ready.scoreboard(words("3:22"), (1280,800)))
        with self.assertRaisesRegex(SystemExit, "未确认开球"):
            self.run_frames([words("全场")], start=False)

    @patch("mobile.subprocess.run")
    def test_point_scaling(self, run):
        mobile.point_click(["game"], (1478,859), (1420,90))
        run.assert_called_once_with(["game","710.0","45.0"], check=True)
        with self.assertRaises(SystemExit):
            mobile.point_click(["game"], (1280,800), (1420,90))

    @patch("mobile.time.sleep")
    @patch("mobile.subprocess.run")
    @patch("mobile.subprocess.check_output")
    @patch("mobile.screen_point_owner", side_effect=[22,20,22])
    def test_move_only_single_covering_notice(self, owner, read, run, sleep):
        def data(x):
            return json.dumps({"windows":[
                dict(id=1, pid=20, owner="game", onscreen=True, bounds=dict(X=0,Y=0,Width=1280,Height=800)),
                dict(id=2, pid=22, owner="UserNotificationCenter", onscreen=True,
                     bounds=dict(X=x,Y=30,Width=410,Height=450))]})
        read.side_effect = [data(460), "App: notice pid=22\n  [0] title=", data(0)]
        mobile.uncover("1", (1280,800), (640,150))
        with self.assertRaisesRegex(SystemExit, "未覆盖"):
            mobile.uncover("1", (1280,800), (640,150))
        self.assertEqual(run.call_count,1)
        self.assertEqual(run.call_args.args[0][1:], ["axmove","22","0","30","0"])

    @patch("mobile.time.sleep")
    @patch("mobile.subprocess.run")
    @patch("mobile.subprocess.check_output")
    @patch("mobile.screen_point_owner")
    def test_notification_layer_waits_without_moving(self, owner, read, run, sleep):
        read.return_value = json.dumps({"windows":[
            dict(id=1,pid=20,onscreen=True,bounds=dict(X=0,Y=0,Width=1280,Height=800)),
            dict(id=2,pid=22,owner="通知中心",onscreen=True)]})
        owner.side_effect = [22,22,20] + [22]*11
        mobile.uncover("1", (1280,800), (1220,84))
        with self.assertRaisesRegex(SystemExit,"通知层仍遮挡"):
            mobile.uncover("1", (1280,800), (1220,84))
        run.assert_not_called()


class ThreeGoalSkip(unittest.TestCase):
    def image(self, size=(1280, 800), bar=True):
        from PIL import ImageDraw
        im = Image.new("RGB", size, "green")
        draw = ImageDraw.Draw(im)
        x, y = (76, 174) if size == (1280, 800) else (88, 183)
        draw.polygon([(x-12,y-12),(x+3,y),(x-12,y+12)], fill="blue")
        if bar:
            draw.rectangle((x+7,y-12,x+10,y+12), fill="blue")
        return im

    def hud(self, left, right, clock="31:01", size=(1280,800)):
        return [dict(text=text, x=int(x*size[0])-10, y=81, w=20, h=22)
                for x,text in ((.06,"AAA"),(.106,str(left)),(.137,str(right)),(.18,"BBB"),(.25,clock))]

    def test_compact_window_skip_icon(self):
        size = (1478,859)
        compact = Image.new("RGB", (1222,715))
        compact.paste(self.image(size).crop((0,28,1478,859)).resize((1222,687)), (0,28))
        preview = mobile.preview_image(compact, size)
        self.assertIsNotNone(ready.skip_candidate(preview, self.hud(3,1,size=size), "left"))

    def test_threshold_is_goals_not_margin(self):
        for size in ((1280,800),(1478,859)):
            image = self.image(size)
            for left, right, side, allowed in [(3,2,"left",True),(0,3,"right",True),
                                               (3,0,"right",False),(2,0,"left",False),
                                               (3,3,"left",True),(6,0,"left",True)]:
                hud = self.hud(left,right,size=size)
                self.assertEqual(bool(ready.skip_candidate(image,hud,side)), allowed)

    def test_no_fake_icon_replay_or_ambiguous_score(self):
        hud = self.hud(3,0)
        self.assertIsNone(ready.skip_candidate(self.image(bar=False),hud,"left"))
        for data in (hud+words("比赛回放"),hud+words("确认跳过"),hud+[hud[1]],hud[:-1],self.hud("?",0)):
            self.assertIsNone(ready.skip_candidate(self.image(),data,"left"))

    def test_keep_playing_without_button_and_only_click_once(self):
        blank = Image.new("RGB",(1280,800),"green")
        image = self.image()
        for images, frames, count in [
            ([blank,blank],[self.hud(3,0),words("全场")],0),
            ([image,blank,image,image],[self.hud(3,0)]*3+[self.hud(3,0,"31:06")],1),
            ([image,image,image],[self.hud(2,0),self.hud(3,0),words("中场")],0),
        ]:
            with patch.object(Image.Image,"save"), patch.object(mobile,"capture",side_effect=images), patch.object(ready.time,"sleep"), \
                    patch.object(ready,"active_window",return_value=((1280,800),"1")), \
                    patch.object(ready.subprocess,"check_output",side_effect=map(json.dumps,frames)), \
                    patch.object(mobile,"point_click") as click:
                ready.watch(frame=Mock(),start=False,side="left")
                self.assertEqual(click.call_count,count)
