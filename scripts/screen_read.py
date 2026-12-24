"""先读本地 OCR，按需生成供 AI 查看的一张预览。"""
import argparse
import hashlib
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

from runtime_paths import ROOT, SCRIPTS


def screenshot(value):
    path = Path(value).resolve(strict=True)
    if not path.is_file() or not any(ROOT / name in path.parents
                                     for name in ('runs', 'launch_runs', 'tmp')):
        raise ValueError("只读项目 .local/runs、launch_runs 或 tmp 下的截图")
    return path


def preview(source, region=None):
    with Image.open(source) as image:
        if region:
            x, y, w, h = region
            if min(x, y) < 0 or min(w, h) <= 0 or x+w > image.width or y+h > image.height:
                raise ValueError("区域超出原图，请使用原图像素 x y 宽 高")
            image = image.crop((x, y, x+w, y+h))
        image.thumbnail((960, 960), Image.Resampling.LANCZOS)
        image = image.convert('RGB')
        key = hashlib.sha256(str(image.size).encode() + image.tobytes()).hexdigest()[:24]
        dest = ROOT / 'tmp' / f'preview-{key}.jpg'
        if dest.is_symlink():
            raise ValueError("预览路径不能是符号链接")
        if not dest.exists():
            with tempfile.TemporaryDirectory(dir=dest.parent) as folder:
                out = Path(folder) / 'preview.jpg'
                image.save(out, 'JPEG', quality=85, optimize=True)
                out.replace(dest)
        return dest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('file')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--preview', action='store_true', help='整页缩略图')
    mode.add_argument('--crop', nargs=4, type=int, metavar=('X', 'Y', 'W', 'H'))
    args = parser.parse_args()
    try:
        source = screenshot(args.file)
        if args.preview or args.crop:
            print(preview(source, args.crop))
        else:
            subprocess.run([SCRIPTS / 'coach_tools/ocr', source], check=True)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
