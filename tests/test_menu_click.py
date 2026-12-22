import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from coach_tools import session
from modes import peak


class MenuTests(unittest.TestCase):
    def setUp(self):
        self.game = dict(pid=10,id=1,owner=session.OWNER,onscreen=True,
                         bounds=dict(X=0,Y=30,Width=1280,Height=748))
        self.info = dict(front=10,windows=[self.game,dict(pid=11,owner="通知中心")])

    def test_covered_button_moves_once_and_restores_even_on_changed_screen(self):
        for changed in (False,True):
            with tempfile.TemporaryDirectory() as tmp, patch.object(session,"HERE",Path(tmp)), \
                    patch.object(session,"screen_point_owner",return_value=11), \
                    patch.object(session,"require_window"), patch.object(session,"move_game") as move, \
                    patch.object(session,"capture_preview"), patch.object(session,"click_at") as click:
                Image.new("RGB",(1120,655)).save(Path(tmp)/"game.jpg")
                Image.new("RGB",(1120,655),"white" if changed else "black").save(Path(tmp)/"moved.jpg")
                if changed:
                    with self.assertRaisesRegex(RuntimeError,"按钮已变化"):
                        session.menu_click(self.info,self.game,(1002,75),(1120,655))
                    click.assert_not_called()
                else:
                    session.menu_click(self.info,self.game,(1002,75),(1120,655))
                    self.assertEqual(click.call_count,1)
                    self.assertEqual(click.call_args.args[0]["bounds"]["X"],-350)
                self.assertEqual([c.args[1] for c in move.call_args_list],[-350,0])

    def test_unrelated_overlay_never_moves_or_clicks(self):
        with patch.object(session,"screen_point_owner",return_value=88), \
                patch.object(session,"move_game") as move, patch.object(session,"click_at") as click:
            with self.assertRaisesRegex(RuntimeError,"遮挡"):
                session.menu_click(self.info,self.game,(1033,147),(1120,655))
            move.assert_not_called()
            click.assert_not_called()

    def test_stop_before_batch_or_next_menu(self):
        with tempfile.TemporaryDirectory() as tmp:
            game, log = Mock(), Mock(directory=Path(tmp))
            (log.directory/"STOP_TAPS").touch()
            for action in (peak.begin_batch, peak.play_batch):
                with self.assertRaisesRegex(RuntimeError,"停止"):
                    action(game,log)
            game.action.assert_not_called()
            game.capture.assert_not_called()
