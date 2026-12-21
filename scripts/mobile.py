"""Read the foreground PlayCover match or send one checked pointer action."""
import argparse
import fcntl
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

from runtime_paths import ROOT, SCRIPTS, run_path

GAME = SCRIPTS / "mobile/game"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmd = parser.add_subparsers(dest="action", required=True)
    cmd.add_parser("close", help="结束本轮前台手游，再退出空闲 PlayCover")
    cmd.add_parser("close-host", help="只退出空闲 PlayCover")
    cmd.add_parser("read")
    cmd.add_parser("shot").add_argument("file", type=run_path)
    for action, count in (("click", 2), ("drag", 4)):
        cmd.add_parser(action).add_argument("xy", type=float, nargs=count)
    args = parser.parse_args()
    with (ROOT / "GAME_CONTROL.lock").open("a") as lock, tempfile.TemporaryDirectory() as tmp:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.action in ("close", "close-host"):
            subprocess.run([GAME, args.action], check=True)
            return
        window = subprocess.check_output([GAME, "get"], text=True).strip()
        frame = Path(tmp) / "screen.jpg"
        subprocess.run(["/usr/sbin/screencapture", "-x", "-o", "-l", window, "-t", "jpg", frame], check=True)
        with Image.open(frame) as image:
            if image.size not in ((2956, 1718), (1478, 859)):
                raise SystemExit(f"请先校准窗口尺寸 {image.size}")
            preview = image.resize((1478, 859))
        if args.action == "shot":
            with args.file.open("xb") as out:
                preview.save(out, format="JPEG", quality=91)
        elif args.action == "read":
            preview.save(frame, quality=94)
            subprocess.run([SCRIPTS / "coach_tools/ocr", frame], check=True)
        else:
            if subprocess.check_output([GAME, "get"], text=True).strip() != window:
                raise SystemExit("手游窗口已变化")
            subprocess.run([GAME, *map(str, args.xy)], check=True)


if __name__ == "__main__":
    main()
