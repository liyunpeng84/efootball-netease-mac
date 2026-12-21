#!/usr/bin/env python3
"""Run or resume a local eFootball coach task from its progress directory."""

import argparse
from runtime_paths import run_path
import fcntl
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import coach_advance
import game_power
import lobby
from coach_skip import GameWindow, ROOT, normalize, select_helpers
from coach_tools import session
from coach_tools.individual_instructions import resume_open_menu
from coach_tools.navigation import Screen
from modes import ladder
from run_state import RunState, now


def close_run(log):
    result = game_power.stop()
    if result["state"] != "STOPPED" or result["processes"]:
        log.save("closing", close_attempt=result)
        raise RuntimeError(result.get("reason", "游戏进程尚未退出"))
    log.save("complete", closed=result, closed_at=now())
    log.event("done", "all-apps-closed")


def operate(game, log):
    if log.phase == "complete":
        return
    if log.phase == "closing":
        close_run(log)
        return

    if log.phase == "starting":
        power = game_power.start()
        log.save("lobby", power=power)
        log.event("ready", "game-window")
    game_power.ensure_input_allowed()
    game_power.ensure_no_controller()
    expected = log.data["power"]["window"]
    info = session.read_info()
    current = session.game_window(info)
    if any(current[k] != expected[k] for k in ("pid", "id", "bounds")):
        raise RuntimeError("游戏窗口与本轮记录不一致")
    if info["front"] != current["pid"]:
        game_power._focus(current["pid"])
    game.pinned = (current["pid"], current["id"], current["bounds"])
    if log.phase == "lobby":
        lobby.enter(game, log)
        log.save("selecting")
    play_ladder_to_home(game, log)
    if log.phase == "closing":
        close_run(log)


def play_ladder_to_home(game, log):
    """Settle one ordinary coach match and verify the credited ladder home."""
    if log.phase == "selecting":
        ladder.start_one(game, log)
    if log.phase in {"match-requested", "playing"}:
        resume_open_menu(game, log.directory, log.directory / "STOP_TAPS")
        page = ladder.join_or_resume(game, log)
        while page in ladder.LIVE:
            kickoff = log.data.get("kickoff_seen_at") or now()
            log.save("playing", kickoff_seen_at=kickoff)
            log.event("start", "match-taps")
            stop_file = log.directory / "STOP_TAPS"
            match = coach_advance.play_one(game, log.directory, stop_file, seconds=coach_advance.DEFAULT_SECONDS)
            if match["status"] == "stopped" or stop_file.exists():
                raise RuntimeError("赛中连点已停止，续跑前核对本轮 STOP_TAPS")
            log.save("playing", match=match)
            if match["status"] != "time-limit":
                break
            log.event("check", "match-timer-expired", game.image, match=match)
            page = ladder.join_or_resume(game, log)
        ladder.collect(game, log)
    if log.phase == "settled":
        ladder.verify_home(game, log)


def run_one(directory):
    # One lock covers power, navigation, the timed clicker, the optional skip and close.
    with (ROOT / "GAME_CONTROL.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = RunState(directory)
        if state.phase != "complete":
            with tempfile.TemporaryDirectory(prefix="efb-ladder-") as scratch:
                game = GameWindow(select_helpers(ROOT), Path(scratch), scanner=Screen.read)
                try:
                    operate(game, state)
                except (RuntimeError, OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
                    state.event("blocked", "last-frame", game.image, reason=str(exc))
                    raise
        if state.phase != "complete" or state.data.get("settled_matches") != 1:
            raise RuntimeError(f"任务尚未完成，当前阶段 {state.phase}")
        if not state.data.get("scoreline"):
            scoreline = ladder.read_final_score(state.directory)
            if scoreline:
                state.save("complete", scoreline=scoreline)
        return state.data


def run_mode(directory, mode, target, options, play):
    with (ROOT / "GAME_CONTROL.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        log = RunState(directory, mode=mode, target=target, options=options)
        if log.phase == "complete":
            return log.data
        if log.phase == "closing":
            close_run(log)
            return log.data
        game_power.ensure_input_allowed()
        game_power.ensure_no_controller()
        if log.phase == "starting":
            power = game_power.start()
            log.save("entering", power=power)
            log.event("ready", "game-window")
        info = session.read_info()
        window = session.game_window(info)
        if any(window[key] != log.data["power"]["window"][key] for key in ("pid", "id", "bounds")):
            raise RuntimeError("游戏窗口与本轮记录不一致")
        if info["front"] != window["pid"]:
            game_power._focus(window["pid"])
        with tempfile.TemporaryDirectory(prefix=f"efb-{mode}-") as scratch:
            game = GameWindow(select_helpers(ROOT), Path(scratch), scanner=Screen.read)
            game.pinned = (window["pid"], window["id"], window["bounds"])
            try:
                play(game, log)
                log.save("closing", reached_at=now())
                close_run(log)
            except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as error:
                log.event("blocked", "last-frame", game.image, reason=str(error))
                raise
        return log.data


def main(before_match=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["ladder", "tour", "peak", "challenge", "promotion", "championship"],
                        help="普通天梯、巡回、巅峰、分组挑战、晋级之路、冠军赛")
    parser.add_argument("--run-dir", type=run_path, help="默认自动建目录，续跑时指定原目录")
    goal = parser.add_mutually_exclusive_group()
    goal.add_argument("--points", type=int, help="巡回总活动积分目标")
    goal.add_argument("--matches", type=int, help="巡回、分组挑战、晋级指定场数，或巅峰、冠军赛场数上限")
    goal.add_argument("--before-top", action="store_true", help="晋级只踢低于顶尖球员的关卡")
    parser.add_argument("--reward-ratings", help="核对晋级奖励卡面后填写三组评分，如 81+82,80+81,83+82")
    parser.add_argument("--tie-choice", type=int, choices=(1,2,3), help="评分并列时选左、中、右哪一项")
    parser.add_argument("--event", help="巡回或分组挑战活动全名，默认识别对应活动")
    parser.add_argument("--probe-intro", action="store_true", help="单场巡回复测入场确认键")
    parser.add_argument("--inspect", action="store_true", help="只核对巅峰主页和周名额后退出")
    parser.add_argument("--json", action="store_true", help="输出完整机器记录")
    args = parser.parse_args()
    if args.mode != "promotion" and (args.before_top or args.reward_ratings or args.tie_choice):
        parser.error("--before-top、--reward-ratings、--tie-choice 仅适用于晋级")
    if args.tie_choice and not args.reward_ratings:
        parser.error("--tie-choice 需与核对后的评分一起使用")
    if args.mode != "tour" and (args.points is not None or args.probe_intro):
        parser.error("--points、--probe-intro 仅适用于 tour")
    if args.event and args.mode not in {"tour", "challenge"}:
        parser.error("--event 适用于 tour 或 challenge")
    if args.mode == "tour" and not (args.matches or args.points):
        parser.error("巡回请指定 --points 或 --matches")
    if args.mode == "peak" and not (args.matches or args.inspect):
        parser.error("巅峰请指定 --matches 或 --inspect")
    if args.points is not None and args.points < 1:
        parser.error("--points 须为正整数")
    if args.matches is not None and (args.matches < 1 or args.mode == "ladder" or
                                     (args.mode == "peak" and args.matches > 20)):
        parser.error("普通天梯固定一场，巅峰可指定 1 至 20 场，巡回可指定正整数")
    if args.mode == "championship" and args.matches is not None and args.matches > 7:
        parser.error("一届冠军赛最多 7 场")
    if args.probe_intro and args.matches != 1:
        parser.error("--probe-intro 需要 --matches 1")
    if args.inspect and (args.mode != "peak" or args.matches is not None):
        parser.error("--inspect 适用于巅峰名额核对")
    directory = args.run_dir
    if directory is None:
        prefix = f"{args.mode}_{now()[:19].replace(':', '').replace('-', '').replace('T', '_')}_"
        directory = Path(tempfile.mkdtemp(prefix=prefix, dir=ROOT / "runs"))
    print(f"轮次目录 {directory.resolve()}", file=sys.stderr, flush=True)
    try:
        if before_match and not args.inspect and not (directory / "progress.json").exists():
            before_match()
        if args.mode == "ladder":
            result = run_one(directory)
        elif args.mode == "tour":
            from modes import tour
            options = {"goal": "matches" if args.matches else "points",
                       "event": normalize(args.event) if args.event else None, "probe_intro": args.probe_intro}
            result = run_mode(directory, "tour", args.matches or args.points, options, tour.play)
        elif args.mode == "challenge":
            from modes import challenge
            options = {"goal": "matches" if args.matches else "event",
                       "event": normalize(args.event) if args.event else None}
            result = run_mode(directory, "challenge", args.matches or 1, options, challenge.play)
        elif args.mode == "promotion":
            from functools import partial
            from modes import promotion
            options = {"reward": "maximum-sum" if (ROOT / "highest-total.enabled").is_file() else "manual"}
            options.update({"until_before": "顶尖球员"} if args.before_top else {"goal": "matches"})
            play = partial(promotion.play,ratings=args.reward_ratings,tie=args.tie_choice)
            result = run_mode(directory, "promotion", args.matches or 1, options, play)
        elif args.mode == "championship":
            from modes import championship
            result = run_mode(directory, "championship", args.matches or "current-entry", None, championship.play)
        else:
            from modes import peak
            options = {"inspect": True} if args.inspect else {}
            result = run_mode(directory, "peak", args.matches or 20, options, peak.play)
    except BlockingIOError:
        print("已有游戏控制脚本在运行", file=sys.stderr)
        return 2
    except (RuntimeError, OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        print(f"已保存轮次 {directory}。{exc}", file=sys.stderr)
        return 1
    if args.mode in {"challenge","promotion"} and not args.json:
        for match in result.get("matches", []):
            print(f"第{match['stage']}关　" + (ladder.score_text(match["score"]) if match.get("score")
                  else (match.get("history_score") or "已结算，比分待核")))
    elif args.mode == "ladder" and not args.json:
        print(ladder.score_text(result.get("scoreline")))
    elif args.mode == "championship" and not args.json:
        for match in result.get("matches", []):
            print(match["stage"].replace("決", "决"), ladder.score_text(match.get("score")))
        if result.get("outcome"):
            print("本届成绩", result["outcome"])
        elif result.get("tournament_complete") and not result.get("matches"):
            print("本期冠军赛已完成")
    elif args.mode == "peak" and not args.json:
        for line in peak.report(directory, result):
            print(line)
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
