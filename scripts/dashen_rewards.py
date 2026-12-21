"""Read and claim the six daily watch-time rewards on the visible Dashen board."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

from android_welfare import DASHEN, adb, labels, require_app, screen


TIERS = (30, 60, 180, 300, 480, 600)


@dataclass(frozen=True)
class Reward:
    seconds: int
    watched: int
    button: str
    points: int | None
    point: tuple[int, int]


@dataclass(frozen=True)
class VideoTask:
    watched: int
    earned: int
    total: int
    play: tuple[int, int] | None


@dataclass
class Board:
    rewards: dict
    clips: VideoTask | None
    size: tuple[int, int]
    fingerprint: tuple


def parse_board(nodes):
    width = max((b[2] for _, b in nodes), default=0)
    height = max((b[3] for _, b in nodes), default=0)
    words = {(text.strip(), (l+r)//2, (t+b)//2) for node, (l,t,r,b) in nodes for text in labels(node)}
    title_visible = any(t == "实况足球福利中心" and y < height*.11 for t, x, y in words)
    exchange = [y for t, x, y in words if t.rstrip("＞>〉 ") == "去兑换" and x > width*.68 and y < height*.22]
    compact_header = any(re.fullmatch(r"\d{1,2}月实况积分收益[：:]\s*\d+", t) and
                         any(abs(y - button) < width*.06 for button in exchange) for t, x, y in words)
    own_months = {m[1] for t, x, y in words if y < height*.16 and
                  (m := re.fullmatch(r"我的(\d{1,2})月实况积分", t))}
    month_panel = any(t == f"做任务赚{month}月实况积分" for month in own_months for t, x, y in words)
    has_tasks = any(t == "看10个视频" or "观看" in t and "比赛" in t for t, x, y in words)
    if not width or not height or not (title_visible or (compact_header or month_panel) and has_tasks):
        raise RuntimeError("未识别到已展开的实况足球福利中心")
    # Scrolled-off task rows can still be exposed behind the pinned exchange button.
    top = max([height*.10, *(y + width*.07 for y in exchange)])
    result = {}
    clips = None
    for title, x, y in words:
        m = re.fullmatch(r"每日(?:累计)?观看(\d+)(s|秒|分钟)比赛", title)
        if (not m and title != "看10个视频") or x > width*.67 or y <= top:
            continue
        fields = [(t, px) for t, px, py in words if width*.013 < py-y < width*.101]
        beside = [(t, px, py) for t, px, py in words if px > width*.69
                  and -width*.01 < py-y < width*.08 and py < height*.97]
        points = [int(t) for t, px in fields if width*.18 < px < width*.29 and t.isdecimal()]
        if title == "看10个视频":
            progress = [p for t, px in fields if width*.26 < px < width*.7
                        and (p := re.fullmatch(r"(\d+)/10个[，,]\s*已赚\s*(\d+)", t))]
            if len(progress) == 1 and len(points) == 1:
                watched, earned = map(int, progress[0].groups())
                play = [(px, py) for t, px, py in beside if t == "看视频"]
                if watched <= 10 and earned <= points[0]:
                    if clips:
                        raise RuntimeError("出现两个短视频任务，需核对活动面板")
                    clips = VideoTask(watched, earned, points[0], play[0] if len(play) == 1 else None)
            continue
        seconds = int(m[1]) * (60 if m[2] == "分钟" else 1)
        if seconds not in TIERS:
            continue
        counts = [int(n[1]) for t, px in fields if width*.26 < px < width*.69
                  and (n := re.fullmatch(r"已完成\s*(\d+)\s*/\s*" + str(seconds), t))]
        buttons = [(t, px, py) for t, px, py in beside if t in {"去完成", "领奖励", "已完成"}]
        if len(counts) != 1 or counts[0] > seconds or len(buttons) != 1:
            continue
        if seconds in result:
            raise RuntimeError(f"出现两个 {seconds} 秒任务，需核对活动面板")
        button, bx, by = buttons[0]
        result[seconds] = Reward(seconds, counts[0], button, points[0] if len(points) == 1 else None, (bx, by))
    # Titles and positions distinguish a stationary list from two pages with no daily tasks.
    fingerprint = tuple(sorted((t, y//10) for t, x, y in words if height*.15 < y < height*.91))
    return Board(result, clips, (width, height), fingerprint)


def read_board():
    # The WebView can draw its header before publishing the new accessibility tree.
    for attempt in range(3):
        nodes = screen(DASHEN)
        try:
            return parse_board(nodes)
        except RuntimeError:
            if attempt == 2:
                raise
            time.sleep(.4)


def tap_reward(point):
    require_app(DASHEN)
    adb("shell", "input", "tap", *(str(v) for v in point))


def scroll_board(size, down):
    width, height = size
    x = str(width//2)
    top, bottom = str(round(height*.29)), str(round(height*.79))
    start, end = (bottom, top) if down else (top, bottom)
    require_app(DASHEN)
    adb("shell", "input", "swipe", x, start, x, end, "470")


def finish_clips(read, tap, scroll, watch, open_board):
    previous_count = None
    for _ in range(11):
        # Completed rows can move to the end of the list.
        previous_frame, down, edges = None, True, 0
        for _ in range(18):
            board = read()
            if board.clips is not None:
                break
            if board.fingerprint == previous_frame:
                edges += 1
                if edges >= 3:
                    break
                down = not down
            previous_frame = board.fingerprint
            scroll(board.size, down)
            time.sleep(.5)
        row = board.clips
        if row is None:
            raise RuntimeError("未能读到「看10个视频」的条数与积分")
        if row.watched == 10 and row.earned == row.total:
            return row
        if row.watched == 10 or row.play is None or (previous_count is not None and row.watched <= previous_count):
            raise RuntimeError(f"短视频当前 {row.watched}/10，已赚 {row.earned}，需核对活动回显")
        previous_count = row.watched
        tap(row.play)
        time.sleep(1)
        watch(10-row.watched)
        open_board()
    raise RuntimeError("短视频尚未全部入账，请核对活动回显")


def collect(read, tap, scroll):
    confirmed = set()
    sent = {}
    seen = {}
    down, previous, edges = True, None, 0
    for _ in range(38):
        board = read()
        visible, fingerprint = board.rewards, board.fingerprint
        seen.update(visible)
        for row in visible.values():
            if row.button == "已完成" and row.watched == row.seconds:
                confirmed.add(row.seconds)
        if confirmed == set(TIERS):
            return sent
        for sec, row in sorted(visible.items()):
            if (sec not in confirmed and sec not in sent and row.button == "领奖励"
                    and row.watched == sec and row.points):
                tap(row.point)
                sent[sec] = row.points
                down, previous, edges = True, None, 0
                time.sleep(.85)
                break
        else:
            if fingerprint == previous:
                edges += 1
                if edges >= 3:
                    break
                down = not down
            previous = fingerprint
            scroll(board.size, down)
            time.sleep(.5)
    missing = []
    for sec in TIERS:
        if sec in confirmed:
            continue
        row = seen.get(sec)
        if sec in sent:
            state = "已点，待回读"
        elif row and row.watched < sec:
            state = f"还差 {sec-row.watched} 秒"
        else:
            state = "待核对任务行"
        missing.append(f"{sec} 秒档{state}")
    raise RuntimeError(f"每日观赛已核实 {len(confirmed)}/6 档；" + "，".join(missing))
