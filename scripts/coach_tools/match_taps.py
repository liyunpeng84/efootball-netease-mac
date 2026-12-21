"""Timed mouse clicks in an already open eFootball match window."""

import json
import time
from datetime import datetime

from . import session


# Measured on the whole 1120 x 655 window, including its title bar.
# At y=300 the left point is on both rating-card layouts, in the gap on the pause menu.
FRAME_SIZE = (1120, 655)
POINTS = ((200, 300), (1020, 614))


def foreground_game():
    info = session.read_info()
    window = session.game_window(info)
    if window["pid"] != info["front"]:
        raise RuntimeError("实况比赛窗口已失去前台")
    return window


def run(window, deadline, interval, stopped, stop_file, evidence):
    """Click on the clock. An independent observer or operator can stop the loop."""
    count = 0
    next_tap = time.monotonic()
    status = "time-limit"
    with (evidence / "taps.jsonl").open("w", encoding="utf-8") as log:
        while time.monotonic() < deadline:
            if stopped.is_set() or stop_file.exists():
                status = "stopped"
                break
            delay = min(next_tap, deadline) - time.monotonic()
            if delay > 0:
                stopped.wait(delay)
                continue
            current = foreground_game()
            if any(current[k] != window[k] for k in ("pid", "id", "bounds")):
                raise RuntimeError("实况比赛窗口或尺寸已改变")
            if stopped.is_set() or stop_file.exists():
                status = "stopped"
                break
            sent = time.monotonic()
            if sent >= deadline:
                break
            point = POINTS[count % len(POINTS)]
            session.click_at(current, point, FRAME_SIZE)
            count += 1
            log.write(json.dumps({"time": datetime.now().astimezone().isoformat(timespec="milliseconds"),
                                  "n": count, "point": point}) + "\n")
            log.flush()
            # A delayed click starts a fresh interval. Missed clicks are never replayed in a burst.
            next_tap = sent + interval
    return {"status": status, "tap_count": count, "evidence": str(evidence)}
