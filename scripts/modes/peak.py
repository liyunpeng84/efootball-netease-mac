"""Native continuous batches in the coach Peak ladder."""

import json
import subprocess
import time
from bisect import bisect_right
from collections import Counter
from datetime import datetime

import coach_advance
from coach_tools.individual_instructions import resume_open_menu
from coach_tools.pc_defense import name_key, text_in
import lobby
from coach_skip import Decision
from coach_tools.navigation import Screen, WAIT, navigate
from modes import ladder
from run_state import now

PRIMARY = (375, 325, 741, 397)
PEAK_HEADING = r"^教练天梯巅峰赛$"
DIGITS = r"(\d{1,2})"
HISTORY_CELLS = (72, 132, 189, 249, 309)


def selector_quota(screen):
    return ladder.number(screen.value(r"剩余参赛场次[:：]?" + DIGITS + r"$", (325, 242, 807, 285)))


def quota(screen):
    # The selector can obscure the last digit of the home counter.
    if screen.has(r"^连续比赛$", (455, 150, 684, 231)):
        return selector_quota(screen)
    return ladder.number(screen.value(r"本周可参[赛资]场次[:：]?" + DIGITS + r"$", (85, 172, 332, 217)))


def peak_home(screen):
    return screen.has(PEAK_HEADING, (70, 37, 495, 114)) and quota(screen) is not None


def home_values(screen):
    return {
        "remaining": quota(screen),
        "points": ladder.number(
            screen.value(r"天[梯棉]积分[:：]?(\d+)", (475, 455, 668, 520))
            or screen.value(r"^(\d{4,5})$", (535, 467, 668, 507))
        ),
        "rank": screen.value(r"^(\S+联赛)$", (255, 494, 397, 550)),
        "server_rank": ladder.number(screen.value(r"第(\d+)名", (140, 503, 258, 547))),
    }


def weekly_notice(screen):
    if screen.has(r"可参与场次刷新", (280, 198, 854, 364)):
        return Decision("weekly-refresh", screen.point(r"^确[认定認]$", (451, 370, 663, 477)))
    return None


def from_lobby(screen):
    notice = weekly_notice(screen)
    if notice:
        return notice
    if peak_home(screen):
        return Decision("peak-home")
    if lobby.match_lobby(screen):
        return Decision("ladder-trophy", (560, 460))
    ordinary = screen.has(r"^天梯赛[-一–—]教练$", (590, 165, 1045, 280))
    manual = screen.has(r"^天梯巅峰赛[-一–—]手动$", (65, 377, 505, 464))
    coach = screen.point(r"^天梯巅峰赛[-一–—]教[练缘]$", (588, 375, 1085, 475))
    if ordinary and manual and coach:
        return Decision("peak-coach-card", coach)
    return lobby.identify(screen)


def read_completion(screen):
    if not screen.has(r"^连续比赛已完成$", (400, 275, 725, 371)):
        return None
    n = screen.value(r"已完成(\d+)场连续比赛", (400, 364, 725, 414))
    delta = screen.value(r"本次段位分([+−-]\d+)", (400, 394, 725, 448))
    ok = screen.point(r"^确[认定認]$", (454, 452, 677, 502))
    if n and ok:
        return {"matches": int(n), "delta": int(delta.replace("−", "-")) if delta else None}
    return None


def batch_menu(screen):
    if screen.has(r"^请选择参赛模式$", (352, 171, 770, 245)):
        return Decision("choose-continuous", screen.point(r"^连续比赛$", (429, 380, 681, 438)))
    if screen.has(r"^连续比赛$", (455, 150, 684, 231)):
        return Decision("batch-selector")
    if peak_home(screen):
        return Decision("open-batch", screen.point(r"^前往比赛[>›〉]?$", (80, 140, 284, 192)))
    return WAIT


def batch_confirmation(screen):
    point = screen.point(r"^下一步[>›〉]?$", PRIMARY)
    if point:
        return point
    # Vision can omit 下 on the cyan button. Require the selector and its footer too.
    partial = screen.point(r"^一步$", (530, 354, 591, 388))
    if (partial and batch_menu(screen).page == "batch-selector" and selector_quota(screen) is not None
            and screen.has(r"^返回$", (497, 411, 624, 460))
            and coach_advance.color_fraction(screen.image, (405, 354, 512, 387),
                                            lambda r, g, b: r < 70 and g > 130 and b > 195) > 0.8):
        return partial
    return None


def check_stop(log):
    if (log.directory / "STOP_TAPS").exists():
        raise RuntimeError("已停止巅峰推进，请核对当前组及官方名额")


def begin_batch(game, log):
    check_stop(log)
    screen, _ = navigate(game, log, batch_menu, {"batch-selector"}, 55)
    for _ in range(3):
        remaining = selector_quota(screen)
        selection = screen.value(r"^([1-5]/[1-5])$", (725, 289, 796, 326))
        if remaining is None or not selection:
            raise RuntimeError("读不到连续比赛弹窗的周名额或本组场数")
        previous = (log.data["batches"] or [log.data["before"]])[-1]["remaining"]
        if remaining != previous:
            raise RuntimeError("弹窗剩余名额与上次核对值不符，需先对账")
        selected, maximum = map(int, selection.split("/"))
        settled = sum(batch["matches"] for batch in log.data["batches"])
        target = min(maximum, 5, log.data["target"] - settled, int(remaining))
        if not 1 <= target <= maximum:
            raise RuntimeError(f"官方可用名额 {remaining}，选择器上限 {maximum}，本组目标 {target}")
        if selected == target:
            break
        point = (558 + 139 * (target-1) / max(1, maximum-1), 307)
        log.event("click", "set-batch-size", game.image, point=point)
        game.action(point)
        time.sleep(0.8)
        screen = game.capture()
    else:
        raise RuntimeError("连续比赛场数未确认")
    confirm = batch_confirmation(screen)
    if not confirm:
        raise RuntimeError("找不到连续比赛弹窗的下一步")
    check_stop(log)
    event = log.event("intent", "start-batch", game.image, point=confirm, matches=target)
    pending = {"number": len(log.data["batches"])+1, "matches": target, "before": int(remaining),
               "request": event["image"], "tap_sessions": 0, "started_at": event["time"]}
    log.save("peak-playing", pending=pending)
    game.action(confirm)


def batch_play(screen):
    if screen.has(r"^无法进行比赛$") and screen.has(r"已退场精选"):
        raise RuntimeError("巅峰阵容中有已退场的精选卡。打开球队阵容，核对首发和替补的红色「已退场」标记")
    completion = read_completion(screen)
    if completion:
        return Decision("batch-done")
    if screen.has(r"^连续比赛已完成$", (400, 275, 725, 371)):
        return WAIT
    if peak_home(screen):
        return Decision("between-match-home")
    decision = ladder.pregame(screen)
    if decision.page in ladder.FINAL:
        return ladder.finish(screen)
    if decision.page in ladder.LIVE or decision.point:
        return decision
    if screen.has(r"^球员状态$", (30, 30, 790, 260)):
        return ladder.finish(screen)
    return WAIT


def hud_teams(screen):
    home = screen.value(r"^([A-Z]{2,4})$", (52, 58, 125, 101))
    away = screen.value(r"^([A-Z]{2,4})$", (182, 58, 255, 101))
    return [home, away] if home and away else None


def play_batch(game, log):
    stop_file = log.directory / "STOP_TAPS"
    check_stop(log)
    active = log.data["pending"]
    if active.get("instruction_match") and not active.get("next_kickoff"):
        current = log.directory / f"peak-batch-{active['number']:02d}" / f"match-{active['instruction_match']:02d}"
        resume_open_menu(game, current, stop_file)

    def between_matches(screen):
        check_stop(log)
        page = batch_play(screen)
        pending = log.data["pending"]
        boundary = {"confirm-stadium", "confirm-kits", "confirm-lineup", "full-time", "penalties-result", "player-rating"}
        if page.page in boundary and pending.get("instruction_match") and not pending.get("next_kickoff"):
            log.save("peak-playing", pending={**pending, "next_kickoff": True})
        return page

    while True:
        # This deadline is for a stalled screen between matches. The tap engine
        # has its own deadline once a moving match clock is confirmed.
        screen, page = navigate(game, log, between_matches, {"batch-done", "match-hud"}, 240)
        pending = log.data["pending"]
        if page.page == "batch-done":
            result = read_completion(screen)
            if not 1 <= result["matches"] <= pending["matches"]:
                raise RuntimeError("巅峰赛的官方组场数超出本组申请")
            record = log.event("credit", "peak-batch-settlement", game.image)
            log.save("peak-credited", credit={**pending, "requested": pending["matches"], **result,
                                             "settlement": record["image"], "settled_at": record["time"]})
            return
        if stop_file.exists():
            raise RuntimeError("已停止巅峰连点")
        tap_number = pending["tap_sessions"]+1
        match_number = pending.get("instruction_match", 0)
        teams = hud_teams(screen)
        changed_opponent = (teams and pending.get("hud_teams") and set(teams) != set(pending["hud_teams"])
                            and time.time() - pending.get("instruction_started_at", time.time()) > 120
                            and screen.has(r"^(?:[0-9]|10)[:：.]\d{2}\D*$", (244, 52, 365, 104)))
        new_match = (not match_number or pending.get("next_kickoff")
                     or changed_opponent)
        if new_match:
            match_number += 1
        pending = {**pending, "tap_sessions": tap_number, "instruction_match": match_number, "next_kickoff": False,
                   "instruction_started_at": time.time() if new_match else pending.get("instruction_started_at", time.time()),
                   "hud_teams": teams or (None if new_match else pending.get("hud_teams"))}
        log.save("peak-playing", pending=pending)
        batch = log.directory / f"peak-batch-{pending['number']:02d}"
        directory = batch / f"tap-{tap_number:02d}"
        directory.mkdir(parents=True, exist_ok=True)
        result = coach_advance.play_one(game, directory, stop_file, seconds=900,
                                        instruction_directory=batch / f"match-{match_number:02d}")
        log.event("end-taps", result["page"] or result["status"], result=result)
        if result["page"] == "next-match-hud":
            log.save("peak-playing", pending={**pending, "next_kickoff": True})
        if result["status"] == "stopped":
            raise RuntimeError("已停止巅峰连点")


def recent_results(screen, count):
    results = Counter(win=0, draw=0, loss=0, unknown=0)
    for x in HISTORY_CELLS[:count]:
        r, g, b = screen.image.getpixel((x, 358))
        if g > 165 and g > 1.3*r:
            outcome = "win"
        elif r > 165 and r > 1.3*g:
            outcome = "loss"
        elif 67 < min(r, g, b) <= max(r, g, b) < 105:
            outcome = "draw"
        else:
            outcome = "unknown"
        results[outcome] += 1
    return dict(results)


def rating_roster_side(directory, picks):
    players = [player for group in picks.values() for player in group]
    own = {name_key(p["name"]) for p in players if p.get("side") == "own"}
    opponents = {name_key(p["name"]) for p in players if p.get("side") == "opponent"}
    if not own or not opponents:
        return None
    for path in [*sorted(directory.glob("*-player-rating.jpg")), directory / "stop-frame.jpg"]:
        if not path.is_file():
            continue
        screen = Screen.read(path)
        if not screen.has(r"^球员评[价價]$", (630, 202, 764, 236)):
            continue
        left = {name_key(n) for n in text_in(screen, (344, 229, 575, 548))}
        right = {name_key(n) for n in text_in(screen, (737, 229, 975, 548))}
        if own & (left - right) and opponents & (right - left):
            return "home"
        if own & (right - left) and opponents & (left - right):
            return "away"
    return None


def batch_scores(directory, count):
    """Assign each terminal scorecard to the match whose kickoff preceded its tap session."""
    starts, picks = [], []
    for index in range(1, count + 1):
        progress = directory / f"match-{index:02d}" / "individual-instructions" / "progress.json"
        if not progress.exists():
            return {}
        instructions = json.loads(progress.read_text())
        started = instructions.get("started_at")
        if not started:
            return {}
        starts.append(datetime.fromisoformat(started))
        picks.append(instructions.get("picks", {}))
    if starts != sorted(set(starts)):
        return {}

    candidates = {}
    for taps in directory.glob("tap-*/coach-advance-*/taps.jsonl"):
        with taps.open() as file:
            first = file.readline().strip()
        if not first:
            continue
        index = bisect_right(starts, datetime.fromisoformat(json.loads(first)["time"]))
        if index:
            score = ladder.read_final_score(taps.parent)
            if score:
                if score["home"] == score["away"]:
                    score["our_side"] = rating_roster_side(taps.parent, picks[index - 1])
                key = score["home"], score["away"], tuple(score["goals"]), tuple(score["penalties"] or ())
                matched = candidates.setdefault(index, {})
                if key not in matched or score.get("our_side"):
                    matched[key] = score
    return {index: next(iter(scores.values())) for index, scores in candidates.items() if len(scores) == 1}


def report(directory, state):
    """Only official group settlements contribute to the match count."""
    lines = []
    played = 0
    for batch in state.get("batches", []):
        number, count, results = batch["number"], batch["matches"], batch["results"]
        summary = f"巅峰第 {number} 组　{count} 场，{results['win']} 胜 {results['draw']} 平 {results['loss']} 负"
        if results.get("unknown"):
            summary += f"，另有 {results['unknown']} 场战果待核"
        lines.append(summary)
        try:
            scores = batch_scores(directory / f"peak-batch-{number:02d}", count)
        except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError):
            scores = {}
        for index, score in sorted(scores.items()):
            lines.append(f"第 {played + index} 场　" + ladder.score_text(score))
        played += count
    final = state.get("final", {})
    if final:
        lines.append(f"巅峰共 {played} 场，本周剩余 {final['remaining']} 场，段位积分 {final['points']}")
    return lines


def reconcile_batch(game, log):
    credit = log.data["credit"]
    expected = credit["before"]-credit["matches"]

    def identify(screen):
        if read_completion(screen):
            return Decision("confirm-batch-result", screen.point(r"^确[认定認]$", (454, 452, 677, 502)))
        if peak_home(screen) and quota(screen) == expected:
            return Decision("verified-peak-home")
        return WAIT

    screen, _ = navigate(game, log, identify, {"verified-peak-home"}, 75)
    proof = log.event("verified", "peak-home-after-batch", game.image, remaining=expected)
    batch = {**credit, **home_values(screen), "home": proof["image"],
             "results": recent_results(screen, credit["matches"])}
    batches = [*log.data["batches"], batch]
    log.save("peak-home", batches=batches, settled_matches=sum(row["matches"] for row in batches),
             pending=None, credit=None)


def play(game, log):
    if log.phase == "entering":
        screen, _ = navigate(game, log, from_lobby, {"peak-home"}, 110, retry_delays={"title-start": 12})
        log.save("peak-home", before=home_values(screen), batches=[], settled_matches=0)
    while True:
        if log.phase == "peak-home":
            game.scanner = Screen.read
            screen = game.capture()
            if not peak_home(screen):
                raise RuntimeError("当前画面未确认巅峰周名额")
            count = log.data["settled_matches"]
            inspect = log.data["options"].get("inspect")
            if inspect or count >= log.data["target"] or quota(screen) == 0:
                final = home_values(screen)
                proof = log.event("verified", "peak-final", game.image, matches=count, **final)
                totals = Counter()
                for batch in log.data["batches"]:
                    totals.update(batch["results"])
                reason = "inspection" if inspect else ("target" if count >= log.data["target"] else "weekly-quota")
                log.save("peak-done", final={**final, "evidence": proof["image"]}, results=dict(totals),
                         finish_reason=reason)
                return
            begin_batch(game, log)
        if log.phase == "peak-playing":
            play_batch(game, log)
        if log.phase == "peak-credited":
            reconcile_batch(game, log)
        if log.phase == "peak-done":
            return
