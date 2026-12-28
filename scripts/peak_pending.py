"""Inspect an interrupted Peak batch from the foreground lobby without starting a match."""
import argparse
import json
import tempfile
from pathlib import Path

import game_power
from coach_skip import Decision, GameWindow, select_helpers
from coach_tools import session
from coach_tools.navigation import WAIT, navigate
from modes import peak
from run_state import RunState
from runtime_paths import ROOT, exclusive, run_path


def route(screen):
    if peak.read_completion(screen):
        return Decision("peak-receipt")
    if screen.has(r"^连续比赛$|重新连接|是否继续|确认放弃|前往比赛$", (300, 150, 890, 510)):
        raise RuntimeError("请核对原组提示，未点击")
    page = peak.from_lobby(screen)
    if page.page not in {"match-tab", "ladder-trophy", "peak-coach-card", "peak-home", "loading"}:
        raise RuntimeError(f"核对原组时遇到 {page.page}，未点击")
    return page


def inspect(directory):
    with exclusive(ROOT / "GAME_CONTROL.lock"), tempfile.TemporaryDirectory() as tmp:
        data = json.loads((directory / "progress.json").read_text())
        if data.get("phase") not in {"peak-playing", "peak-credited"} or not data.get("pending"):
            raise RuntimeError("没有待核的巅峰组")
        log = RunState(directory, mode="peak", target=data["target"], options={})
        peak.check_stop(log)
        game_power.ensure_input_allowed()
        game_power.ensure_no_controller()
        info = session.read_info()
        window = session.game_window(info)
        if info["front"] != window["pid"] or not game_power.status().get("game_login_success_at"):
            raise RuntimeError("未确认端游前台和本次登录成功，不截图")
        game = GameWindow(select_helpers(ROOT), Path(tmp))
        game.pinned = window["pid"], window["id"], window["bounds"]

        clicked = set()

        def identify(screen):
            peak.check_stop(log)
            page = route(screen)
            if page.point:
                if page.page in clicked:
                    return WAIT
                clicked.add(page.page)
            return page

        screen, page = navigate(game, log, identify, {"peak-home", "peak-receipt"}, 35)
        result = peak.read_completion(screen) if page.page == "peak-receipt" else peak.home_values(screen)
        return log.event("inspect", "pending-check", game.image, before=data["pending"]["before"],
                         requested=data["pending"]["matches"], observed=result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=run_path)
    print(json.dumps(inspect(parser.parse_args().directory), ensure_ascii=False))
