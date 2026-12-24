import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import screen_read as reader


class ScreenRead(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        setting = patch.object(reader, 'ROOT', root)
        setting.start()
        self.addCleanup(setting.stop)
        (root / 'tmp').mkdir()
        self.source = root / 'tmp/frame.png'
        Image.new('RGB', (1600, 900), 'white').save(self.source)

    def test_default_ocr_leaves_no_preview(self):
        with patch('sys.argv', ['screen_read', str(self.source)]), patch.object(
                reader.subprocess, 'run') as run:
            reader.main()
        run.assert_called_once_with([reader.SCRIPTS / 'coach_tools/ocr', self.source], check=True)
        self.assertEqual(list(self.source.parent.iterdir()), [self.source])

    def test_preview_reuse_crop_and_original(self):
        original = self.source.read_bytes()
        small = reader.preview(self.source)
        self.assertEqual(reader.preview(self.source), small)
        with Image.open(small) as image:
            self.assertEqual(image.size, (960, 540))
        with Image.open(reader.preview(self.source, [1500, 800, 100, 100])) as image:
            self.assertEqual(image.size, (100, 100))
        self.assertEqual(self.source.read_bytes(), original)
        Image.new('RGB', (1600, 900), 'black').save(self.source)
        self.assertNotEqual(reader.preview(self.source), small)

    def test_bad_crop_and_private_path(self):
        for region in ([-1, 0, 1, 1], [0, 0, 0, 1], [1500, 800, 101, 100]):
            with self.assertRaises(ValueError):
                reader.preview(self.source, region)
        link = self.source.parent / 'outside'
        link.symlink_to(__file__)
        with self.assertRaises(ValueError):
            reader.screenshot(link)
