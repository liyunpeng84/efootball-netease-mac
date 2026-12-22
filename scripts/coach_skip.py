#!/usr/bin/env python3
"""Verify and request eFootball's official coach-mode match skip."""

from __future__ import annotations

import argparse
import fcntl
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from PIL import Image


from runtime_paths import ROOT, SCRIPTS, run_path

TOOLS = PROJECT_HELPERS = SCRIPTS / "coach_tools"
SESSION_HELPERS = ("session.py", "window_info")
WINDOW_OWNER = "eFootballOnline.exe"
PREVIEW = (1120, 655)
MAX_KEY_ATTEMPTS = 3


@dataclass(frozen=True)
class Decision:
    page: str
    point: tuple[float, float] | None = None


def run(*command):
    return subprocess.run(command, check=True, text=True, capture_output=True, timeout=8).stdout


def normalize(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))


def find(words, pattern, bounds):
    left, top, right, bottom = bounds
    points = []
    for word in words:
        x = word["x"] + word["w"] / 2
        y = word["y"] + word["h"] / 2
        if left <= x <= right and top <= y <= bottom and re.search(pattern, normalize(word["text"])):
            points.append((x, y))
    return points


def green_check(image, box, minimum):
    crop = image.crop(box)
    greens = sum(1 for r, g, b in crop.getdata() if g > 105 and g > r * 1.5 and g > b * 1.15)
    return greens >= minimum


def classify(image, words):
    if image.size != PREVIEW:
        return Decision("unsupported-window-size")

    # Replays reuse the B key. Their title is at the top left, whereas the pause menu
    # has a replay card much farther down the screen.
    if find(words, r"^比赛回放$", (60, 45, 320, 150)):
        return Decision("replay")

    confirm = find(words, r"^确认跳过$", (430, 412, 700, 470))
    if confirm:
        win = find(words, r"以当前比分跳过.*对局获胜", (350, 205, 770, 255))
        condition = find(words, r"累计进球3个且领先", (305, 255, 655, 320))
        if len(confirm) == 1 and win and condition and green_check(image, (769, 274, 798, 302), 90):
            return Decision("confirm-win", confirm[0])
        return Decision("unverified-confirmation")

    card = find(words, r"^跳过比赛$", (40, 80, 275, 141))
    if len(card) == 1 and find(words, r"^对局获胜$", (40, 136, 275, 176)):
        if find(words, r"^比赛回放$", (40, 215, 275, 295)):
            return Decision("pause-skip-card", card[0])

    skip = find(words, r"跳过比赛", (870, 36, 1060, 100))
    clock = find(words, r"\d{1,3}[:：.]\d{2}", (250, 52, 330, 104))
    if len(skip) == 1 and clock and green_check(image, (1077, 49, 1100, 74), 140):
        return Decision("eligible-hud")
    if find(words, r"全场|加时赛结束", (445, 135, 660, 238)):
        return Decision("match-statistics")
    return Decision("no-eligible-control")


def scan(path):
    with Image.open(path) as source:
        image = source.convert("RGB")
    if image.size != PREVIEW:
        return classify(image, [])
    words = json.loads(run(TOOLS / "ocr", path, "--json"))
    return classify(image, words)


def select_helpers(run_dir):
    if not run_dir.is_dir():
        raise RuntimeError("本轮证据目录不存在，先建立目录再执行")
    if all((run_dir / name).is_file() for name in SESSION_HELPERS):
        return run_dir
    if all((PROJECT_HELPERS / name).is_file() for name in SESSION_HELPERS):
        return PROJECT_HELPERS
    raise RuntimeError("缺少窗口助手。请按操作经验中的命令重建 coach_tools/window_info")


class GameWindow:
    def __init__(self, source, scratch, scanner=scan):
        self.session = (sys.executable, "-B", scratch / "session.py", "game")
        self.window_info = scratch / "window_info"
        self.image = scratch / "game.jpg"
        self.metadata = scratch / "game.json"
        if (ROOT / "avoid-notification.enabled").is_file():
            (scratch / "avoid-notification.enabled").touch()
        self.pinned = None
        self.scanner = scanner
        for name in SESSION_HELPERS:
            shutil.copy2(source / name, scratch / name)
        (scratch / "mactl").symlink_to(TOOLS / "mactl")

    def capture(self):
        delays = (0, 0.6, 1.5, 3)
        for n, delay in enumerate(delays):
            if delay:
                time.sleep(delay)
                self._require_foreground()
            try:
                run(*self.session, "shot")
                break
            except subprocess.CalledProcessError as exc:
                # Only retry a transient failure to render the same visible Wine window.
                error = exc.stderr or ""
                timed_out = ("/usr/sbin/screencapture" in error and "timed out after" in error)
                if (n + 1 == len(delays) or self.pinned is None
                        or (timed_out and n >= 1)
                        or (not timed_out and "could not create image from window" not in error)):
                    raise
        shot = json.loads(self.metadata.read_text())
        identity = (shot["pid"], shot["id"], shot["bounds"])
        if self.pinned is None:
            self.pinned = identity
        if self.pinned != identity or not shot["onscreen"]:
            raise RuntimeError("比赛窗口变化，重新核对后再执行")
        return self.scanner(self.image)

    def _require_foreground(self):
        windows = json.loads(run(self.window_info))
        pid, window_id, bounds = self.pinned
        exact = [w for w in windows["windows"] if w["owner"] == WINDOW_OWNER and w["id"] == window_id]
        if (
            len(exact) != 1 or windows["front"] != pid or exact[0]["pid"] != pid
            or exact[0]["bounds"] != bounds or not exact[0]["onscreen"]
        ):
            raise RuntimeError("已失去目标窗口前台或位置改变")

    def action(self, point=None, *, key=11):
        self._require_foreground()
        if point is None:
            run(TOOLS / "mactl", "key", str(key))
        else:
            try:
                run(*self.session, "direct", *(str(v) for v in point))
            except subprocess.CalledProcessError as exc:
                reason = (exc.stderr or "").strip().splitlines()
                raise RuntimeError(f"菜单点击中断 {point}，先读屏核对。{reason[-1] if reason else exc}") from exc

    def scroll_down(self, point):
        run(*self.session, "scroll-down", *(str(v) for v in point))

    def scroll_player_list(self, stop_file):
        run(*self.session, "scroll-players", str(stop_file))

    def request_coach_pause(self):
        run(*self.session, "coach-pause")


def attempt(game, seconds, evidence, *, defer_for_instructions=False):
    deadline = time.monotonic() + seconds
    page = "no-eligible-control"
    key_attempts = 0
    card_clicked = False
    while time.monotonic() < deadline:
        decision = game.capture()
        page = decision.page
        if page == "eligible-hud" and key_attempts < MAX_KEY_ATTEMPTS and not card_clicked:
            key_attempts += 1
            shutil.copyfile(game.image, evidence / f"hud-{key_attempts}.jpg")
            game.action()
        elif page == "pause-skip-card" and key_attempts and not card_clicked:
            shutil.copyfile(game.image, evidence / "pause-skip-card.jpg")
            if defer_for_instructions:
                # The caller owns the pause. Never reuse this card after tactics change.
                return {"status": "instructions-first", "page": page,
                        "settled": False, "key_attempts": key_attempts}
            game.action(decision.point)
            card_clicked = True
        elif page == "confirm-win" and card_clicked:
            shutil.copyfile(game.image, evidence / "official-confirmation.jpg")
            game.action(decision.point)
            return {"status": "confirmation-sent", "settled": False, "key_attempts": key_attempts}
        elif page in {"match-statistics", "unsupported-window-size", "unverified-confirmation"}:
            break
        time.sleep(0.5)
    shutil.copyfile(game.image, evidence / "last-frame.jpg")
    return {"status": "no-confirmation", "page": page, "settled": False, "key_attempts": key_attempts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--image", type=Path, help="只识别已保存的 1120×655 截图")
    target.add_argument("--run-dir", type=run_path, help="本轮证据目录；优先用该目录中的窗口助手")
    parser.add_argument("--seconds", type=float, default=35, help="实机核验窗口内的等待秒数，最多 40 秒")
    parser.add_argument("--execute", action="store_true", help="在已经置前的教练比赛里执行官方跳过")
    args = parser.parse_args()
    if not 1 <= args.seconds <= 40 or (args.image and args.execute):
        parser.error("--seconds 须在 1 至 40 秒之间，--execute 只适用于 --run-dir")
    try:
        if args.image:
            result = {"page": scan(args.image).page}
        else:
            with tempfile.TemporaryDirectory(prefix="efb-skip-") as temporary:
                game = GameWindow(select_helpers(args.run_dir.resolve()), Path(temporary))
                if args.execute:
                    with (ROOT / "GAME_CONTROL.lock").open("a") as lock:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        evidence = Path(tempfile.mkdtemp(prefix="official-skip-", dir=args.run_dir))
                        result = attempt(game, args.seconds, evidence)
                        result["evidence"] = str(evidence.resolve())
                else:
                    result = {"page": game.capture().page}
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(json.dumps({"status": "blocked", "reason": str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
