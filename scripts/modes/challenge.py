"""Numbered coach-mode challenges with official per-stage settlement."""

import re
import shutil
import time

import coach_advance
from coach_tools.individual_instructions import resume_open_menu
import lobby
from coach_skip import Decision, green_check
from coach_tools.navigation import Screen, WAIT, navigate
from modes import ladder, tour


HEADER = (58, 38, 730, 129)
GO = (38, 143, 285, 224)
FOOT_BACK = (32, 577, 255, 648)
DONE = {"stage-complete", "stage-progress"}
OFFLINE = "challenge-offline"


def is_list(s):
    return s.has(r"^挑战清单$", (42, 55, 344, 136))


def is_home(s, event):
    return (s.has("^" + re.escape(event) + "$", HEADER) and s.has("完成的条件", (360, 134, 638, 187))
            and s.has("活动信息", (376, 234, 654, 296)) and s.has("前往比赛", GO))


def progress(s):
    return {"points": s.value(r"^(\d+/\d+)$", (872, 166, 1010, 222)),
            "played": s.value(r"^(\d+/\d+)$", (399, 303, 548, 345))}


def completed(s):
    if s.has(r"再次进行挑战|仍在进行中", (230, 416, 900, 480)):
        return s.value(r"^完成挑战0?(\d+)$", (365, 334, 752, 416))
    return None


def finished_home(s, event):
    if s.has("^" + re.escape(event) + "$", HEADER) and s.has("完成挑战可获得", (383, 179, 765, 225)):
        return s.value(r"完成挑战0?(\d+)$", (392, 143, 742, 187))
    return None


def notice(s):
    if s.has(r"^使用固定智能辅助设置的活动$|^控制选项已更改$|^已解锁|^解锁挑战|^新的挑战已解锁|^挑战\d+已解锁$", (220, 191, 908, 420)):
        return Decision("challenge-notice", s.point(r"^确定$", (345, 330, 785, 552)))
    if s.has(r"物品已送到收件箱|物品已发送到收件箱|奖励已发放至收件箱|物品已发送至收件箱") or s.has(
            r"^活动奖励$", (300, 165, 820, 405)):
        return Decision("challenge-reward", s.point(r"^确定$|^接收$", (345, 327, 797, 581)))
    return None


def credit(s, pending, event):
    n = completed(s) or finished_home(s, event)
    if n:
        if int(n) != pending["stage"]:
            raise RuntimeError("通关弹窗的编号与待结算关卡不同")
        return Decision("stage-complete")
    popup = notice(s)
    if popup:
        return popup
    if is_home(s, event) and tour.coach_on(s):
        after = progress(s)
        before = pending["before"]
        if after["played"] and before["played"]:
            played, limit = map(int, after["played"].split("/"))
            previous, old_limit = map(int, before["played"].split("/"))
            if limit == old_limit and played == previous + 1:
                return Decision("stage-progress")
    return None


def login_button(s):
    if s.has(r"^未登录$", (595, 190, 850, 250)) and s.has(r"检查.*网络环境.*登录游戏", (473, 249, 966, 312)):
        return s.point(r"^登录$", (592, 315, 871, 375))
    return None


def enter_lobby(s):
    point = login_button(s)
    return Decision("challenge-login", point) if point else lobby.identify(s)


def history_result(s, slot=0):
    # Each new result goes in the top-left slot. Older scores move one slot right.
    x = 90 + 60 * (slot % 5)
    y = 350 + 84 * (slot // 5)
    return s.value(r"^(\d{1,2}[-–:−]\d{1,2})$", (x - 27, y - 18, x + 27, y + 18))


def unchanged_history(before, after, played):
    previous = [history_result(before, i) for i in range(played)]
    return (all(previous) and previous == [history_result(after, i) for i in range(played)]
            and history_result(before, played) is None and history_result(after, played) is None)


def record_credit(game, log, s, d):
    pending = log.data["pending"]
    directory = log.directory / pending["dir"]
    proof = log.event("credit", d.page, game.image, stage=pending["stage"])
    score = ladder.read_final_score(directory)
    history_score = history_result(s) if s.has("^" + re.escape(log.data["event_name"]) + "$", HEADER) else None
    stadium = directory / "stadium.jpg"
    if not score and history_score and stadium.is_file():
        teams = Screen.read(stadium)
        home = teams.value(r"^(.+)$", (275, 69, 492, 104))
        away = teams.value(r"^(.+)$", (275, 111, 492, 150))
        if home and away and home != away:
            history_image = directory / "official-history.jpg"
            shutil.copyfile(game.image, history_image)
            score = dict(home=home, away=away, goals=list(map(int, re.split(r"[-–:−]", history_score))),
                         penalties=None, evidence=history_image.name, teams=stadium.name)
    row = {"stage": pending["stage"], "serial": pending["serial"], "dir": pending["dir"],
           "score": score, "history_score": history_score,
           "complete": d.page == "stage-complete", "official": proof["image"], "before": pending["before"],
           "after": progress(s), "settled_at": proof["time"], "advance": pending.get("advance")}
    rows = [*log.data.get("matches", []), row]
    log.save("stage-credited", pending=None, matches=rows, settled_matches=len(rows),
             selected_stage=None if row["complete"] else row["stage"])
    print(ladder.score_text(score) if score else f"活动历史比分 {history_score or '待核'}", flush=True)


def recover_match(game, log):
    pending = log.data["pending"]
    event, stage = log.data["event_name"], pending["stage"]
    selected = False

    pages = {"challenge-catalog", "challenge-list", "challenge-home", "challenge-finished-home", "challenge-completed-popup"}
    for _ in range(26):
        s, d = navigate(game, log, lambda s: arrival(s, event), pages, 125,
                        retry_delays={"title-start": 13, "challenge-login": 15})
        if d.page == "challenge-catalog":
            card = catalog_card(s, event)
            point = card[1] if card else None
        elif d.page == "challenge-list":
            cards = stage_cards(s)
            match = next((card for card in cards if card[0] == stage), None)
            if not match and cards:
                game.action(key=124 if cards[-1][0] < stage else 123)
                time.sleep(1)
                continue
            if match and match[1]:
                record_credit(game, log, s, Decision("stage-complete"))
                return
            point = match[3] if match and match[2] else None
            selected = bool(point)
        elif selected or completed(s) or finished_home(s, event):
            result = credit(s, pending, event)
            if result and result.page in DONE:
                record_credit(game, log, s, result)
                return
            if not selected or not is_home(s, event) or not tour.coach_on(s) or progress(s) != pending["before"]:
                raise RuntimeError("重连后关卡数据已变化，需核对比赛历史")
            played = int(progress(s)["played"].split("/")[0])
            before = Screen.read(log.directory / pending["evidence"])
            if not unchanged_history(before, s, played):
                raise RuntimeError("重连前后的比赛历史不一致，需核对活动积分")
            page = "reconnected-match-uncredited" if log.phase == "reconnecting" else "request-not-started"
            proof = log.event("verified", page, game.image, stage=stage)
            attempts = [*log.data.get("uncredited_attempts", []), {**pending, "official": proof["image"]}]
            log.save("stage-home", pending=None, selected_stage=stage, uncredited_attempts=attempts)
            return
        else:
            point = s.point(r"返回$", FOOT_BACK)
        if not point:
            raise RuntimeError("重连后未找到原活动或原关卡入口")
        log.event("click", "restore-" + d.page, game.image, stage=stage, point=point)
        game.action(point)
        time.sleep(1.5)
    raise RuntimeError("重连后未能核实原关卡的结算")


def play_match(game, log):
    event = log.data["event_name"]
    pending = log.data["pending"]
    directory = log.directory / pending["dir"]
    directory.mkdir(exist_ok=True)
    check_home_after = time.monotonic() + 5

    def identify(s, match_page):
        d = Decision(OFFLINE) if login_button(s) else credit(s, pending, event) or match_page(s)
        if (d.page == "loading" and log.phase == "match-requested" and time.monotonic() >= check_home_after
                and not (directory / "stadium.jpg").exists() and arrival(s, event).page == "challenge-home"):
            return Decision("pending-stage-home")
        if d.page == "confirm-stadium" and not (directory / "stadium.jpg").exists():
            shutil.copyfile(game.image, directory / "stadium.jpg")
        if d.page in ladder.FINAL:
            dest = directory / f"official-{d.page}.jpg"
            if not dest.exists():
                shutil.copyfile(game.image, dest)
        return d

    if log.phase in {"match-requested", "playing"}:
        resume_open_menu(game, directory, directory / "STOP_TAPS")
        while True:
            _, d = navigate(game, log, lambda s: identify(s, ladder.pregame),
                            ladder.LIVE | ladder.FINAL | DONE | {OFFLINE, "pending-stage-home"}, 255)
            if d.page in {OFFLINE, "pending-stage-home"}:
                log.save("reconnecting" if d.page == OFFLINE else "verifying-stage")
                return
            if d.page not in ladder.LIVE:
                break
            log.save("playing")
            stop = directory / "STOP_TAPS"
            result = coach_advance.play_one(game, directory, stop, seconds=coach_advance.DEFAULT_SECONDS)
            if result["status"] == "stopped" or stop.exists():
                raise RuntimeError("本场定点连点已停止")
            log.save("playing", pending={**pending, "advance": result})
            if result["status"] != "time-limit":
                break
        log.save("settling")
    s, d = navigate(game, log, lambda s: identify(s, ladder.finish), DONE | {OFFLINE}, 90)
    if d.page == OFFLINE:
        log.save("reconnecting")
        return
    record_credit(game, log, s, d)


def start_match(game, log, s):
    values = progress(s)
    selected = log.data.get("selected_stage")
    if (not selected or not is_home(s, log.data["event_name"]) or not tour.coach_on(s)
            or not all(values.values()) or completed(s) or s.has(r"再次挑战|重新挑战")):
        raise RuntimeError("尚未核实未完成关卡、教练模式和赛前进度")
    point = s.point(r"^前往比赛$", GO)
    if not point:
        raise RuntimeError("本关的前往比赛按钮未就绪")
    serial = len(log.data.get("matches", [])) + 1
    current, target = map(int, values["points"].split("/"))
    if current >= target:
        raise RuntimeError("本关积分已达标，需先核对清单")
    folder = f"match-{serial:02d}"
    attempt = 1
    while (log.directory / folder).exists():
        attempt += 1
        folder = f"match-{serial:02d}-retry-{attempt}"
    pending = dict(stage=selected, serial=serial, before=values, dir=folder)
    proof = log.event("intent", "challenge-kick", game.image, **pending)
    log.save("match-requested", pending={**pending, "evidence": proof["image"]})
    game.action(point)


def stage_cards(s):
    """Read the number and green completion mark on each visible card."""
    cards = []
    if not is_list(s):
        return cards
    for w in s.words:
        x, y = w["x"] + w["w"] / 2, w["y"] + w["h"] / 2
        if not (51 < x < 1058 and 170 < y < 238 and re.fullmatch(r"\d{2}", w["text"])):
            continue
        done = green_check(s.image, (int(x + 188), 118, min(1120, int(x + 275)), 179), 115)
        glyph = s.image.crop((int(x - 34), int(y - 18), int(x + 32), int(y + 15)))
        unlocked = sum(min(rgb) > 172 for rgb in glyph.getdata()) > 95
        cards.append((int(w["text"]), done, unlocked, (min(1060, int(x + 68)), 284)))
    return sorted(cards)


def catalog_card(s, event):
    if not tour.activities(s):
        return None
    # The event title may wrap, with a separate small "挑战赛" category above it.
    stem = event.removesuffix("挑战赛")
    point = s.point("^" + re.escape(stem) + "(?:挑战赛)?$", (50, 179, 1087, 225))
    if point is None:
        return None
    title_word = next(w for w in s.words if re.fullmatch(re.escape(stem) + "(?:挑战赛)?", w["text"])
                      and 176 < w["y"] + w["h"] / 2 < 229)
    x = int(title_word["x"])
    control = s.point(r"^进入$|^继续$", (x - 14, 493, min(1100, x + 285), 557))
    checked = green_check(s.image, (x + 259, 117, min(1120, x + 318), 169), 105)
    return checked, control


def computer_catalog(s):
    if tour.activities(s):
        point = s.point(r"^对阵电脑$", (350, 45, 536, 109))
        if point and min(s.image.getpixel((int(point[0]) - 65, 74))) > 190:
            return Decision("computer-activities")
        return Decision("select-computer", point)
    if lobby.match_lobby(s):
        return Decision("open-activities", s.point(r"^比赛活动$", (45, 420, 365, 520)))
    return enter_lobby(s)


def numbered_events(s):
    names = []
    for label in s.words:
        x, y = label["x"], label["y"] + label["h"] / 2
        if label["text"] != "挑战赛" or not (145 < y < 180):
            continue
        lines = [w for w in s.words if x - 11 < w["x"] < x + 40 and
                 y + 14 < w["y"] + w["h"] / 2 < y + 85 and "时间" not in w["text"]]
        name = "".join(w["text"] for w in sorted(lines, key=lambda w: w["y"]))
        if name.endswith("挑战赛"):
            names.append(name)
    return names


def arrival(s, event):
    if completed(s):
        return Decision("challenge-completed-popup")
    popup = notice(s)
    if popup:
        return popup
    if is_list(s):
        return Decision("challenge-list")
    if finished_home(s, event):
        return Decision("challenge-finished-home")
    if is_home(s, event):
        # The home text is visible behind a fading notice before its buttons accept input.
        if not (coach_advance.is_active_button(s.image, (195, 616))
                or coach_advance.is_active_button(s.image, (195, 616), light=True)):
            return WAIT
        if tour.coach_on(s):
            return Decision("challenge-home")
        if s.has(r"^教练模式$", (750, 52, 848, 103)):
            left = coach_advance.color_fraction(s.image, (895, 70, 900, 78), lambda r,g,b: min(r,g,b) > 200)
            if left > 0.6:
                return Decision("challenge-enable-coach", (909, 74))
        return WAIT
    if tour.activities(s):
        return Decision("challenge-catalog")
    if s.has("^" + re.escape(event) + "$", HEADER) and s.has(r"^详情$", (134, 482, 490, 548)):
        return Decision("challenge-intro", s.point(r"^进入$", (123, 414, 493, 486)))
    if lobby.match_lobby(s):
        return Decision("open-activities", s.point(r"^比赛活动$", (45, 420, 365, 520)))
    return enter_lobby(s)


def select_or_finish(game, log):
    event = log.data["event_name"]
    checks = {"challenge-catalog", "challenge-list", "challenge-home", "challenge-finished-home", "challenge-completed-popup"}
    for _ in range(26):
        s, d = navigate(game, log, lambda s: arrival(s, event), checks, 115, retry_delays={"title-start": 13})
        rows = log.data.get("matches", [])
        if d.page == "challenge-completed-popup":
            n = int(completed(s))
            if rows and (n != rows[-1]["stage"] or not rows[-1]["complete"]):
                raise RuntimeError("完成提示与已结算场次不符")
            point = s.point(r"^确定$", (386, 467, 743, 548))
        elif d.page in {"challenge-home", "challenge-finished-home"}:
            if reached_count(log):
                log.save("matches-complete")
                return None
            if d.page == "challenge-home" and log.data.get("selected_stage"):
                return s
            point = s.point(r"返回$", FOOT_BACK)
        elif d.page == "challenge-list":
            if reached_count(log):
                log.save("matches-complete")
                return None
            cards = stage_cards(s)
            playable = [c for c in cards if not c[1] and c[2]]
            if playable:
                n, _, _, point = playable[0]
                log.save("selecting-stage", selected_stage=n)
            elif cards and all(c[1] for c in cards):
                # A sliver of the next dark card is visible at the right edge if more stages exist.
                if min(s.image.getpixel((1101, 360))) >= 23:
                    game.action(key=124)
                    time.sleep(0.8)
                    continue
                log.save("checking-event", selected_stage=None)
                point = s.point(r"返回$", FOOT_BACK)
            else:
                raise RuntimeError("清单里尚未读到可进入的关卡")
        else:
            card = catalog_card(s, event)
            if card is None:
                raise RuntimeError(f"活动列表未显示{event}")
            checked, point = card
            if checked:
                ev = log.event("verified", "challenge-event-complete", game.image)
                log.save("event-complete", event_evidence=ev["image"])
                return None
            if log.phase == "checking-event":
                raise RuntimeError("已核对可见关卡，尚未看到活动完成绿勾")
        if not point:
            raise RuntimeError(f"{d.page} 没有可识别的推进按钮")
        log.event("click", d.page, game.image, point=point, selected=log.data.get("selected_stage"))
        game.action(point)
        time.sleep(1.5)
    raise RuntimeError("分组挑战赛菜单未到达可比赛的关卡")


def play(game, log):
    if not log.data.get("event_name"):
        event = log.data["options"].get("event")
        if not event:
            s, _ = navigate(game, log, computer_catalog, {"computer-activities"}, 135,
                            retry_delays={"title-start": 13})
            names = numbered_events(s)
            if len(names) != 1:
                raise RuntimeError("当期编号挑战赛需按活动名称选择，当前看到 " + "、".join(names))
            event = names[0]
        log.save("entering", event_name=event)
    while log.phase not in {"event-complete", "matches-complete"}:
        if log.phase in {"reconnecting", "verifying-stage"}:
            recover_match(game, log)
            continue
        if log.data.get("pending"):
            play_match(game, log)
            continue
        s = select_or_finish(game, log)
        if s is None:
            return
        start_match(game, log, s)


def reached_count(log):
    return (log.data.get("options") or {}).get("goal") == "matches" and len(log.data.get("matches", [])) >= log.data["target"]
