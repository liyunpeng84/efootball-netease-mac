#!/usr/bin/env python3
"""在已开球的实况教练比赛内定点连点，到终场或时限停止。"""

from __future__ import annotations

import argparse
from runtime_paths import run_path
import fcntl
import hashlib
import json
import shutil
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from PIL import Image

import coach_skip
from coach_skip import Decision, GameWindow, PREVIEW, ROOT, TOOLS, find, normalize, run, select_helpers
from coach_tools import individual_instructions, match_taps


FULL_SCREEN = (0, 25, 1120, 655)
NEXT = r"^下一[步歩](?:[>〉›])?$"
STOP_PAGES = {"settlement", "outside-match", "pause-or-dialog", "unsupported-window-size"}
FINAL_PAGES = {"full-time", "penalties-result", "player-rating"}
REPLAY_HEADER = (80, 73, 285, 104)
REPLAY_ICON = (1042, 65, 1071, 83)
HUD_CLOCK = r"\d{1,3}[:：.]\d{2}"
DEFAULT_SECONDS = 15 * 60
MAX_SECONDS = 40 * 60


def color_fraction(image, box, predicate):
    sample = image.crop(box)
    return sum(predicate(r, g, b) for r, g, b in sample.getdata()) / (sample.width * sample.height)


def replay_control(image):
    """Check the framed replay control and locate its play icon, to the right of the B key."""
    def magenta(r, g, b):
        return r > 130 and b > 70 and r > 1.6 * g and b > 1.3 * g

    def black(r, g, b):
        return max(r, g, b) < 50

    def white(r, g, b):
        return min(r, g, b) > 200

    def gray(r, g, b):
        return 85 < min(r, g, b) < 210 and max(r, g, b) - min(r, g, b) < 35

    outline = ((973, 50, 1060, 56), (972, 90, 1068, 96), (946, 64, 955, 84), (1080, 64, 1088, 84))
    if any(color_fraction(image, box, magenta) < 0.12 for box in outline):
        return None
    if color_fraction(image, (1006, 61, 1038, 87), black) < 0.85:
        return None
    if color_fraction(image, (971, 66, 1001, 82), gray) < 0.65:
        return None

    # A white card surrounds a dark right-facing triangle. The gray B cap alone is not clickable evidence.
    x0, y0, x1, y1 = REPLAY_ICON
    white_frame = ((1043, 64, 1070, 69), (1043, 78, 1070, 83), (1042, 67, 1051, 81), (1063, 67, 1071, 81))
    triangle = ((1052, 70, 1055, 77), (1055, 71, 1058, 76), (1058, 72, 1061, 75))
    if any(color_fraction(image, box, white) < 0.65 for box in white_frame):
        return None
    if any(color_fraction(image, box, black) < 0.5 for box in triangle):
        return None
    return ((x0 + x1) / 2, (y0 + y1) / 2)


def is_active_button(image, point, *, light=False):
    x, y = (round(value) for value in point)
    patch = image.crop((x - 32, y - 11, x + 21, y + 11))
    if light:
        matching = sum(min(r, g, b) > 205 for r, g, b in patch.getdata())
    else:
        matching = sum(b > 80 and b > 1.6 * max(r, g) for r, g, b in patch.getdata())
    return matching > patch.width * patch.height * 0.35


def classify(image, words):
    if image.size != PREVIEW:
        return Decision("unsupported-window-size")

    # Modals or pause controls override any old labels visible behind them.
    modal = r"^(?:确认跳过|返回比赛|重新开始|放弃(?:比赛|对局)?|未登录|确认放弃)(?:[>〉›])?$|重新连接"
    if find(words, modal, FULL_SCREEN):
        return Decision("pause-or-dialog")
    if find(words, r"^跳过比赛$", (40, 80, 275, 141)) and find(words, r"^对局获胜$", (40, 136, 275, 176)):
        return Decision("pause-or-dialog")

    replay = find(words, r"^比[赛賽]回放$", REPLAY_HEADER)
    icon = replay_control(image)
    clock = find(words, HUD_CLOCK, (244, 52, 365, 104))
    if replay or icon:
        replay_viewer = find(
            words, r"精彩回放|^为下一球$|^隐藏$|^返回(?:[>〉›])?$|^\d{1,2}/\d{1,2}$", (0, 500, 1120, 641)
        )
        skip_match = find(words, r"跳过比赛|请求暂停", (850, 36, 1110, 120))
        if len(replay) == 1 and icon and not (clock or replay_viewer or skip_match):
            return Decision("short-replay", icon)
        return Decision("replay-wait")

    if (
        find(words, r"连续比赛已完成|^完成挑战\d+|^获得的活动积分$|^物品已送到收件箱", FULL_SCREEN)
        or (
            find(words, r"^积分[+−-]\d+$", (310, 400, 920, 600))
            and find(words, r"^退出(?:[>〉›])?$", (900, 590, 1110, 640))
        )
    ):
        return Decision("settlement")

    if find(words, r"^球员评价$", (410, 185, 820, 254)):
        left_next = find(words, NEXT, (70, 175, 238, 410))
        has_ratings = find(words, r"^\d\.\d$", (304, 240, 1060, 530))
        if len(left_next) == 1 and len(has_ratings) >= 3 and is_active_button(image, left_next[0], light=True):
            return Decision("player-rating", left_next[0])
        # Vision sometimes drops the caption on the white vertical Next card.
        if (not left_next and len(has_ratings) >= 6 and find(words, r"^全场$", (650, 49, 740, 86))
                and all(is_active_button(image, (148, y), light=True) for y in (145, 340, 465))):
            arrow = image.crop((120, 267, 178, 323))
            if sum(b > 195 and g > 90 and r < 110 for r, g, b in arrow.getdata()) > 180:
                return Decision("player-rating", (148, 340))
        return Decision("player-rating")

    title = r"^(?:半场时间|中场休息|上半场结束|加时赛上半场结束|加时[赛賽]结束|全场|全场结束)$"
    if find(words, title, (455, 158, 665, 202)):
        possession = find(words, r"^控球率$", (450, 193, 665, 222))
        shots = find(words, r"^射门$", (450, 224, 665, 252))
        if not possession or not shots:
            return Decision("statistics-wait")
        if find(words, r"^(?:半场时间|中场休息|上半场结束)$", (455, 158, 665, 202)):
            page = "half-time"
        elif find(words, r"^加时赛上半场结束$", (455, 158, 665, 202)):
            page = "extra-time-half"
        elif find(words, r"^加时[赛賽]结束$", (455, 158, 665, 202)):
            page = "extra-time"
        elif find(words, r"\d点球\d", (475, 138, 655, 170)):
            page = "penalties-result"
        elif find(words, r"^球队阵容$", (600, 595, 722, 635)):
            page = "regulation"
        elif find(words, r"^精彩回放$", (462, 594, 590, 636)):
            page = "full-time"
        else:
            return Decision("statistics-wait")
        right_next = find(words, NEXT, (900, 593, 1100, 638))
        if len(right_next) == 1 and is_active_button(image, right_next[0]):
            return Decision(page, right_next[0])
        return Decision(page)

    if find(words, r"^前往比[赛賽](?:[>〉›])?$|^开始游戏$|^比赛活动$|^首发阵容$", FULL_SCREEN):
        return Decision("outside-match")
    clock_has_yellow_panel = color_fraction(image, (256, 67, 330, 94), lambda r, g, b: r > 155 and g > 135 and b < 98)
    if clock and clock_has_yellow_panel > 0.25:
        return Decision("match-hud")
    return Decision("unknown-wait")


def scan(path):
    with Image.open(path) as source:
        image = source.convert("RGB")
    words = json.loads(run(TOOLS / "ocr", path, "--json")) if image.size == PREVIEW else []
    if image.size == PREVIEW and replay_control(image) and not find(words, r"^比[赛賽]回放$", REPLAY_HEADER):
        # Full-frame OCR misses the small title in a real replay. Use the title crop from the same screenshot.
        x, y, _, _ = REPLAY_HEADER
        title = image.crop(REPLAY_HEADER)
        scale = 4
        title = title.resize((title.width * scale, title.height * scale), Image.Resampling.BICUBIC)
        with tempfile.TemporaryDirectory(prefix="efb-replay-ocr-") as directory:
            crop_path = Path(directory) / "title.png"
            title.save(crop_path)
            for item in json.loads(run(TOOLS / "ocr", crop_path, "--json")):
                if normalize(item["text"]) in {"比赛回放", "比賽回放"}:
                    words.append({
                        **item, "x": x + item["x"] / scale, "y": y + item["y"] / scale,
                        "w": item["w"] / scale, "h": item["h"] / scale,
                    })
    return classify(image, words)


def scan_end(path):
    """Most match frames contain a pitch. Reserve OCR for possible stop screens."""
    with Image.open(path) as source:
        image = source.convert("RGB")
    if image.size != PREVIEW:
        return Decision("unsupported-window-size")
    field = image.crop((285, 186, 835, 452)).resize((12, 8))
    grass = sum(g > 75 and g > 1.16 * r and r > 1.25 * b for r, g, b in field.getdata())
    if grass >= 84:
        return Decision("pitch")
    words = json.loads(run(TOOLS / "ocr", path, "--json"))
    return classify(image, words)


def scan_end_or_skip(path):
    """Look for the official green badge without slowing down the separate tap timer."""
    with Image.open(path) as source:
        badge_visible = source.size == PREVIEW and coach_skip.green_check(
            source.convert("RGB"), (1077, 49, 1100, 74), 140
        )
    if badge_visible:
        decision = coach_skip.scan(path)
        if decision.page == "eligible-hud":
            return decision
    return scan_end(path)


def scan_for_pending_instructions(path):
    decision = scan_end_or_skip(path)
    if decision.page in {"half-time", "extra-time-half"}:
        from coach_tools.navigation import Screen
        if individual_instructions.pause_lineup(Screen.read(path)):
            return Decision("pause-or-dialog")
    return decision


def advance(game, seconds, interval, evidence, *, finishing=False, stop_file=None):
    started = time.monotonic()
    deadline = started + seconds
    events = evidence / "events.jsonl"
    clicked = []
    observed_replay = evidence / "replay-observed.jpg"
    replay_armed = True
    replay_frames = set()
    last = None

    def record(event, decision, screenshot=None):
        row = {
            "time": datetime.now().astimezone().isoformat(timespec="milliseconds"),
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "event": event,
            "page": decision.page,
            "point": decision.point,
        }
        if screenshot:
            row["screenshot"] = screenshot.name
        with events.open("a", encoding="utf-8") as file:
            file.write(json.dumps(row, ensure_ascii=False) + "\n")

    while time.monotonic() < deadline:
        if stop_file is not None and stop_file.exists():
            status = "stopped"
            break
        sample_started = time.monotonic()
        observed = game.capture()
        if observed != last:
            record("observed", observed)
        last = observed
        if last.page in STOP_PAGES or (finishing and last.page not in FINAL_PAGES | {"unknown-wait", "statistics-wait"}):
            status = "handoff"
            break
        if last.page == "match-hud" and "player-rating" in clicked:
            last = Decision("next-match-hud")
            status = "handoff"
            break
        if last.page == "match-hud":
            replay_armed = True
        if last.page in {"short-replay", "replay-wait"} and not observed_replay.exists():
            shutil.copyfile(game.image, observed_replay)
        if last.point is not None and time.monotonic() < deadline:
            if last.page == "short-replay":
                frame_hash = hashlib.sha256(game.image.read_bytes()).digest()
                should_click = replay_armed and frame_hash not in replay_frames
            else:
                should_click = last.page not in clicked
            if should_click:
                screenshot = evidence / f"{len(clicked) + 1:02d}-{last.page}.jpg"
                shutil.copyfile(game.image, screenshot)
                if stop_file is not None and stop_file.exists():
                    status = "stopped"
                    break
                game.action(last.point)
                record("click-sent", last, screenshot)
                clicked.append(last.page)
                if last.page == "short-replay":
                    replay_armed = False
                    replay_frames.add(frame_hash)
        now = time.monotonic()
        time.sleep(max(0, min(interval - (now - sample_started), deadline - now)))
    else:
        status = "time-limit"

    if game.image.is_file():
        shutil.copyfile(game.image, evidence / "last-frame.jpg")
    if last is None:
        last = Decision("unknown-wait")
    record(status, last)
    return {"status": status, "page": last.page, "clicked": clicked, "evidence": str(evidence)}


def watch_end(game, stopped, evidence):
    """Only this worker reads the screen. It signals the click timer when this match ends."""
    try:
        while not stopped.is_set():
            page = game.capture().page
            if page in FINAL_PAGES or page in STOP_PAGES or page == "eligible-hud":
                stopped.set()
                shutil.copyfile(game.image, evidence / "stop-frame.jpg")
                return page
            stopped.wait(0.8)
    finally:
        stopped.set()
    return None


def run_match(game, seconds, interval, evidence, stop_file):
    # game=None selects a pure timer: no capture, OCR or end observer is started.
    deadline = time.monotonic() + seconds
    result = {"tap_count": 0, "clicked": [], "page": None, "evidence": str(evidence)}
    if stop_file.exists():
        return {**result, "status": "stopped"}
    window = match_taps.foreground_game()
    stopped = threading.Event()
    if game is None:
        result.update(match_taps.run(window, deadline, interval, stopped, stop_file, evidence))
        return result

    # The caller attaches after kickoff. Start immediately, even during a celebration or slow OCR.
    game.pinned = (window["pid"], window["id"], window["bounds"])
    with ThreadPoolExecutor(max_workers=1) as worker:
        observer = worker.submit(watch_end, game, stopped, evidence)
        try:
            result.update(match_taps.run(window, deadline, interval, stopped, stop_file, evidence))
        finally:
            stopped.set()
        page = observer.result()
    if page:
        result.update(status="handoff", page=page)
    if stop_file.exists():
        return {**result, "status": "stopped"}
    remaining = deadline - time.monotonic()
    if page in FINAL_PAGES and remaining > 0:
        # Regular tapping has stopped. Finish just this scorecard and leave official settlement on screen.
        game.scanner = scan
        result.update(advance(game, min(remaining, 35), min(interval, 2), evidence,
                              finishing=True, stop_file=stop_file))
    return result


def play_one(game, directory, stop_file, *, seconds=MAX_SECONDS, instruction_directory=None):
    """Advance one confirmed match. The caller owns GAME_CONTROL.lock throughout."""
    result = {"tap_count": 0, "official_skip": None, "segments": []}
    if stop_file.exists():
        return {**result, "status": "stopped", "page": None}
    match_dir = instruction_directory or directory
    result["individual_instructions"] = individual_instructions.prepare(game, match_dir, stop_file)
    deadline = time.monotonic() + seconds
    attempts = []
    for segment_number in range(3):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            result.update(status="time-limit", page=None)
            break
        game.scanner = scan_end_or_skip if segment_number < 2 else scan_end
        if result["individual_instructions"] == "pause-pending":
            game.scanner = scan_for_pending_instructions
        evidence = Path(tempfile.mkdtemp(prefix="coach-advance-", dir=directory))
        segment = run_match(game, remaining, 2, evidence, stop_file)
        result["tap_count"] += segment["tap_count"]
        result["segments"].append(evidence.name)
        result.update(status=segment["status"], page=segment["page"])
        if (segment["page"] == "pause-or-dialog" and result["individual_instructions"] == "pause-pending"
                and segment["status"] != "stopped" and not stop_file.exists()):
            result["individual_instructions"] = individual_instructions.prepare(game, match_dir, stop_file)
            continue
        if segment["page"] != "eligible-hud" or segment["status"] == "stopped" or stop_file.exists():
            break

        # run_match has joined the click timer before any B key can be sent.
        skip_dir = Path(tempfile.mkdtemp(prefix="official-skip-", dir=directory))
        game.scanner = coach_skip.scan
        attempt = coach_skip.attempt(
            game, min(35, max(0, deadline - time.monotonic())), skip_dir,
            defer_for_instructions=result["individual_instructions"] == "pause-pending",
        )
        if attempt["status"] == "instructions-first":
            result["instruction_pause"] = skip_dir.name
            result["individual_instructions"] = individual_instructions.prepare(game, match_dir, stop_file)
            continue  # Recheck the live HUD and skip conditions after resuming play.
        result["official_skip"] = {**attempt, "evidence": skip_dir.name}
        attempts.append(result["official_skip"])
        if attempt["status"] == "confirmation-sent":
            break  # The mode will handle the resulting full-time report and verify credit.
        if attempt.get("page") in {"pause-skip-card", "confirm-win", "unverified-confirmation"}:
            raise RuntimeError(f"官方跳过留在确认菜单，现场已保存到 {skip_dir}")
    if len(attempts) > 1:
        result["skip_attempts"] = attempts
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--image", type=Path, help="仅识别已有截图")
    target.add_argument("--run-dir", type=run_path, help="已开赛的本轮证据目录")
    parser.add_argument("--seconds", type=float, default=DEFAULT_SECONDS,
                        help=f"执行的最长观察时间（默认 {DEFAULT_SECONDS} 秒，可设 1–{MAX_SECONDS} 秒）")
    parser.add_argument("--interval", type=float, default=2, help="相邻两次点击间隔（默认 2 秒，可设 1–10 秒）")
    parser.add_argument("--execute", action="store_true", help="在已开球的前台实况窗口启动定点连点")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--timer-only", action="store_true", help="设置赛中个别指示后，连点阶段不截屏。可用 Ctrl-C 或 STOP_TAPS 提前停")
    mode.add_argument("--by-screen", action="store_true", help="使用按页面识别按钮的原有模式")
    args = parser.parse_args()
    if not 1 <= args.seconds <= MAX_SECONDS or not 1 <= args.interval <= 10 or (args.image and args.execute):
        parser.error("请使用有效时限和间隔，--execute 仅适用于 --run-dir")
    if (args.timer_only or args.by_screen) and not args.execute:
        parser.error("--timer-only 和 --by-screen 需要 --execute")

    try:
        if args.image:
            decision = scan(args.image)
            result = {"page": decision.page, "point": decision.point}
        else:
            directory = args.run_dir.resolve()
            if not directory.is_dir():
                raise RuntimeError("本轮证据目录不存在")
            stop_file = directory / "STOP_TAPS"
            with tempfile.TemporaryDirectory(prefix="efb-advance-") as temporary:
                scanner = scan_end if args.execute and not args.by_screen else scan
                game = GameWindow(select_helpers(ROOT), Path(temporary), scanner=scanner)
                if args.execute:
                    with (ROOT / "GAME_CONTROL.lock").open("a") as lock:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        if not stop_file.exists():
                            individual_instructions.prepare(game, directory, stop_file)
                            game.scanner = scanner
                        evidence = Path(tempfile.mkdtemp(prefix="coach-advance-", dir=directory))
                        if args.by_screen:
                            result = advance(game, args.seconds, args.interval, evidence, stop_file=stop_file)
                        else:
                            result = run_match(None if args.timer_only else game, args.seconds, args.interval, evidence, stop_file)
                else:
                    decision = game.capture()
                    result = {"page": decision.page, "point": decision.point}
    except KeyboardInterrupt:
        print(json.dumps({"status": "stopped", "reason": "Ctrl-C"}, ensure_ascii=False))
        return 130
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(json.dumps({"status": "blocked", "reason": str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
