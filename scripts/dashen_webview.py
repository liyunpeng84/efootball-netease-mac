"""Temporarily select CPU rasterization in the emulator's visible WebView settings."""

import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

from android_welfare import DASHEN, WEBVIEW, adb, require_app, screen
from daily_ladder import exclusive
from runtime_paths import ROOT


FLAG = "disable-gpu-rasterization"
STATES = {"Default", "Enabled", "Disabled"}
DIRECTORY = ROOT / "runs"
RECORD = DIRECTORY / "dashen-webview-original.json"
LOCK = DIRECTORY / "dashen-webview.lock"


def hits(nodes, resource):
    return [(node, bounds) for node, bounds in nodes if node.get("resource-id", "").endswith("/" + resource)]


def tap(bounds):
    require_app(WEBVIEW)
    left, top, right, bottom = bounds
    adb("shell", "input", "tap", str((left+right)//2), str((top+bottom)//2))


def flag_state(nodes):
    names, values = hits(nodes, "flag_name"), hits(nodes, "flag_states")
    if len(names) == len(values) == 1 and names[0][0].get("text") == FLAG:
        node, bounds = values[0]
        text = node.get("text")
        if text in STATES and names[0][1][3] <= bounds[1]:
            return text, bounds
    raise RuntimeError("须在 WebView 的单个渲染选项下读到对应状态")


def start_activity(package, *args):
    status = adb("shell", "am", "start", "-W", *args).decode(errors="replace")
    if "Error:" in status:
        raise RuntimeError("安卓未能打开福利所需页面")
    deadline = time.monotonic() + 5
    while True:
        try:
            require_app(package)
            return
        except RuntimeError:
            if time.monotonic() >= deadline:
                raise
        time.sleep(.25)


def open_flag():
    start_activity(WEBVIEW, "-a", "com.android.webview.SHOW_DEV_UI")
    nodes = screen(WEBVIEW)
    options = {n.get("text") for n, _ in hits(nodes, "text1")}
    if {"Enabled", "Default"} <= options <= STATES and not hits(nodes, "navigation_flags_ui"):
        adb("shell", "input", "keyevent", "KEYCODE_BACK")
        nodes = screen(WEBVIEW)
    if not hits(nodes, "flag_search_bar"):
        tabs = hits(nodes, "navigation_flags_ui")
        if len(tabs) != 1:
            raise RuntimeError("WebView 页面未显示 Flags 标签")
        tap(tabs[0][1])
        nodes = screen(WEBVIEW)
    search = hits(nodes, "flag_search_bar")
    if len(search) != 1:
        raise RuntimeError("没有读到唯一的 WebView 选项搜索框")
    node, bounds = search[0]
    value = node.get("text", "")
    if value != FLAG:
        tap(bounds)
        require_app(WEBVIEW)
        if value and value != "Search flags":
            adb("shell", "input", "keyevent", "KEYCODE_MOVE_END", *(["KEYCODE_DEL"] * len(value)))
        adb("shell", "input", "text", FLAG)
        nodes = screen(WEBVIEW)
    return flag_state(nodes)


def set_flag(current, bounds, desired):
    if desired not in STATES:
        raise ValueError("无效 WebView 原值")
    if current == desired:
        return
    tap(bounds)
    choices = hits(screen(WEBVIEW), "text1")
    active = [node.get("text") for node, _ in choices if node.get("checked") == "true"]
    target = [box for node, box in choices if node.get("text") == desired]
    if active != [current] or len(target) != 1:
        raise RuntimeError("渲染选项的当前值或目标值未核实")
    tap(target[0])
    actual, _ = flag_state(screen(WEBVIEW))
    if actual != desired:
        raise RuntimeError("渲染选项尚未显示指定值")


def saved():
    data = json.loads(RECORD.read_text())
    if (data.get("flag") != FLAG or data.get("original") not in STATES
            or data.get("owner") not in {"night", "video"}):
        raise RuntimeError("本轮 WebView 原值记录不完整")
    return data


def remember(value, owner, ready):
    temp = RECORD.with_suffix(".tmp")
    with temp.open("w") as file:
        json.dump({"flag": FLAG, "original": value, "owner": owner, "ready": ready}, file)
        file.flush()
        os.fsync(file.fileno())
    temp.replace(RECORD)


def enable_for(owner):
    current, bounds = open_flag()
    prior = saved() if RECORD.exists() else {}
    old = prior.get("original", current)
    if current not in {old, "Enabled"}:
        raise RuntimeError("WebView 设置与原记录不同，保留当前值")
    remember(old, owner, False)
    set_flag(current, bounds, "Enabled")
    if current != "Enabled" or (old != "Enabled" and prior and not prior["ready"]):
        adb("shell", "am", "force-stop", DASHEN)
    start_activity(DASHEN, "-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER",
                   "-f", "0x10200000", "-n", DASHEN + "/.ui.activity.welcome.WelcomeInitActivity")
    remember(old, owner, True)
    print(f"安卓福利渲染已就绪，原值 {old}", flush=True)


def restore_original():
    if not RECORD.exists():
        return
    old = saved()["original"]
    current, bounds = open_flag()
    if current not in {"Enabled", old}:
        raise RuntimeError("渲染选项已由其他操作更改，保留原值记录")
    set_flag(current, bounds, old)
    RECORD.unlink()
    print(f"已回读 WebView 渲染原值 {old}", flush=True)


def prepare():
    with exclusive(LOCK):
        enable_for("night")


def restore():
    with exclusive(LOCK):
        restore_original()


@contextmanager
def temporary_renderer():
    with exclusive(LOCK):
        prior = saved() if RECORD.exists() else {}
        owner = prior.get("owner", "video")
        try:
            if not prior.get("ready"):
                enable_for(owner)
            yield
        finally:
            if owner == "video":
                restore_original()
