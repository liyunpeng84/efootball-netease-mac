"""Read the foreground PlayCover match or send one checked pointer action."""
import argparse
import json
import subprocess
import tempfile
import time
from pathlib import Path

from PIL import Image

from coach_tools.session import screen_point_owner
from runtime_paths import ROOT, SCRIPTS, exclusive, run_path

GAME = SCRIPTS / "mobile/game"
OCR = SCRIPTS / "coach_tools/ocr"
BUTTONS = ("下一步", "教练入场", "前往比赛", "活动设置", "返回", "继续参赛", "亲自指挥", "推进日程", "教练模式")
BLOCKED = ("登录", "验证码", "用户协议", "支付", "购买", "放弃比赛", "消耗金币")


def label(text):
    return "".join(text.split()).strip("〈<＜＞>›〉")


def locate(words, name):
    if any(key in w["text"] for key in BLOCKED for w in words):
        raise SystemExit("发现需人工确认的页面，停止")
    found = [w for w in words if label(w["text"]) == name]
    if len(found) > 1:
        raise SystemExit("同名按钮不唯一，请看图核对")
    if found:
        w = found[0]
        return w["x"] + w["w"]/2, w["y"] + w["h"]/2


def capture(window, frame, size):
    subprocess.run(["/usr/sbin/screencapture", "-x", "-o", "-l", window, "-t", "jpg", frame],
                   check=True, timeout=7)
    with Image.open(frame) as image:
        return preview_image(image, size)


def preview_image(image, size):
    # Some full-screen window captures include a 68-point strip above the display.
    if size == (1280, 800) and image.size in ((1280, 868), (2560, 1736)):
        scale = image.width // 1280
        for x in (320, 640, 960):
            if (min(image.getpixel((x*scale, 66*scale))[:3]) < 230 or
                    max(image.getpixel((x*scale, 70*scale))[:3]) > 25):
                raise SystemExit("无法核实全屏顶部偏移，不点击")
        image = image.crop((0, 68*scale, image.width, image.height))
    if image.size not in (size, (size[0]*2, size[1]*2)):
        raise SystemExit(f"窗口尺寸 {image.size} 不符，请检查是否需要 --full")
    return image.resize(size)


def point_click(game, size, point):
    """Accept OCR/image coordinates in either display mode."""
    x, y = point
    if not (0 <= x < size[0] and 30 <= y < size[1]):
        raise SystemExit("点位超出画面或在标题栏，请重新读屏")
    scale = 1 if size == (1280, 800) else 2
    subprocess.run([*game, str(x/scale), str(y/scale)], check=True)


def uncover(window, size, point):
    """Only reposition a single UserNotificationCenter window covering this point."""
    tools = SCRIPTS / "coach_tools"
    def windows():
        data = json.loads(subprocess.check_output([tools/"window_info"], timeout=5))
        return [w for w in data["windows"] if w["onscreen"]]

    rows = windows()
    games = [w for w in rows if str(w["id"]) == window]
    if len(games) != 1:
        raise SystemExit("未找到唯一游戏窗口，请重新读屏")
    bounds = games[0]["bounds"]
    x, y = point
    if not (0 <= x < size[0] and 30 <= y < size[1]):
        raise SystemExit("请使用当前截图内坐标")
    x = bounds["X"] + x*bounds["Width"]/size[0]
    y = bounds["Y"] + y*bounds["Height"]/size[1]

    def covers(w):
        b = w["bounds"]
        return b["X"] <= x < b["X"]+b["Width"] and b["Y"] <= y < b["Y"]+b["Height"]

    owner = screen_point_owner(x, y)
    if owner == games[0]["pid"]:
        print("点位已归手游，重新读屏后再点")
        return
    blockers = [w for w in rows if w["pid"] == owner]
    if any(w["owner"] in ("通知中心", "Notification Center", "NotificationCenter") for w in blockers):
        for _ in range(10):
            time.sleep(.6)
            if screen_point_owner(x, y) == games[0]["pid"]:
                print("通知已消失，重新读屏后再点")
                return
        raise SystemExit("系统通知层仍遮挡，切换普通窗口并移动游戏窗口后再核对，勿移动通知层")
    notices = [w for w in blockers if w["owner"] == "UserNotificationCenter"]
    if len(notices) != 1:
        raise SystemExit("无法核实遮挡，请检查桌面边界或切换显示模式")
    notice = notices[0]
    if not covers(notice):
        raise SystemExit("提示窗未覆盖该点，未移动")
    pid = str(notice["pid"])
    info = subprocess.check_output([tools/"mactl", "axwin", pid], text=True, timeout=5)
    if (not info or not info.splitlines()[0].endswith("pid="+pid)
            or sum(line.strip().startswith("[") for line in info.splitlines()) != 1):
        raise SystemExit("无法核实提示窗，未移动")
    width = int(notice["bounds"]["Width"])
    right = min(1280, int(bounds["X"]+bounds["Width"])) - width
    dest = 0 if x >= width else right
    if dest < 0 or dest <= x < dest+width:
        raise SystemExit("没有合适的移动位置，请换显示模式")
    subprocess.run([tools/"mactl", "axmove", pid, str(dest), "30", "0"], check=True, timeout=5)
    time.sleep(.3)
    if screen_point_owner(x, y) != games[0]["pid"]:
        raise SystemExit("提示窗仍遮挡，请换显示模式")
    print("已移开提示窗。重新读屏后再点，未操作游戏。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true", help="使用 1280×800 全屏原图坐标")
    cmd = parser.add_subparsers(dest="action", required=True)
    cmd.add_parser("close", help="结束本轮前台手游，再退出空闲 PlayCover")
    cmd.add_parser("close-host", help="只退出空闲 PlayCover")
    cmd.add_parser("read")
    cmd.add_parser("uncover", help="移开遮挡原图点位的系统提示窗，不点击").add_argument("xy", type=float, nargs=2)
    cmd.add_parser("point", help="点当前读图原坐标，不用手动除二").add_argument("xy", type=float, nargs=2)
    cmd.add_parser("shot").add_argument("file", type=run_path)
    cmd.add_parser("tap").add_argument("label", choices=BUTTONS)
    wait = cmd.add_parser("wait", help="等指定文字出现，不点击")
    wait.add_argument("label")
    wait.add_argument("--seconds", type=int, choices=range(1, 61), metavar="1-60", default=8)
    for action, count in (("click", 2), ("drag", 4)):
        cmd.add_parser(action).add_argument("xy", type=float, nargs=count)
    args = parser.parse_args()
    with exclusive(ROOT / "GAME_CONTROL.lock"), tempfile.TemporaryDirectory() as tmp:
        if args.action in ("close", "close-host"):
            subprocess.run([GAME, args.action], check=True)
            return
        size = (1280, 800) if args.full else (1478, 859)
        game = [GAME, "--full"] if args.full else [GAME]

        def get():
            return subprocess.check_output([*game, "get"], text=True, timeout=5).strip()

        window = get()
        if args.action == "uncover":
            uncover(window, size, args.xy)
            return
        frame = Path(tmp) / "screen.jpg"
        deadline = time.monotonic() + getattr(args, "seconds", 0)
        previous = None
        while True:
            if previous is not None or args.action == "wait":
                if get() != window:
                    raise SystemExit("手游窗口已变化")
            preview = capture(window, frame, size)
            if get() != window:
                raise SystemExit("手游窗口已变化")
            if args.action == "shot":
                with args.file.open("xb") as out:
                    preview.save(out, format="JPEG", quality=91)
                return
            if args.action == "point":
                point_click(game, size, args.xy)
                return
            if args.action in ("click", "drag"):
                subprocess.run([*game, *map(str, args.xy)], check=True)
                return
            preview.save(frame, quality=94)
            if args.action == "read":
                subprocess.run([OCR, frame], check=True)
                return
            words = json.loads(subprocess.check_output([OCR, frame, "--json"], timeout=8))
            point = locate(words, args.label)
            if args.action == "wait":
                if point:
                    print(args.label, "已出现，未点击")
                    return
                if time.monotonic() >= deadline:
                    raise SystemExit("等待超时，请检查赛前动画、遮挡或当前页面")
                time.sleep(0.6)
            elif not point:
                raise SystemExit("未找到目标，不点击")
            elif previous is None:
                previous = point
            else:
                if any(abs(a-b) > 6 for a,b in zip(previous, point)) or get() != window:
                    raise SystemExit("目标或窗口变化，不点击")
                point_click(game, size, point)
                return


if __name__ == "__main__":
    main()
