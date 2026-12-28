"""One experimental coach Peak match. No foreground fallback."""
import argparse
import base64
from datetime import datetime
import json
import subprocess
import tempfile
import time
from pathlib import Path

import coach_advance
import game_power as power
from coach_tools import match_taps, session
from coach_tools.navigation import Screen
from modes import peak
from run_state import RunState, now
from runtime_paths import ROOT, SCRIPTS, exclusive, run_path


def title_ready(path, since):
    """Accept only a completed automatic SDK check from this game instance."""
    try:
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - 65536))
            lines = stream.readlines()[-2:]
        steps = []
        for line in lines:
            event = json.loads(base64.b64decode(line.strip(), validate=True))
            stamp = datetime.strptime(event["timestamp"], "%Y-%m-%d %H:%M:%S").timestamp()
            if (event["gameid"] != "ma172" or str(event["res_code"]) != "200"
                    or not since <= stamp <= time.time() - 3):
                return False
            steps.append(event["step"])
        return steps == ["loginDone_base", "get_channelversions"]
    except (OSError, KeyError, TypeError, ValueError):
        return False


def identity(w):
    return w["pid"], w["id"], w["bounds"]


def checked(w, info):
    actual = power._window(info, w["owner"])
    windows = [item for item in info["windows"] if item["pid"] == w["pid"] and item["onscreen"]
               and item["bounds"]["Width"] > 200 and item["bounds"]["Height"] > 120]
    if (len(windows) != 1 or not actual or identity(actual) != identity(w)
            or info["front"] == w["pid"]):
        raise RuntimeError("窗口变化或游戏已在前台，停止后台输入")
    return actual


def rating_next(screen):
    if (screen.has(r"^.{1,6}联赛$", (440, 370, 676, 433))
            and screen.has(r"^天梯积分[:：]?\d{3,5}$", (440, 432, 690, 475))):
        return screen.point(r"^下一步[>›〉]?$", (960, 590, 1105, 642))


def single_result(screen, log):
    # A one-match selection can return straight to history without a batch popup.
    if log.phase != "peak-playing" or not peak.peak_home(screen):
        return None
    pending = log.data["pending"]
    if (pending["matches"] != 1 or not pending["tap_sessions"]
            or peak.quota(screen) != pending["before"] - 1):
        return None
    score = peak.batch_scores(log.directory / "peak-batch-01", 1).get(1)
    history = screen.value(r"^(\d+[-一–—]\d+)$", (55, 325, 120, 380))
    if not score or not history or peak.recent_results(screen, 1)["unknown"]:
        return None
    if [int(n) for n in history.translate(str.maketrans("一–—", "---")).split("-")] != list(score["goals"]):
        return None
    before = log.data["before"]["points"]
    after = peak.home_values(screen)["points"]
    return dict(matches=1, delta=after-before if None not in (before, after) else None,
                source="final-score-and-weekly-history")


class Background:
    def __init__(self, log, tmp):
        self.log = log
        self.tmp = tmp
        self.tool = tmp / "background"
        self.image = tmp / "game.jpg"
        self.scanner = Screen.read
        subprocess.run(["swiftc", SCRIPTS/"coach_tools/background.swift", "-o", self.tool], check=True)

    def guard(self):
        peak.check_stop(self.log)
        if self.watch.poll() is not None or self.audit.stat().st_size != len(b"ready\n"):
            raise RuntimeError("后台监测中断或游戏曾切到前台，已停止")

    def send(self, w, command, point=(0, 0), size=(1120, 655)):
        self.guard()
        power.ensure_input_allowed()
        checked(w, session.read_info())
        self.guard()
        b = w["bounds"]
        args = [self.tool, command, w["pid"], w["owner"], w["id"], b["X"], b["Y"],
                b["Width"], b["Height"], point[0]*b["Width"]/size[0], point[1]*b["Height"]/size[1]]
        subprocess.run(list(map(str, args)), check=True, timeout=4)

    def startup(self):
        state = self.log.data
        if "window" in state:
            return state["window"]
        if "launch" not in state:
            if any(not power.APP_COMMAND[power.CROSSOVER].search(p["command"]) for p in power.task_processes()):
                raise RuntimeError("已有客户端，请先核对占用")
            self.guard()
            self.log.save("starting", launch=now())
            subprocess.run(["open", "-g", power.LAUNCHER], check=True)
        deadline = time.monotonic()+135
        library = False
        while time.monotonic() < deadline:
            self.guard()
            info = session.read_info()
            w = power._window(info, power.GAME)
            if w:
                checked(w, info)
                if w["bounds"]["Width"] == 1280 and w["bounds"]["Height"] == 748:
                    if not state.get("requested"):
                        raise RuntimeError("出现非本轮启动的游戏")
                    self.log.save("entering", window=w, seen_at=time.time())
                    return w
            elif not state.get("requested"):
                launcher = power._window(info, power.FEVER)
                if launcher:
                    checked(launcher, info)
                    if state.get("launcher", launcher["pid"]) != launcher["pid"]:
                        raise RuntimeError("启动器进程已变更")
                    if "launcher" not in state:
                        self.log.save("starting", launcher=launcher["pid"])
                        state = self.log.data
                    size = session.capture_preview(launcher, self.tmp/"launcher.png", self.image)
                    action, point = power._start_control(list(power._ocr(self.image)))
                    if action == "update":
                        raise RuntimeError("请先核对游戏更新")
                    if action == "start" or (action == "library" and not library):
                        self.log.event("click", action, self.image)
                        if action == "start":
                            self.log.save("starting", requested=True)
                            state = self.log.data
                        library = True
                        self.send(launcher, "click", point, size)
            time.sleep(1)
        raise RuntimeError("后台启动超时，先检查窗口")

    def capture(self):
        self.guard()
        checked(self.window, session.read_info())
        if not self.authenticated():
            raise RuntimeError("未核实当前登录状态，停止截图")
        self.guard()
        size = session.capture_preview(self.window, self.tmp/"game.png", self.image)
        if size != (1120, 655):
            raise RuntimeError(f"不支持的截图尺寸 {size}")
        screen = self.scanner(self.image)
        if self.scanner is coach_advance.scan and screen.page == "unknown-wait":
            if rating_next(Screen.read(self.image)):
                return peak.Decision("settlement")
        if isinstance(screen, Screen) and peak.peak_home(screen):
            for word in screen.words:
                if 470 < word["x"] < 580 and 455 < word["y"] < 520:
                    word["text"] = word["text"].replace("天积分", "天梯积分")
        if self.log.phase == "entering":
            for word in screen.words:
                if 590 < word["x"] < 800 and 165 < word["y"] < 280:
                    word["text"] = word["text"].replace("天梯赛-救练", "天梯赛-教练")
        return screen

    def action(self, point=None, *, key=11):
        if point is None:
            if key != 11:
                raise ValueError("只支持暂停键")
            self.request_coach_pause()
        elif point == (558, 307) and self.log.phase == "peak-home":
            # Wine can stop at 2/5 on clicks. Drag the thumb, then let peak
            # independently reread the count and quota before saving an intent.
            screen = self.capture()
            selection = screen.value(r"^([2-5]/[2-5])$", (725, 289, 806, 326))
            if (not selection or peak.batch_menu(screen).page != "batch-selector"
                    or peak.selector_quota(screen) != self.log.data["before"]["remaining"]):
                raise RuntimeError("拖动前场数未确认")
            selected, maximum = map(int, selection.split("/"))
            if selected > maximum:
                raise RuntimeError("选择器场数异常")
            x = 697 if selected == maximum else 567 + 140*(selected-1)/(maximum-1)
            self.send(self.window, "slider", (x, 306))
        else:
            self.send(self.window, "click", point)

    def request_coach_pause(self):
        self.send(self.window, "pause")

    def scroll_down(self, point):
        self.send(self.window, "scroll", point)

    def scroll_player_list(self, stop_file):
        for _ in range(8):
            if stop_file.exists():
                raise RuntimeError("已停止")
            self.scroll_down((111, 433))
            time.sleep(.06)

    def authenticated(self):
        if power.status().get("game_login_success_at"):
            return True
        return (self.log.phase == "entering" and not self.log.data.get("title_clicked")
                and title_ready(power.APPDATA / "Local/jf_temp.log", self.log.data.get("seen_at", float("inf"))))

    def enter(self):
        if self.log.phase != "entering":
            return
        deadline = time.monotonic() + 145
        while time.monotonic() < deadline:
            self.guard()
            if power.status().get("game_login_success_at"):
                self.log.event("verified", "login-finished")
                time.sleep(2)
                return
            if not self.log.data.get("title_clicked") and self.authenticated():
                page = peak.from_lobby(self.capture())
                if page.page == "title-start" and page.point:
                    self.log.event("click", "title-start", self.image)
                    self.log.save("entering", title_clicked=True)
                    self.action(page.point)
            time.sleep(1)
        raise RuntimeError("尚无本次游戏登录完成凭据，不截图")

    def foreground_game(self):
        # Interface used by coach_advance.run_match. Only accept the pinned background window.
        return checked(self.window, session.read_info())

    def run(self, window, deadline, interval, stopped, stop_file, evidence):
        count = 0
        with (evidence/"taps.jsonl").open("a") as out:
            while not stopped.is_set() and time.monotonic() < deadline:
                self.guard()
                start = time.monotonic()
                point = match_taps.POINTS[count % len(match_taps.POINTS)]
                if stopped.is_set() or stop_file.exists():
                    break
                self.action(point)
                count += 1
                print(json.dumps(dict(time=now(), n=count, point=point)), file=out, flush=True)
                stopped.wait(max(0, interval - (time.monotonic()-start)))
        return {"status": "stopped" if stopped.is_set() else "time-limit", "tap_count": count}

    def cancel_stale_warning(self, pid):
        self.guard()
        info = session.read_info()
        main = power._window(info, power.FEVER)
        if not main or main["pid"] != pid or info["front"] == pid:
            return False
        dialogs = [w for w in info["windows"] if w["pid"] == pid and w["onscreen"]
                   and w["title"] == "FeverGamesInstaller" and w["bounds"]["Width"] > 600]
        if len(dialogs) != 1:
            return False
        dialog = dialogs[0]
        png = self.tmp / "warning.png"
        session.capture_preview(main, png, self.image)
        from PIL import Image
        with Image.open(png) as shot:
            b = main["bounds"]
            if shot.size != (b["Width"], b["Height"]):
                return False
            left, top = shot.width//2 - 280, shot.height//2 - 130
            shot.crop((left, top, left+550, top+300)).save(png)
        items = list(power._ocr(png))
        buttons = [pt for label, pt in items if label == "取消"]
        if (len(buttons) != 1 or not any(label == "强制退出" for label, _ in items)
                or not any("检测到有游戏仍在运行" in label for label, _ in items)):
            return False
        if any(power.APP_COMMAND[power.GAME].search(p["command"]) for p in power.task_processes()):
            return False
        self.guard()
        power.ensure_input_allowed()
        r = dialog["bounds"]
        x = left + buttons[0][0] + b["X"] - r["X"]
        y = top + buttons[0][1] + b["Y"] - r["Y"]
        args = [self.tool, "click", pid, power.FEVER, dialog["id"], r["X"], r["Y"],
                r["Width"], r["Height"], x, y]
        self.log.event("click", "cancel-stale-warning", self.image)
        subprocess.run(list(map(str, args)), check=True, timeout=4)
        time.sleep(2)
        return True

    def close(self):
        for name, pid in [(power.GAME, self.window["pid"]), (power.FEVER, self.log.data.get("launcher"))]:
            if not pid or not any(p["pid"] == pid and power.APP_COMMAND[name].search(p["command"])
                                  for p in power.task_processes()):
                continue
            self.guard()
            power.ensure_input_allowed()
            if name == power.FEVER:
                time.sleep(3)
                self.cancel_stale_warning(pid)
            self.guard()
            quit_args = [self.tool, "quit", str(pid), name]
            subprocess.run(quit_args, check=True, timeout=5)
            if power._wait_for_exit(pid, 6)[0] and name == power.FEVER and self.cancel_stale_warning(pid):
                self.guard()
                subprocess.run(quit_args, check=True, timeout=5)
            if power._wait_for_exit(pid, 14)[0]:
                raise RuntimeError(f"{name} 尚未正常退出")
            self.log.event("closed", name)
        self.guard()
        self.log.save("complete", closed_at=now())

    def play(self):
        self.window = self.startup()
        self.pinned = identity(self.window)
        if self.log.phase != "closing":
            self.enter()
            original = peak.batch_play
            receipt = peak.read_completion

            def batch_play(screen):
                point = rating_next(screen)
                if point and self.log.data["pending"].get("tap_sessions"):
                    return peak.Decision("peak-rating-next", point)
                return original(screen)

            previous = coach_advance.match_taps
            peak.read_completion = lambda screen: receipt(screen) or single_result(screen, self.log)
            peak.batch_play = batch_play
            coach_advance.match_taps = self
            try:
                peak.play(self, self.log)
            finally:
                peak.read_completion = receipt
                peak.batch_play = original
                coach_advance.match_taps = previous
            self.log.save("closing")
        self.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=run_path, required=True)
    args = parser.parse_args()
    with exclusive(ROOT/"GAME_CONTROL.lock"), tempfile.TemporaryDirectory() as tmp:
        log = RunState(args.run_dir, mode="peak", target=1, options={"background": True})
        if log.phase != "complete":
            power.ensure_input_allowed()
            power.ensure_no_controller()
            game = Background(log, Path(tmp))
            game.audit = log.directory / f"focus-{time.time_ns()}.log"
            with game.audit.open("w") as audit:
                proc = subprocess.Popen([game.tool, "watch"], stdout=audit)
                game.watch = proc
                try:
                    for _ in range(50):
                        if game.audit.stat().st_size or proc.poll() is not None:
                            break
                        time.sleep(.1)
                    if game.audit.read_text() != "ready\n":
                        raise RuntimeError("未就绪")
                    game.play()
                except Exception as exc:
                    log.event("blocked", "background", reason=str(exc))
                    raise
                finally:
                    proc.terminate()
                    proc.wait(timeout=5)
        print(*peak.report(log.directory, log.data), sep="\n")


if __name__ == "__main__":
    main()
