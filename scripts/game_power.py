#!/usr/bin/env python3
"""Open eFootball to its title screen or quit its three apps in order."""

import argparse
import base64
from datetime import datetime
import fcntl
import json
import re
import subprocess
import tempfile
import time
import unicodedata
from pathlib import Path

from coach_tools import session

from runtime_paths import ROOT, SCRIPTS
LAUNCHER = Path.home() / "Applications/CrossOver/网易发烧游戏.app"
CXSTART = Path("/Applications/CrossOver.app/Contents/SharedSupport/CrossOver/bin/cxstart")
LAUNCHER_BOTTLE = "win10"
APPDATA = (Path.home() / "Library/Application Support/CrossOver/Bottles" / LAUNCHER_BOTTLE
                   / "drive_c/users/crossover/AppData")
BOTTLE_SHORTCUT = APPDATA / "Roaming/Microsoft/Windows/Start Menu/Programs/网易发烧游戏.lnk"
OCR = session.MACTL.with_name("ocr")
QUIT_SCRIPT = SCRIPTS / "coach_tools/quit_native.applescript"
APP_NAMES = ("eFootballOnline.exe", "FeverGamesInstaller.exe", "CrossOver")
GAME, FEVER, CROSSOVER = APP_NAMES
SHORTCUT_HELPER = "网易发烧游戏快捷方式"
OCR_SPELLINGS = str.maketrans("況遊戲開單", "况游戏开单")
APP_COMMAND = {
    name: re.compile(rf"(?:^|[/\\]){re.escape(name)}(?:\s|$)") for name in APP_NAMES
}
APP_COMMAND[SHORTCUT_HELPER] = re.compile(
    rf"^{re.escape(str(LAUNCHER / 'Contents/MacOS/Menu Helper'))}(?:\s|$)"
)


def task_processes():
    rows = []
    out = subprocess.run(['ps','-axo','pid=,command='], capture_output=True, text=True, check=True, timeout=15).stdout
    for line in out.splitlines():
        match = re.match(r'\s*(\d+)\s+(.+)', line)
        if match:
            pid, argv = match.groups()
            if any(pattern.search(argv) for pattern in APP_COMMAND.values()):
                rows.append({'pid': int(pid), 'command': argv})
    return rows


def session_status():
    raw = subprocess.run(['/usr/sbin/ioreg','-l','-w','0','-d','1'], capture_output=True, text=True, check=True, timeout=20).stdout
    console = re.search(r'"(?:k)?CGSSessionOnConsoleKey"\s*=\s*Yes', raw)
    locked = re.search(r'"CGSSessionScreenIsLocked"\s*=\s*(Yes|No)', raw)
    login_done = bool(re.search(r'"kCGSessionLoginDoneKey"\s*=\s*Yes', raw))
    no_lock = bool(console and ((locked and locked.group(1)=='No') or (not locked and login_done)))
    decision = 'INPUT_BLOCKED_PENDING_SESSION_RECONCILIATION' if console and locked and locked.group(1)=='Yes' else 'NO_OS_LOCK_SIGNAL' if no_lock else 'SESSION_UNKNOWN'
    return {'decision': decision, 'os_lock_flag': locked.group(1) if locked else 'unknown', 'processes': task_processes(), 'power': 'read-only', 'starts_match': False}

def ensure_input_allowed():
    evidence = session_status()
    if evidence['decision'] != 'NO_OS_LOCK_SIGNAL':
        raise RuntimeError('input blocked pending session reconciliation')
    return evidence

def ensure_no_controller():
    out = subprocess.run(['ps','-axo','pid=,command='], capture_output=True, text=True, check=True, timeout=15).stdout
    hits=[line.strip() for line in out.splitlines() if re.search(r'(?:^|[/\s])match_control\.py\s+run\b', line)]
    if hits:
        raise RuntimeError('match controller already running')

def login_callback(path, started):
    """Only expose the latest game's success timestamp, never SDK identifiers."""
    with path.open("rb") as stream:
        stream.seek(max(0, path.stat().st_size - 65536))
        last = stream.readlines()[-1].strip()
    event = json.loads(base64.b64decode(last, validate=True))
    if (isinstance(event, dict) and event.get("gameid") == "ma172"
            and event.get("step") == "ntGameLoginSuccess_sauthCallback"
            and str(event.get("res_code")) == "200"):
        stamp = datetime.strptime(event["timestamp"], "%Y-%m-%d %H:%M:%S")
        if started <= stamp <= datetime.now():
            return stamp.isoformat()


def status():
    result = session_status()
    games = [p for p in result["processes"] if APP_COMMAND[GAME].search(p["command"])]
    if len(games) == 1:
        pid = games[0]["pid"]
        result["game_login_success_at"] = None
        try:
            start = subprocess.check_output(["ps", "-p", str(pid), "-o", "lstart="],
                                            text=True, timeout=3).strip()
            result["game_login_success_at"] = login_callback(
                APPDATA / "Local/jf_temp.log", datetime.strptime(start, "%a %b %d %H:%M:%S %Y"))
        except (OSError, subprocess.SubprocessError, IndexError, KeyError, TypeError, ValueError):
            pass  # Missing, partial or unrecognized evidence is inconclusive.
    return result


def _ocr(path):
    raw = subprocess.check_output([OCR, path, "--json"], text=True, timeout=10)
    for word in json.loads(raw):
        label = re.sub(r'\s+', '', unicodedata.normalize('NFKC', word["text"])).translate(OCR_SPELLINGS)
        yield label, (word["x"] + word["w"] / 2, word["y"] + word["h"] / 2)


def _window(info, name):
    matches = [
        w for w in info["windows"]
        if w["owner"] == name and w["onscreen"] and w["bounds"]["Width"] > 600
    ]
    if len({w["pid"] for w in matches}) > 1:
        raise RuntimeError(f"{name} 有多个可见进程")
    if name == FEVER:
        titled = [w for w in matches if w["title"] == "网易发烧游戏"]
        if len(titled) == 1:
            return titled[0]
    return max(matches, key=lambda w: w["bounds"]["Width"] * w["bounds"]["Height"], default=None)


def _focus(pid):
    script = f'tell application "System Events" to set frontmost of (first application process whose unix id is {pid}) to true'
    subprocess.run(["/usr/bin/osascript", "-e", script], check=True, timeout=8)


def unobstruct_game_entry(window):
    """Before pinning a window, move the game if a system panel covers the ladder entry."""
    b = window["bounds"]
    x = b["X"] + b["Width"] * 560 / 1120
    y = b["Y"] + b["Height"] * 284 / 655
    blocker = session.screen_point_owner(x, y)
    if not blocker or blocker == window["pid"]:
        return window
    owner = subprocess.run(["/bin/ps", "-p", str(blocker), "-o", "comm="], capture_output=True, text=True)
    if Path(owner.stdout.strip()).name != "SecurityAgent":
        return window
    size = subprocess.check_output(
        ["/usr/bin/swift", "-e", "import CoreGraphics; let r=CGDisplayBounds(CGMainDisplayID()); print(Int(r.maxX),Int(r.maxY))"],
        text=True, timeout=8).split()
    right, bottom = map(int, size)
    target_x, target_y = right - b["Width"], bottom - b["Height"] - 2
    if target_x < 0 or target_y < 25 or (target_x, target_y) == (b["X"], b["Y"]):
        return window
    script = f'''tell application "System Events"
    tell first application process whose unix id is {int(window["pid"])}
        set candidates to windows whose size is {{{int(b["Width"])}, {int(b["Height"])}}} and position is {{{int(b["X"])}, {int(b["Y"])}}}
        if (count candidates) is 1 then set position of item 1 of candidates to {{{target_x}, {target_y}}}
    end tell
end tell'''
    subprocess.run(["/usr/bin/osascript", "-e", script], check=True, timeout=6)
    current = session.game_window(session.read_info())
    if any(current[k] != window[k] for k in ("id", "pid")):
        raise RuntimeError("整理赛前窗口时游戏窗口已变化")
    return current


def _start_control(items):
    # The launcher can label other installed games "开始游戏" too.
    game_selected = any(
        "实况足球" in label and "ONLINE" in label.upper() and x < 265 and 95 < y < 165
        for label, (x, y) in items
    )
    if not game_selected:
        # The small tab can read 实沉. Require the large game title and its subtitle as well.
        game_selected = (
            any(t.upper() == "实沉足球ONLINE" and 80 < x < 190 and 110 < y < 160 for t, (x, y) in items)
            and any(t == "实况足球" and 147 < x < 254 and 178 < y < 215 for t, (x, y) in items)
            and any(t.upper() == "ONLINE" and 147 < x < 254 and 215 < y < 249 for t, (x, y) in items)
        )
    if game_selected:
        starts = [point for label, point in items if label.lstrip(">›〉▶") == "开始游戏"]
        if len(starts) == 1:
            return "start", starts[0]
        updates = [point for label, point in items if re.fullmatch(r".?更新", label)
                   and 745 < point[0] < 966 and 475 < point[1] < 576]
        if len(updates) == 1:
            return "update", updates[0]
    tabs = [point for label, point in items if label == "我的游戏" and point[1] < 125]
    if len(tabs) == 1 and not any("加载中" in label for label, _ in items):
        return "library", tabs[0]
    return None, None


def _game_ready(items):
    labels = {label for label, _ in items}
    return ("开始游戏" in labels and "菜单" in labels) or {"比赛", "俱乐部"} <= labels


def _restore_minimized_launcher(info):
    """Restore the existing Fever window before looking for the start button."""
    if any(w["owner"] == GAME for w in info["windows"]) or _window(info, FEVER):
        return False
    candidates = [w for w in info["windows"] if w["owner"] == FEVER and not w["onscreen"]
                  and w["title"] == "网易发烧游戏" and w["bounds"]["Width"] > 600]
    if len(candidates) != 1:
        return False
    pid = int(candidates[0]["pid"])
    script = f'''tell application "System Events"
        tell first application process whose unix id is {pid}
            if (name as text) is not "{FEVER}" then error "Launcher changed"
            set matches to windows whose name is "网易发烧游戏"
            if (count matches) is 1 then
                set targetWindow to item 1 of matches
                if (value of attribute "AXMinimized" of targetWindow) is true then
                    set frontmost to true
                    if (settable of attribute "AXMinimized" of targetWindow) is true then
                        set value of attribute "AXMinimized" of targetWindow to false
                    else if exists action "AXRaise" of targetWindow then
                        perform action "AXRaise" of targetWindow
                    end if
                    return "minimized"
                end if
            end if
        end tell
    end tell'''
    result = subprocess.run(["/usr/bin/osascript", "-e", script], check=True, timeout=8,
                            text=True, capture_output=True)
    if result.stdout.strip() == "minimized":
        time.sleep(1)
        current = session.read_info()
        if (not _window(current, FEVER) and candidates[0] in current["windows"]
                and not any(w["owner"] == GAME for w in current["windows"]) and LAUNCHER.is_dir()):
            # Wine can expose a read-only AXMinimized attribute. Reopen the same shortcut once.
            subprocess.run(["/usr/bin/open", LAUNCHER], check=True, timeout=20)
    return True


def _retry_launcher_if_missing():
    processes = ensure_input_allowed()["processes"]
    if any(APP_COMMAND[name].search(row["command"]) for row in processes for name in (FEVER, GAME)):
        return
    if CXSTART.is_file() and BOTTLE_SHORTCUT.is_file():
        subprocess.run([CXSTART, "--bottle", LAUNCHER_BOTTLE, "--no-wait", BOTTLE_SHORTCUT],
                       check=True, timeout=20)


def start():
    evidence = ensure_input_allowed()
    ensure_no_controller()
    already_running = any(APP_COMMAND[GAME].search(row["command"]) for row in evidence["processes"])
    launcher_running = any(APP_COMMAND[FEVER].search(row["command"]) for row in evidence["processes"])
    retry_at = None
    if not already_running and not launcher_running:
        if not LAUNCHER.is_dir():
            raise RuntimeError("找不到网易发烧游戏快捷方式")
        subprocess.run(["/usr/bin/open", LAUNCHER], check=True, timeout=20)
        retry_at = time.monotonic() + 20

    log_root = ROOT / "launch_runs"
    log_root.mkdir(exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="power-start-", dir=log_root))
    deadline = time.monotonic() + 110
    library_clicked = False
    game_requested = already_running
    restore_checked = False
    sample = 0
    while time.monotonic() < deadline:
        info = session.read_info()
        game = _window(info, GAME)
        if game is not None:
            game_requested = True
            if info["front"] != game["pid"]:
                _focus(game["pid"])
                time.sleep(0.5)
                continue
            shot = out / "game.jpg"
            session.capture_preview(game, out / "game.png", shot)
            if _game_ready(list(_ocr(shot))):
                if not already_running:
                    game = unobstruct_game_entry(game)
                state = "GAME_ALREADY_RUNNING" if already_running else "GAME_WINDOW_READY"
                return {"state": state, "game_started": True, "window": game, "evidence_dir": str(out)}
        elif not game_requested:
            launcher = _window(info, FEVER)
            if launcher is not None:
                retry_at = None
                if info["front"] != launcher["pid"]:
                    _focus(launcher["pid"])
                    time.sleep(0.5)
                    continue
                sample += 1
                shot = out / f"launcher-{sample:02}.jpg"
                size = session.capture_preview(launcher, out / "launcher.png", shot)
                items = list(_ocr(shot))
                action, point = _start_control(items)
                if action == "update":
                    raise RuntimeError(f"实况启动器显示「更新」，请按操作经验中的差分更新流程处理。画面保存在 {shot}")
                if action == "start" or (action == "library" and not library_clicked):
                    current = session.read_info()
                    if current["front"] == launcher["pid"] and _window(current, FEVER) == launcher:
                        session.click_at(launcher, point, size)
                        library_clicked = library_clicked or action == "library"
                        game_requested = action == "start"
            elif launcher_running and not restore_checked and _restore_minimized_launcher(info):
                restore_checked = True
            elif retry_at is not None and time.monotonic() >= retry_at:
                retry_at = None
                _retry_launcher_if_missing()
        time.sleep(1.2)
    stage = "等待实况标题或大厅" if game_requested else "等待实况的「开始游戏」"
    detail = f"画面保存在 {out}" if any(out.glob("*.jpg")) else "未捕获到游戏或启动器画面"
    raise RuntimeError(f"{stage}超时。{detail}")


def _quit(pid, name):
    ensure_input_allowed()
    if name == CROSSOVER:
        args = ["-e", 'tell application "/Applications/CrossOver.app" to quit']
    elif name == SHORTCUT_HELPER:
        args = ["-e", "on run argv", "-e", "set shortcutPath to item 1 of argv",
                "-e", "if running of application shortcutPath then tell application shortcutPath to quit",
                "-e", "end run", str(LAUNCHER)]
    else:
        args = [QUIT_SCRIPT, str(pid), name]
    subprocess.run(["/usr/bin/osascript", *args], check=True, capture_output=True, text=True, timeout=10)


def _wait_for_exit(pid, seconds=12):
    deadline = time.monotonic() + seconds
    remaining = task_processes()
    while any(row["pid"] == pid for row in remaining) and time.monotonic() < deadline:
        time.sleep(0.4)
        remaining = task_processes()
    return any(row["pid"] == pid for row in remaining), remaining


def _cancel_stale_launcher_warning(pid):
    # The launcher can display stale game state briefly after the game process exits.
    # Cancel only that specific warning, then retry native Quit. Never use 强制退出.
    info = session.read_info()
    window = _window(info, FEVER)
    if window is None or window["pid"] != pid or info["front"] != pid:
        return False
    with tempfile.TemporaryDirectory(prefix="efb-quit-") as tmp:
        directory = Path(tmp)
        shot = directory / "launcher.jpg"
        size = session.capture_preview(window, directory / "launcher.png", shot)
        items = list(_ocr(shot))
    labels = {label for label, _ in items}
    cancel = [point for label, point in items if label == "取消"]
    if (len(cancel) != 1 or "强制退出" not in labels
            or not any(re.search(r"[检险]测到有游戏仍在[运远]行", label) for label in labels)):
        return False
    if any(APP_COMMAND[GAME].search(row["command"]) for row in task_processes()):
        return False
    ensure_input_allowed()
    current = session.read_info()
    if current["front"] != pid or _window(current, FEVER) != window:
        return False
    session.click_at(window, cancel[0], size)
    return True


def stop():
    ensure_input_allowed()
    ensure_no_controller()
    requested = []
    for name in (GAME, FEVER, SHORTCUT_HELPER, CROSSOVER):
        items = task_processes()
        matches = [row for row in items if APP_COMMAND[name].search(row["command"])]
        if not matches:
            continue
        if len(matches) != 1:
            return {"state": "STOP_BLOCKED", "reason": f"{name} 有多个进程", "requested": requested, "processes": items}
        if name == CROSSOVER:
            other_windows = [
                w["owner"] for w in session.read_info()["windows"]
                if w["onscreen"] and w["owner"].lower().endswith(".exe")
            ]
            if other_windows:
                return {"state": "STOP_BLOCKED", "reason": f"仍有 Windows 程序窗口：{', '.join(sorted(set(other_windows)))}",
                        "requested": requested, "processes": items}

        pid = matches[0]["pid"]
        try:
            _quit(pid, name)
            requested.append({"pid": pid, "app": name})
            alive, remaining = _wait_for_exit(pid)
            if alive and name == FEVER and _cancel_stale_launcher_warning(pid):
                time.sleep(2)
                _quit(pid, name)
                requested[-1]["retried_after_stale_warning"] = True
                alive, remaining = _wait_for_exit(pid)
        except (RuntimeError, subprocess.SubprocessError) as exc:
            return {"state": "STOP_BLOCKED", "reason": f"{name} 无法正常退出：{getattr(exc, 'stderr', None) or exc}",
                    "requested": requested, "processes": task_processes()}

        if alive:
            return {"state": "STOP_BLOCKED", "reason": f"{name} 收到退出请求后仍在运行",
                    "requested": requested, "processes": remaining}

    remaining = task_processes()
    if remaining:
        return {"state": "STOP_BLOCKED", "reason": "退出核验时检测到游戏相关进程", "requested": requested, "processes": remaining}
    return {"state": "STOPPED", "requested": requested, "processes": remaining}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["status", "start", "stop"])
    args = parser.parse_args()
    try:
        if args.action == "status":
            result = status()
        else:
            with (ROOT / "GAME_CONTROL.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                result = start() if args.action == "start" else stop()
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as exc:
        result = {"state": "BLOCKED", "reason": "已有脚本占用游戏控制" if isinstance(exc, BlockingIOError) else str(exc)}

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 2 if result.get("state") in {"BLOCKED", "STOP_BLOCKED"} else 0


if __name__ == "__main__":
    raise SystemExit(main())
