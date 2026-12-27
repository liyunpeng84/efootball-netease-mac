"""Narrow per-window capture and foreground click adapter for coach_skip."""

import ctypes
import json
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image, ImageChops, ImageStat


HERE = Path(__file__).resolve().parent
MACTL = HERE / "mactl"
OWNER = "eFootballOnline.exe"


class CGPoint(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


def read_info():
    return json.loads(subprocess.check_output([HERE / "window_info"], text=True, timeout=5))


def game_window(info):
    matches = [w for w in info["windows"] if w["owner"] == OWNER and w["onscreen"]]
    if not matches or len({w["pid"] for w in matches}) != 1:
        raise RuntimeError("找不到唯一可见的实况比赛窗口")
    return max(matches, key=lambda w: w["bounds"]["Width"] * w["bounds"]["Height"])


def screen_point_owner(x, y):
    # A floating system dialog can cover a game even when the game has keyboard focus.
    ax = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
    ax.AXUIElementCreateSystemWide.restype = ctypes.c_void_p
    ax.CFRelease.restype = None
    system = ctypes.c_void_p(ax.AXUIElementCreateSystemWide())
    element = ctypes.c_void_p()
    pid = ctypes.c_int()
    try:
        if system and ax.AXUIElementCopyElementAtPosition(
            system, ctypes.c_float(x), ctypes.c_float(y), ctypes.byref(element)
        ) == 0 and element and ax.AXUIElementGetPid(element, ctypes.byref(pid)) == 0:
            return pid.value
        return None
    finally:
        if element:
            ax.CFRelease(element)
        if system:
            ax.CFRelease(system)


def screen_point(window, point, frame_size):
    x, y = point
    width, height = frame_size
    if not (0 <= x < width and 0 <= y < height):
        raise ValueError("点击坐标超出窗口")
    bounds = window["bounds"]
    screen_x = bounds["X"] + bounds["Width"] * x / width
    screen_y = bounds["Y"] + bounds["Height"] * y / height
    return screen_x, screen_y


def target_point(window, point, frame_size):
    screen_x, screen_y = screen_point(window, point, frame_size)
    if screen_point_owner(screen_x, screen_y) != window["pid"]:
        raise RuntimeError("目标位置被遮挡或无法核实点击对象")
    return screen_x, screen_y


def click_at(window, point, frame_size):
    screen_x, screen_y = target_point(window, point, frame_size)
    subprocess.run([MACTL, "click", str(screen_x), str(screen_y)], check=True, timeout=5)


def press_coach_pause():
    cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    cg.CGEventCreateKeyboardEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_bool]
    cg.CGEventCreateKeyboardEvent.restype = ctypes.c_void_p
    cg.CGEventPost.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
    cg.CGEventPost.restype = None
    cg.CFRelease.restype = None
    cg.CFRelease.argtypes = [ctypes.c_void_p]
    down = cg.CGEventCreateKeyboardEvent(None, 11, True)
    up = cg.CGEventCreateKeyboardEvent(None, 11, False)
    if not down or not up:
        for event in (down, up):
            if event:
                cg.CFRelease(event)
        raise RuntimeError("无法发送教练模式暂停键")
    try:
        cg.CGEventPost(0, down)
        time.sleep(.14)
    finally:
        cg.CGEventPost(0, up)
        cg.CFRelease(down)
        cg.CFRelease(up)


def same_foreground(info, window, prior):
    return info["front"] == window["pid"] and all(window[k] == prior[k] for k in ("pid", "id", "bounds"))


def scroll_down_at(window, point, frame_size, *, steps=1, stop_file=None):
    if stop_file and stop_file.exists():
        raise RuntimeError("本场已停止")
    x, y = target_point(window, point, frame_size)
    subprocess.run([MACTL, "move", str(x), str(y)], check=True, timeout=5)
    cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    cg.CGEventCreateScrollWheelEvent2.argtypes = [
        ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_int32, ctypes.c_int32, ctypes.c_int32,
    ]
    cg.CGEventCreateScrollWheelEvent2.restype = ctypes.c_void_p
    cg.CGEventSetLocation.argtypes = [ctypes.c_void_p, CGPoint]
    cg.CGEventSetLocation.restype = None
    cg.CGEventPost.restype = None
    cg.CFRelease.restype = None
    for index in range(steps):
        if index:
            time.sleep(.06)
            info = read_info()
            if not same_foreground(info, game_window(info), window):
                raise RuntimeError("比赛窗口前台或位置已变化")
        if stop_file and stop_file.exists():
            raise RuntimeError("本场已停止")
        if screen_point_owner(x, y) != window["pid"]:
            raise RuntimeError("滚动位置已被遮挡")
        event = ctypes.c_void_p(cg.CGEventCreateScrollWheelEvent2(None, 1, 1, -5, 0, 0))
        if not event:
            raise RuntimeError("无法创建鼠标滚轮事件")
        try:
            cg.CGEventSetLocation(event, CGPoint(x, y))
            cg.CGEventPost(0, event)
        finally:
            cg.CFRelease(event)


def capture_preview(window, png, jpeg):
    subprocess.run(
        ["/usr/sbin/screencapture", "-x", "-o", "-l", str(window["id"]), png],
        check=True, timeout=7,
    )
    with Image.open(png) as source:
        preview = source.convert("RGB")
        preview.thumbnail((1120, 900), Image.Resampling.LANCZOS)
        preview.save(jpeg, quality=90)
        return preview.size


def move_game(window, x):
    b = window["bounds"]
    script = f"""tell application "System Events" to tell first application process whose unix id is {window['pid']}
        if position of window 1 is not {{{b['X']}, {b['Y']}}} then error "window moved"
        if size of window 1 is not {{{b['Width']}, {b['Height']}}} then error "window resized"
        set position of window 1 to {{{x}, {b['Y']}}}
    end tell"""
    subprocess.run(["osascript", "-e", script], check=True, timeout=2)
    time.sleep(0.18)


def require_window(expected):
    info = read_info()
    if not same_foreground(info, game_window(info), expected):
        raise RuntimeError("游戏前台或位置已变化，停止操作")


def menu_click(info, window, point, size):
    """Only shift the menu for a verified notification over the upper right."""
    x, y = screen_point(window, point, size)
    owner = screen_point_owner(x, y)
    if owner == window["pid"]:
        return click_at(window, point, size)
    b = window["bounds"]
    if not (owner and b["Width"] == 1280 and b["Height"] == 748
            and 0 <= b["X"] <= 80 and point[0] >= 900 and 35 <= point[1] <= 200
            and any(w["pid"] == owner and w["owner"] in ("通知中心", "Notification Center", "NotificationCenter")
                    for w in info["windows"])):
        name = next((w["owner"] for w in info["windows"] if w["pid"] == owner), "未知")
        raise RuntimeError(f"菜单被遮挡，未点击。屏幕点 ({x:.0f}, {y:.0f}) 属于 {name} PID={owner}，"
                           "请单独检查遮挡窗口，排除后重新读屏")
    moved = dict(window, bounds=dict(b, X=-350))
    require_window(window)
    move_game(window, -350)
    try:
        require_window(moved)
        after = HERE / "moved.jpg"
        capture_preview(moved, HERE / "moved.png", after)
        cx, cy = map(round, point)
        box = (cx-32, cy-13, cx+32, cy+13)
        with Image.open(HERE / "game.jpg") as before, Image.open(after) as current:
            diff = ImageChops.difference(before.crop(box), current.crop(box))
            if before.size != current.size or max(ImageStat.Stat(diff).mean) > 5:
                raise RuntimeError("移动后按钮已变化，未点击")
        require_window(moved)
        click_at(moved, point, size)
    finally:
        require_window(moved)
        move_game(moved, b["X"])
        require_window(window)


def main():
    target, command, *args = sys.argv[1:]
    if target != "game":
        raise SystemExit("Only the eFootball game window is supported")
    info = read_info()
    window = game_window(info)
    metadata = HERE / "game.json"
    if command == "shot" and not args:
        window["preview"] = capture_preview(window, HERE / "game.png", HERE / "game.jpg")
        metadata.write_text(json.dumps(window))
    elif ((command == "coach-pause" and not args) or (command == "scroll-players" and len(args) == 1)
          or (command in {"direct", "scroll-down"} and len(args) == 2)):
        prior = json.loads(metadata.read_text())
        if not same_foreground(info, window, prior):
            raise SystemExit("Foreground or target changed since previous screenshot")
        if command == "scroll-players":
            scroll_down_at(window, (111, 433), prior["preview"], steps=8, stop_file=Path(args[0]))
            return
        if command == "coach-pause":
            press_coach_pause()
            return
        if command == "direct" and (HERE / "avoid-notification.enabled").is_file():
            return menu_click(info, window, tuple(map(float, args)), prior["preview"])
        action = click_at if command == "direct" else scroll_down_at
        action(window, tuple(map(float, args)), prior["preview"])
    else:
        raise SystemExit("Expected shot, direct x y, scroll-down x y, scroll-players STOP_FILE, or coach-pause")


if __name__ == "__main__":
    main()
