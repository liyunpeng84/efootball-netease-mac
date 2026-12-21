import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import update_efootball_diff as update
from runtime_paths import ROOT, run_path


class LocalPaths(unittest.TestCase):
    def test_outputs_stay_in_runs(self):
        self.assertEqual(Path(tempfile.gettempdir()), ROOT / "tmp")
        self.assertEqual(run_path(ROOT / "runs/example"), ROOT / "runs/example")
        with self.assertRaises(ValueError):
            run_path(ROOT / "runs/../team.txt")

    def test_update_paths_and_local_staging(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            game = base / "game"
            game.mkdir()
            (game / "outside").symlink_to(base)
            for bad in ("../bad", "/bad", "outside/bad", r"..\bad", "C:/bad"):
                with self.assertRaises(ValueError):
                    update.inside(game, bad)
            item = dict(path="data/a", md5="900150983cd24fb0d6963f7d28e17f72",
                        size=3, url="https://ma172.gdl.netease.com/example")
            def fetch(cmd, check):
                temp = Path(cmd[cmd.index("-o") + 1])
                self.assertIn(base / "updates", temp.parents)
                temp.write_bytes(b"abc")
            with patch.object(update, "UPDATES", base / "updates"), patch.object(update.subprocess, "run", fetch):
                self.assertEqual(update.download_one(game, item)[1], "updated")
                self.assertEqual(update.download_one(game, item)[1], "already-current")
