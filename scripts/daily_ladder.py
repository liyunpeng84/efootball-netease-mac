#!/usr/bin/env python3
"""Complete the daily Legend Road reward and at least two ordinary coach matches."""

import argparse
import fcntl
import json
import re
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import game_power
from coach_skip import Decision, GameWindow, ROOT, select_helpers
from coach_tools import session
from coach_tools.individual_instructions import verification_summary
from coach_tools.navigation import Screen, navigate
from modes import ladder, legend_daily, peak
from modes.ladder import score_text
from run_matches import close_run, play_ladder_to_home
from run_state import RunState, now


def today():
    date = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
    return ROOT / "runs" / f"daily_{date}"


@contextmanager
def exclusive(path):
    with path.open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def read_json(path):
    return json.loads(path.read_text()) if path.is_file() else {}


def matches(day):
    """Only count distinct official receipts with a verified ordinary ladder home."""
    day = day.resolve()
    results = []
    receipts = set()
    directories = sorted((p for p in day.glob("ladder-*") if re.fullmatch(r"ladder-[1-9]\d*", p.name)),
                         key=lambda p: int(p.name.split("-")[1]))
    for i, directory in enumerate(directories, 1):
        if directory.name != f"ladder-{i}":
            raise ValueError("天梯逐场记录的序号不连续，请核对原轮次")
        data = read_json(directory / "progress.json")
        proof = data.get("official", {}).get("evidence")
        if (data.get("settled_matches") != 1 or not data.get("after") or not proof
                or not (directory / proof).is_file()):
            if directory != directories[-1]:
                raise ValueError("早一场天梯的结算尚未核对")
            if data.get("phase") in {"complete", "ready-for-next", "closing"}:
                raise ValueError("本场天梯缺少官方结算凭证")
            break
        receipt = (directory / proof).resolve()
        if receipt in receipts:
            raise ValueError("两场比赛指向同一份结算凭证")
        receipts.add(receipt)
        score = data.get("scoreline") or ladder.read_final_score(directory)
        results.append(dict(run=directory.name, official=str(receipt.relative_to(day)), scoreline=score))
    return results


ORDINARY_IN_FLIGHT = {"match-requested", "playing", "settled"}
PEAK_IN_FLIGHT = {"peak-playing", "peak-credited"}


def open_window(game, pending):
    pinned = pending and pending.phase in ORDINARY_IN_FLIGHT | PEAK_IN_FLIGHT
    processes = game_power.ensure_input_allowed()["processes"]
    game_power.ensure_no_controller()
    live = any(game_power.APP_COMMAND[game_power.GAME].search(p["command"]) for p in processes)
    if not live:
        if pinned:
            raise RuntimeError("原比赛窗口已关闭，需核对在途对局的官方结算")
        game_power.start()
    info = session.read_info()
    w = session.game_window(info)
    if pinned:
        expected = pending.data["power"]["window"]
        if any(w[k] != expected[k] for k in ("pid", "id", "bounds")):
            raise RuntimeError("在途对局窗口已变化，需先核对原结算")
    if info["front"] != w["pid"]:
        game_power._focus(w["pid"])
    game.pinned = (w["pid"], w["id"], w["bounds"])
    return w


def finish_one(game, log):
    play_ladder_to_home(game, log)
    if log.phase != "closing" or log.data.get("settled_matches") != 1:
        raise RuntimeError("尚未核实本场结算")
    log.save("complete", scoreline=ladder.read_final_score(log.directory))
    log.event("done", "returned-to-ladder-home")
    print(score_text(log.data["scoreline"]), flush=True)


def daily_peak_entry(screen):
    if legend_daily.task_page(screen) or legend_daily.road_page(screen):
        return legend_daily.back_to_ladder(screen)
    if ladder.is_home(screen):
        back = screen.point(r"^返回$", legend_daily.BACK) or screen.point(r"(?i)^esc$", (55, 598, 99, 631))
        return Decision("leave-ordinary-for-peak", back)
    return peak.from_lobby(screen)


def play_daily_peak(game, log, window):
    if log.phase in {"starting", "entering", "peak-home"}:
        screen, _ = navigate(game, log, daily_peak_entry, {"peak-home"}, 110, retry_delays={"title-start": 12})
        if log.phase == "peak-home":
            previous = (log.data["batches"] or [log.data["before"]])[-1]["remaining"]
            if peak.quota(screen) != previous:
                raise RuntimeError("巅峰主页剩余名额与上次组结算不一致，需先对账")
            log.save("peak-home", power={"window": window})
        else:
            log.save("peak-home", before=peak.home_values(screen), batches=[], settled_matches=0,
                     power={"window": window}, shared_session=True)
    if log.phase in {"peak-home", "peak-playing", "peak-credited"}:
        peak.play(game, log)
    proof = log.data.get("final", {}).get("evidence")
    if log.phase not in {"closing", "peak-done"} or not proof or not (log.directory / proof).is_file():
        raise RuntimeError("巅峰结束时缺少官方名额凭证")
    log.save("complete", shared_session=True, reached_at=log.data.get("reached_at") or now())
    log.event("done", "handed-to-ordinary")


def session_run(day, *, inspect_only=False, with_peak=False):
    with exclusive(ROOT / "GAME_CONTROL.lock"):
        daily = RunState(day / "legend-daily", mode="legend-daily")
        peak_run = RunState(day / "peak", mode="peak", target=20, options={}) if with_peak else None
        peak_due = peak_run is not None and peak_run.phase != "complete"
        if not with_peak and read_json(day / "peak/progress.json").get("phase") in PEAK_IN_FLIGHT:
            raise RuntimeError("巅峰连续比赛尚在进行，请使用 --with-peak 续跑原轮次")
        if daily.phase == "closing" and not peak_due:
            close_run(daily)
        if (daily.phase == "complete" and not peak_due) or (inspect_only and daily.data.get("prechecked_at")):
            return daily.data
        with tempfile.TemporaryDirectory(prefix="efb-legend-") as scratch:
            game = GameWindow(select_helpers(ROOT), Path(scratch), scanner=Screen.read)
            active_log = daily
            try:
                results = matches(day)
                next_path = day / f"ladder-{len(results) + 1}"
                pending = RunState(next_path) if (next_path / "progress.json").exists() else None
                if inspect_only and pending and pending.phase not in {"starting", "selecting"}:
                    raise RuntimeError("有天梯对局尚在进行，请先续跑原对局")
                active_peak = peak_due and peak_run.phase in PEAK_IN_FLIGHT
                if active_peak and (not daily.data.get("prechecked_at") or pending and pending.phase in ORDINARY_IN_FLIGHT):
                    raise RuntimeError("在途巅峰记录与当天任务或普通对局不一致，需先对账")
                if peak_due and daily.phase in {"complete", "closing"}:
                    daily.save("inspected")
                window = open_window(game, peak_run if active_peak else pending)
                if pending and pending.phase not in {"starting", "selecting"}:
                    finish_one(game, pending)
                    results = matches(day)
                if peak_due:
                    if not daily.data.get("prechecked_at"):
                        legend_daily.inspect(game, daily)
                        daily.save("inspected", settled_matches=len(results), matches=results)
                    active_log = peak_run
                    play_daily_peak(game, peak_run, window)
                    active_log = daily
                while True:
                    task = legend_daily.inspect(game, daily)
                    daily.save("inspected", settled_matches=len(results), matches=results)
                    if inspect_only:
                        closed = game_power.stop()
                        if closed["state"] != "STOPPED" or closed["processes"]:
                            raise RuntimeError(closed.get("reason", "赛前任务已查，游戏尚未退出"))
                        daily.save("inspected", inspection_closed=closed)
                        return daily.data
                    if len(results) >= 2 and task["state"] in {"claimed", "no-pending-mail"}:
                        daily.save("closing", reached_at=now())
                        close_run(daily)
                        return daily.data
                    navigate(game, daily, legend_daily.back_to_ladder, {"ladder-home"}, 45)
                    one = RunState(day / f"ladder-{len(results) + 1}")
                    if one.phase in {"starting", "selecting"}:
                        one.save("selecting", power={"window": window}, shared_session=True)
                    finish_one(game, one)
                    results = matches(day)
            except (RuntimeError, OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
                if active_log is not daily:
                    active_log.event("blocked", "last-frame", game.image, reason=str(exc))
                daily.event("blocked", "daily-last-frame", game.image, reason=str(exc))
                raise


def ensure_prechecked(day):
    prior = read_json(day / "legend-daily" / "progress.json")
    if not prior.get("prechecked_at"):
        session_run(day, inspect_only=True)


def run_day(day, *, with_peak=False, inspect_only=False):
    day.mkdir(parents=True, exist_ok=True)
    with exclusive(day / "ladder-task.lock"):
        return session_run(day, inspect_only=inspect_only, with_peak=with_peak)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--with-peak", action="store_true", help="先检查每日任务，再踢周一巅峰和普通天梯")
    options.add_argument("--inspect-only", action="store_true", help="只做当天首次赛前任务检查")
    args = parser.parse_args()
    day = today()
    try:
        data = run_day(day, with_peak=args.with_peak, inspect_only=args.inspect_only)
    except BlockingIOError:
        print("已有游戏控制任务在运行", file=sys.stderr)
        return 2
    except (RuntimeError, OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        print(f"今日任务已保存。{exc}", file=sys.stderr)
        return 1
    peak_state = read_json(day / "peak/progress.json")
    if args.with_peak:
        for line in peak.report(day / "peak", peak_state):
            print(line)
    for match in data.get("matches", []):
        print(score_text(match["scoreline"]))
    task = data["task"]
    status = {"pending": "进行中", "complete": "任务已完成", "claimed": "已领取",
              "no-pending-mail": "已完成，收件箱无待领物品"}[task["state"]]
    reward = task["reward"] or ""
    amount = task["amount"] or ""
    item = f"{reward} ×{amount}" if amount and reward[:1].isdigit() else f"{amount}{reward}"
    print(f"{task['condition'] or '今日天梯任务'}　{item}　{status}")
    match_dirs = [day / match["run"] for match in data.get("matches", [])]
    for batch in peak_state.get("batches", []):
        match_dirs.extend(day / "peak" / f"peak-batch-{batch['number']:02d}" / f"match-{n:02d}"
                          for n in range(1, batch["matches"] + 1))
    if match_dirs:
        print(verification_summary(match_dirs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
