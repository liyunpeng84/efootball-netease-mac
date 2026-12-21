"""核对端游交接，办理网易大神的视频福利和易球成名 Club 的可见界面操作。"""

import argparse
import re
import subprocess
import sys
import time
from pathlib import Path
from xml.etree import ElementTree


ADB = "/Applications/BlueStacks.app/Contents/MacOS/hd-adb"
SERIAL = "127.0.0.1:5555"
CLUB = "com.Netease.BetaFanClub"
DASHEN = "com.netease.gl"
WEBVIEW = "com.android.webview"
LAUNCHER = CLUB + "/com.fansclubtaro.MainActivity"


def check_pc():
    import daily_ladder

    day = daily_ladder.today()
    with daily_ladder.exclusive(daily_ladder.ROOT / "GAME_CONTROL.lock"):
        state = daily_ladder.read_json(day / "legend-daily" / "progress.json")
        closed = state.get("closed", {})
        if (state.get("phase") != "complete" or closed.get("state") != "STOPPED"
                or closed.get("processes") != []):
            raise RuntimeError("当天端游尚未完成结算并退出")
        if state.get("task", {}).get("state") not in {"claimed", "no-pending-mail"}:
            raise RuntimeError("当天传奇之路奖励尚未核实")
        matches = daily_ladder.matches(day)
        if len(matches) < 2:
            raise RuntimeError("当天不足两份普通天梯正式结算")
        if daily_ladder.game_power.task_processes():
            raise RuntimeError("端游或启动器仍在运行")
    print(f"{day.name} 普通天梯 {len(matches)} 场，任务奖励已核对，端游已退出")


def adb(*args):
    return subprocess.check_output([ADB, "-s", SERIAL, *args], timeout=25)


def connect(start=False):
    if start:
        subprocess.run(["/usr/bin/open", "-a", "BlueStacks"], check=True)
    deadline = time.monotonic() + (75 if start else 0)
    while True:
        try:
            subprocess.run([ADB, "connect", SERIAL], stdout=subprocess.DEVNULL, check=True, timeout=12)
            if adb("shell", "getprop", "sys.boot_completed").strip() == b"1":
                return
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            pass
        if time.monotonic() >= deadline:
            raise RuntimeError("蓝叠安卓设备未就绪")
        time.sleep(2)


def require_app(package):
    activities = adb("shell", "dumpsys", "activity", "activities").decode()
    if not any("topResumedActivity=" in line and " " + package + "/" in line
               for line in activities.splitlines()):
        name = {DASHEN: "网易大神", CLUB: "易球成名 Club", WEBVIEW: "WebView 设置"}[package]
        raise RuntimeError(name + " 当前未在前台")


def screen(package=CLUB):
    require_app(package)
    raw = adb("exec-out", "uiautomator", "dump", "--compressed", "/dev/tty")
    xml, end, _ = raw.partition(b"</hierarchy>")
    if not end:
        raise RuntimeError("安卓尚未返回完整界面，请再读一次或查看截图")
    root = ElementTree.fromstring(xml + end)
    nodes = []
    for node in root.iter("node"):
        if node.get("package") != package:
            continue
        bounds = tuple(map(int, re.findall(r"-?\d+", node.get("bounds", ""))))
        if len(bounds) == 4 and bounds[0] < bounds[2] and bounds[1] < bounds[3]:
            nodes.append((node, bounds))
    return nodes


def labels(node):
    return tuple(dict.fromkeys(filter(None, (node.get("text"), node.get("content-desc")))))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("ready", "open", "read", "back"):
        actions.add_parser(name)
    actions.add_parser("video-daily", help="从大神视频福利补足短视频，领取并回读六档每日观赛奖励")
    actions.add_parser("webview-prepare", help="进入安卓福利前临时启用此机已验证的渲染选项")
    actions.add_parser("webview-restore", help="恢复并核对本轮记录的原渲染选项")
    actions.add_parser("tap").add_argument("text")
    actions.add_parser("scroll").add_argument("direction", choices=["up", "down"])
    args = parser.parse_args()
    if args.action == "ready":
        check_pc()
        return
    connect(start=args.action == "open")
    if args.action in {"webview-prepare", "webview-restore"}:
        from dashen_webview import prepare, restore
        (prepare if args.action == "webview-prepare" else restore)()
        return
    if args.action == "video-daily":
        from dashen_rewards import collect, finish_clips, read_board, tap_reward, scroll_board
        from dashen_webview import temporary_renderer

        require_app(DASHEN)
        swift = ["swift", str(Path(__file__).with_name("dashen_ui.swift"))]
        def open_board():
            subprocess.run([*swift, "board"], check=True)
        def watch(count):
            subprocess.run([*swift, "clips", str(count)], check=True)
        with temporary_renderer():
            open_board()
            clips = finish_clips(read_board, tap_reward, scroll_board, watch, open_board)
            print(f"短视频 {clips.watched}/10，今天已赚 {clips.earned} 实况积分", flush=True)
            claimed = collect(read_board, tap_reward, scroll_board)
            print(f"每日观赛六档均已领取，本次领取 {len(claimed)} 档，共 {sum(claimed.values())} 实况积分")
        return
    if args.action == "open":
        adb("shell", "am", "start", "-W", "-a", "android.intent.action.MAIN", "-c",
            "android.intent.category.LAUNCHER", "-f", "0x10200000", "-n", LAUNCHER)
        require_app(CLUB)
        return
    if args.action == "back":
        require_app(CLUB)
        adb("shell", "input", "keyevent", "KEYCODE_BACK")
        return
    nodes = screen()
    if args.action == "read":
        for node, bounds in nodes:
            if labels(node):
                text = " | ".join(labels(node))
                print(*bounds, re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)", "[手机号]", text), sep="\t")
        return
    if args.action == "tap":
        hits = [bounds for node, bounds in nodes if args.text in labels(node)]
        if len(hits) != 1:
            raise RuntimeError(f"可见区域内有 {len(hits)} 处「{args.text}」，请核对画面")
        left, top, right, bottom = hits[0]
        require_app(CLUB)
        adb("shell", "input", "tap", str((left + right) // 2), str((top + bottom) // 2))
        return
    areas = [bounds for node, bounds in nodes if node.get("scrollable") == "true"]
    if not areas:
        raise RuntimeError("当前未找到滚动列表，请核对画面")
    left, top, right, bottom = max(areas, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]))
    x = str((left + right) // 2)
    margin = (bottom - top) // 5
    y1, y2 = bottom - margin, top + margin
    if args.direction == "up":
        y1, y2 = y2, y1
    require_app(CLUB)
    adb("shell", "input", "swipe", x, str(y1), x, str(y2), "480")


if __name__ == "__main__":
    try:
        main()
    except BlockingIOError:
        sys.exit("已有任务正在使用游戏或安卓福利界面，请接着原轮次运行")
    except (OSError, ValueError, RuntimeError, ElementTree.ParseError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
