"""在普通窗口领取手游的「今日观赛 2 分钟」赛事币。"""
import argparse
import json
import re
import subprocess
import tempfile
import time
from pathlib import Path

from PIL import Image

import mobile
import mobile_ready as ready
from runtime_paths import ROOT, exclusive, run_path

SIZE = (1478, 859)
TITLES = {"获得赛事币", "获取赛事币"}


def label(w):
    return mobile.label(w["text"]).replace("賽", "赛").replace("幣", "币")


def center(w):
    return round(w["x"] + w["w"]/2), round(w["y"] + w["h"]/2)


def promo_close(image):
    """White X on the 1478 × 859 recommendation panel, often absent from OCR."""
    if image is None or image.size != SIZE:
        return False

    def white(dx, dy):
        return min(image.getpixel((1416 + dx, 77 + dy))[:3]) > 160

    return (white(0, 0) and all(white(x, y) for x in (-10, 10) for y in (-10, 10))
            and not any(white(x, y) for x, y in ((0, 12), (0, -12), (12, 0), (-12, 0))))


def page(words, image=None):
    ready.stage(words)
    labels = {label(w) for w in words}
    if {"领取成功", "确定", "请前往收件箱收取物品"} <= labels and any(
            re.fullmatch(r"赛事币[x×X]\d+", label(w)) and
            640 < center(w)[0] < 830 and 490 < center(w)[1] < 550 for w in words):
        ok = mobile.locate(words, "确定")
        if ok and 660 < ok[0] < 810 and 650 < ok[1] < 740:
            return "赛事币回执", ok
    if {"推荐", "福利", "社区"} <= labels and promo_close(image):
        return "活动公告", (1416, 77)
    if {"登录活动", "每日福利", "每日任务"} <= labels:
        if promo_close(image):
            return "推荐", (1416, 77)
        if any(label(w) in ("X", "×", "x") and
               center(w)[0] > 1380 and 45 < center(w)[1] < 110 for w in words):
            return "推荐", (1414, 78)
    if {"主页", "比赛", "俱乐部", "签约", "商城"} <= labels:
        return "主页", (652, 68)
    for w in words:
        name = label(w)
        x, y = center(w)
        if name in TITLES and 875 < x < 1080 and 90 < y < 165:
            return "任务", None
        if name in TITLES and 1030 < x < 1200 and 720 < y < 820 and {"赛事", "排行榜"} <= labels:
            return "赛事", (x, y)
        if 660 < x < 810 and 165 < y < 230:
            if name in ("赛事总览", "战队联赛", "大师赛"):
                return name, (1416, 444)
            if name == "更多赛事" and any("敬请关注赛事直播" in t for t in labels):
                return name, (1416, 95)
    return "待核对", None


def daily(words):
    rows = []
    for w in words:
        x, y = center(w)
        match = re.fullmatch(r"今日观赛2分钟([012])[/／]2", label(w))
        if match and 980 < x < 1250 and 190 < y < 780:
            rows.append((int(match[1]), y))
    if len(rows) != 1:
        return
    minutes, y = rows[0]
    balance, reward = [], []
    for w in words:
        x, cy = center(w)
        text = label(w)
        if x > 1280 and 85 < cy < 155 and text.replace(",", "").isdigit():
            balance.append(int(text.replace(",", "")))
        amount = re.fullmatch(r"赛事币[xX×](\d+)", text)
        if amount and 970 < x < 1220 and 18 < cy-y < 60:
            reward.append(int(amount[1]))
    if len(balance) == len(reward) == 1:
        return minutes, y, balance[0], reward[0]


def icon(image, y):
    # The down arrow has a vertical stem. The check mark rises to the right.
    def blue(left, top, right, bottom):
        box = (1386+left, y+top, 1386+right, y+bottom)
        return sum(b > 145 and b-r > 65 and g-r > 18 for r, g, b in image.crop(box).getdata())

    if blue(-26, -26, 26, 26) < 450 or blue(-10, 2, 7, 11) < 35:
        return None
    stem = blue(-3, -12, 4, -4)
    slope = blue(6, -11, 13, -3)
    if stem > 22 and slope < 10:
        return "可领取"
    if slope > 18 and stem < 14:
        return "已领取"


def verify(folder):
    """Recheck the latest saved daily row without accessing the live window."""
    path = max(folder.glob("event-*-receipt.jpg"), default=None)
    if path is None:
        raise SystemExit("赛事币未核实：本轮缺少蓝勾回执，先查任务行，勿盲目重领")
    words = json.loads(subprocess.check_output([mobile.OCR, path, "--json"], timeout=8))
    row = daily(words)
    with Image.open(path) as image:
        if (image.size == SIZE and page(words)[0] == "任务" and row and row[0] == 2
                and icon(image, row[1]+13) == "已领取"):
            print(f"今日观赛 2/2，已领取，档位 {row[3]}，回执余额 {row[2]}，{path.name}")
            return
    raise SystemExit("赛事币待核：回执未同时确认任务行、2/2 和蓝勾，不重复领取")


def run(frame, folder):
    window = ready.active_window()
    if not window or window[0] != SIZE:
        raise SystemExit("请先将手游普通窗口置前")

    def check():
        if ready.active_window() != window:
            raise SystemExit("手游窗口已变化，重新核对")

    def click(point):
        check()
        mobile.point_click([mobile.GAME], SIZE, point)
        time.sleep(.45)

    def save(name):
        path = folder / f"event-{time.time_ns()}-{name}.jpg"
        image.save(path, quality=92)
        print(path.name, flush=True)

    sent = set()
    previous = None
    started = None
    pending = None
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        check()
        image = mobile.capture(window[1], frame, SIZE)
        image.save(frame, quality=94)
        words = json.loads(subprocess.check_output([mobile.OCR, frame, "--json"], timeout=8))
        check()
        state, point = page(words, image)
        if state == "赛事币回执" and state not in sent:
            save("success")
            click(point)
            sent.add(state)
            sent.discard("赛事")
            previous = None
            deadline = time.monotonic() + 15
            continue
        if state != "任务":
            if started is not None and state == "待核对":
                time.sleep(.8)
                continue
            if started is not None and pending is None:
                raise SystemExit("任务面板发生变化，请核对当前页面和余额")
            if pending is not None and state != "赛事":
                time.sleep(.4)
                continue
            if point and state not in sent and previous == state:
                print(state, flush=True)
                click(point)
                sent.add(state)
                if state == "更多赛事":
                    sent.discard("赛事")
            previous = state
            time.sleep(.3)
            continue
        row = daily(words)
        if not row:
            time.sleep(.6)
            continue
        minutes, y, balance, reward = row
        if started is None:
            started = time.monotonic()
            deadline = started + 165
            if minutes < 2:
                save("before")
        print(f"今日观赛 {minutes}/2，奖励 {reward}，余额 {balance}", flush=True)
        if minutes < 2:
            time.sleep(10)
            continue
        status = icon(image, y+13)
        if status == "已领取":
            save("receipt")
            if pending is None:
                print("今日已领取，本次未重复领取")
            elif balance == pending + reward:
                print(f"已领取 {reward} 赛事币，{pending} → {balance}")
            else:
                raise SystemExit("已有对勾，余额变化待核实，不重复领取")
            return
        if status == "可领取" and pending is None:
            save("ready")
            pending = balance
            click((1386, y+13))
            deadline = time.monotonic() + 10
        else:
            time.sleep(.6)
    raise SystemExit("未核实今日观赛进度，AI 核对当前弹窗、入口与任务行，处理后从原目录续跑")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=run_path, help="本轮 .local/runs/ 下的目录")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--start", action="store_true", help="先启动或置前手游")
    mode.add_argument("--verify", action="store_true", help="只核对本轮已保存的赛事币回执")
    args = parser.parse_args()
    if args.verify:
        return verify(args.folder)
    args.folder.mkdir(parents=True, exist_ok=True)
    with exclusive(ROOT / "GAME_CONTROL.lock"), tempfile.TemporaryDirectory() as tmp:
        frame = Path(tmp)/"frame.jpg"
        if args.start:
            ready.watch(frame, start=True)
        run(frame, args.folder)


if __name__ == "__main__":
    main()
