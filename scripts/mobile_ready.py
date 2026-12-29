"""PlayCover 启动恢复、开球核验与三球跳过。先按手册检查占用。"""
import argparse
import json
import re
import subprocess
import tempfile
import time
from pathlib import Path

import mobile
from runtime_paths import ROOT, exclusive

APP = Path.home() / "Library/Containers/io.playcover.PlayCover/Applications/com.netease.pes.app"
SIZES = {(1478, 859): [mobile.GAME], (1280, 800): [mobile.GAME, "--full"]}


def stage(words):
    labels = [mobile.label(w["text"]) for w in words]
    # The rewards menu has a tab named 登录活动, even when already signed in.
    promo = {"每日任务", "每日福利", "登录活动"} <= set(labels)
    if promo:
        labels = [name for name in labels if name != "登录活动"]
    text = "".join(labels)
    for key in ("验证码", "用户协议", "隐私政策", "同意协议", "切换账号", *mobile.BLOCKED):
        if key in text:
            # Never print page text or account details.
            raise SystemExit(f"AI 核对触发原因，区分活动与认证（触发词「{key}」，未点击）")
    if promo:
        return "提示"
    if "资源更新成功，请重启游戏" in text:
        return "重启"
    if "检查到有更新，确定更新吗" in text and "大小" in text and "取消" in text:
        return "更新"
    if any(k in text for k in ("下载", "更新", "确定", "取消", "重试", "公告", "网络异常")):
        return "提示"
    if "玩家ID" in text and "版本号" in text and "健康游戏忠告" in text:
        return "标题"
    if any(k in text for k in ("比赛", "阵容", "活动", "参赛", "实况热评", "下一步", "返回")):
        return "已进入"
    return "加载"


def scoreboard(words, size):
    fields = []
    for w in words:
        x, y = w["x"]/size[0], w["y"]/size[1]
        if .015 < x < .32 and .05 < y < .16:
            fields.append((x, mobile.label(w["text"]).replace("：", ":")))
    fields.sort()
    teams = [t for x, t in fields if x < .21 and re.fullmatch("[A-Z]{2,4}", t)]
    clocks = [t for x, t in fields if x >= .21 and re.fullmatch(r"\d{1,3}:[0-5]\d", t)]
    if len(teams) == 2 and len(clocks) == 1:
        minutes, seconds = clocks[0].split(":")
        return tuple(teams), 60*int(minutes)+int(seconds)


def skip_icon(image):
    """Blue triangle and separate vertical bar under the scoreboard."""
    center = {(1280, 800): (76, 174), (1478, 859): (88, 183)}.get(image.size)
    if center is None:
        return None
    x, top = center

    def blue(dx, dy):
        r, g, b = image.getpixel((x+dx, y+dy))[:3]
        return b > 145 and b > r+85 and b > g+45

    # The fixed-height title bar shifts the scaled HUD in compact windows.
    for y in ((top, top+5) if image.size == (1478, 859) else (top,)):
        if (all(blue(dx, dy) for dx, dy in ((-10,-5), (-10,5), (-4,0), (0,0),
                                            (8,-7), (8,0), (8,7)))
                and not any(blue(dx, dy) for dx, dy in ((5,0), (0,-9), (0,9), (14,0)))):
            return x, y


def skip_candidate(image, words, side):
    point = skip_icon(image)
    board = scoreboard(words, image.size)
    if not point or not board or side not in ("left", "right"):
        return None
    labels = {mobile.label(w["text"]) for w in words}
    if any(k in t for t in labels for k in (*mobile.BLOCKED, "回放", "中场休息", "全场", "确认", "下一步")):
        return None
    width, height = image.size
    scores = []
    for column in (.106, .137):
        digits = [mobile.label(w["text"]) for w in words
                  if abs((w["x"]+w["w"]/2)/width-column) < .014
                  and .09 < (w["y"]+w["h"]/2)/height < .14]
        if len(digits) != 1 or not re.fullmatch(r"[0-9]{1,2}", digits[0]):
            return None
        scores.append(int(digits[0]))
    if scores[0 if side == "left" else 1] >= 3:
        return board[0], tuple(scores), point


def active_window():
    for size, game in SIZES.items():
        result = subprocess.run([*game, "get"], capture_output=True, text=True, timeout=5)
        if result.returncode == 0 and result.stdout.strip().isdigit():
            return size, result.stdout.strip()


def launch():
    subprocess.run(["open", str(APP)], check=True, timeout=8)


def watch(frame, start, update=False, seconds=90, side=None):
    if start:
        launch()
    deadline = time.monotonic()+seconds
    sent = set()
    previous = None
    last = "未找到活动窗口"
    refocused = False
    match = None
    while time.monotonic() < deadline:
        window = active_window()
        if not window:
            if side:
                raise SystemExit("手游失焦，暂停跳过检查，核对原比赛")
            previous = None
            if start and not refocused:
                time.sleep(2)
                if not active_window():
                    launch()
                refocused = True
            time.sleep(1)
            continue
        size, wid = window
        game = SIZES[size]
        image = mobile.capture(wid, frame, size)
        image.save(frame, quality=94)
        words = json.loads(subprocess.check_output([mobile.OCR, frame, "--json"], timeout=8))
        if active_window() != window:
            previous = None
            continue
        last = stage(words)
        board = scoreboard(words, size)
        if side:
            if board:
                if match and match != (window, board[0]):
                    raise SystemExit("对阵或窗口已变化，重新核对我方所在侧")
                match = window, board[0]
            if any(mobile.label(w["text"]) in ("中场", "中场休息", "全场", "下一步", "前往比赛", "确认跳过")
                   for w in words):
                print("已到间歇、确认或结算页面，核对后再继续")
                return
            candidate = skip_candidate(image, words, side)
            if candidate and previous == (window, candidate):
                if active_window() != window:
                    raise SystemExit("窗口变化，未点击")
                mobile.point_click(game, size, candidate[2])
                print(*candidate[:2], "已点一次官方跳过，请核实倒计时、确认页或全场结果")
                return
            previous = (window, candidate) if candidate else None
        elif not start:
            if board and previous and previous[:2] == (window, board[0]):
                before, now = previous[2], board[1]
                if 0 < now-before <= 90:
                    print(*board[0], f"{before//60}:{before%60:02} → {now//60}:{now%60:02}，比赛计时在走")
                    return
            previous = (window, *board) if board else None
            if any(mobile.label(w["text"]) in ("全场", "下一步", "前往比赛") for w in words):
                raise SystemExit("请先核对赛前或结算页，未确认开球")
        elif board or last in ("提示", "已进入"):
            print("全屏 --full" if len(game) == 2 else "普通窗口", last, "请读屏核对")
            return
        elif last == "加载":
            previous = None
        else:
            if last in ("更新", "重启") and not update:
                raise SystemExit("有资源更新，核对后可用 start --update")
            if last == "标题":
                point = (size[0]/2, size[1]*.55)
            else:
                point = mobile.locate(words, "确定")
                if not point or not (.3 < point[0]/size[0] < .75 and .4 < point[1]/size[1] < .75):
                    raise SystemExit("请核对更新弹窗，未点击")
            if last not in sent and previous == (window, last, point):
                if active_window() != window:
                    previous = None
                    continue
                mobile.point_click(game, size, point)
                sent.add(last)
                previous = None
                print(last, "已点一次", flush=True)
                if last == "重启":
                    time.sleep(4)
                    launch()
                    refocused = False
                    sent.discard("标题")
                continue
            previous = (window, last, point)
        time.sleep(1)
    raise SystemExit(f"等待超时（{last}），核对窗口和页面，不重复申请或付款")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("start", "kickoff", "skip"))
    parser.add_argument("--update", action="store_true", help="允许确认游戏内资源更新及其重启")
    parser.add_argument("--side", choices=("left", "right"), help="当前计分牌上我方所在侧")
    args = parser.parse_args()
    if (args.action == "skip") != bool(args.side):
        parser.error("仅 skip 必须指定 --side left 或 right")
    with exclusive(ROOT/"GAME_CONTROL.lock"), tempfile.TemporaryDirectory() as tmp:
        watch(Path(tmp)/"frame.jpg", args.action == "start", args.update,
              seconds=600 if args.side else 90, side=args.side)


if __name__ == "__main__":
    main()
