"""Play the current cup run through coach entry and verify the tournament's next round."""

import re
import shutil

import coach_advance
import lobby
from runtime_paths import TEAM
from coach_skip import Decision, green_check
from coach_tools.individual_instructions import resume_open_menu
from coach_tools.navigation import RIGHT_FOOTER, WAIT, navigate
from modes import challenge, ladder, tour


CUP = r"^.{2,30}冠军赛$"
STAGE = (427, 176, 835, 237)
COACH = r"^教练入场[>›〉]?$"


def stage_number(name):
    name = name.replace("決", "决")
    group = re.fullmatch(r"小组赛第?([123])场?", name)
    if group:
        return int(group.group(1))
    return {"16强赛": 4, "1/8决赛": 4, "8强赛": 5, "1/4决赛": 5, "半决赛": 6, "决赛": 7}.get(name)


def next_stage(screen):
    if not (screen.has("决战|決战", (393, 89, 1037, 187)) and screen.has("^下个对手$", (436, 323, 705, 393))):
        return None
    name = screen.value(r"^下场比赛[:：](.+)$", STAGE)
    return name if name and stage_number(name) else None


def result_notice(screen):
    if (screen.has("^冠军$", (395, 331, 722, 413))
            and screen.has(r"^恭喜您[赢贏]得了.{2,30}冠军赛[!！]?$", (245, 410, 875, 484))):
        return Decision("cup-champion", screen.point("^确定$", (370, 475, 755, 542)))
    if screen.has(r"^恭喜[!！]?$", (395, 331, 722, 413)):
        message = (245, 410, 875, 484)
        if (screen.has(r"^您以第\d+名的成绩小组赛出线", message) or
                screen.has(r"^您[赢贏]得了(?:16强赛|8强赛).{0,8}(?:进入|晋级)(?:8强|4强|四强|半[决決]赛)", message) or
                screen.has(r"^您[赢贏]得了半[决決]赛.{0,6}(?:即将争夺冠军奖杯|进入[决決]赛)", message)):
            return Decision("cup-qualified", screen.point("^确定$", (370, 475, 755, 542)))
    if screen.has("^获得的活动积分$", (377, 312, 741, 402)):
        return Decision("cup-points", screen.point(r"^继续$|^确定$", (378, 443, 753, 540)))
    if (screen.has("^小组赛积分榜$", (48, 64, 370, 128)) and screen.has("^胜$", (615, 163, 685, 209))
            and screen.has("^负$", (771, 163, 850, 209))):
        return Decision("cup-group-table", screen.point(ladder.NEXT, RIGHT_FOOTER))
    return challenge.notice(screen)


def final_standing(screen):
    if not (screen.has("^冠亚军争夺赛$", (69, 196, 335, 265)) and
            screen.has(r"^\d{1,2}[:：]\d{1,2}$", (478, 282, 646, 349))):
        return None
    for team, medal in [((177, 266, 408, 334), (408, 311, 494, 363)),
                        ((717, 266, 1035, 334), (633, 311, 715, 363))]:
        if screen.has("^" + re.escape(TEAM) + "$", team):
            return screen.value(r"^(冠军|亚军)$", medal)
    return None


def entry(screen, event):
    notice = result_notice(screen)
    if notice:
        return notice
    pattern = "^" + re.escape(event) + "$" if event else CUP
    if next_stage(screen):
        return Decision("cup-detail", screen.point(COACH, RIGHT_FOOTER))
    if (screen.has("^P?冠军杯$", (39, 28, 202, 98)) and screen.has(pattern, (153, 30, 739, 102))
            and screen.has("^小组赛1$", (85, 106, 230, 173))):
        if final_standing(screen):
            return Decision("cup-final-board")
        return Decision("cup-schedule", screen.point(ladder.NEXT, RIGHT_FOOTER))
    if tour.activities(screen):
        # The selected VS Computer tab is white. A title may remain visible during the slide.
        if min(screen.image.getpixel((364, 78))) < 200:
            return WAIT
        titles = [w for w in screen.words if 168 <= w["y"] + w["h"]/2 <= 230 and re.fullmatch(pattern, w["text"])]
        if len(titles) != 1:
            return WAIT
        card_x = round(titles[0]["x"]) - 23
        if not (0 <= card_x <= 807):
            return WAIT
        if green_check(screen.image, (card_x+280, 133, card_x+316, 169), 90):
            return Decision("cup-card-complete")
        button = screen.point(r"^(继续|进入)$", (card_x+12, 498, card_x+305, 552))
        if not button:
            # Blue 继续 on the dark button can disappear from full-screen OCR.
            blue = coach_advance.color_fraction(screen.image, (card_x+132, 518, card_x+180, 536),
                                                lambda r, g, b: b > 95 and b > 2*r and b > 1.2*g)
            button = (card_x+156, 528) if blue > .024 else None
        return Decision("cup-card", button)
    if lobby.match_lobby(screen):
        return Decision("open-activities", screen.point("^比赛活动$", (45, 420, 365, 520)))
    return lobby.identify(screen)


def start(game, log, screen, button):
    name = next_stage(screen)
    played = log.data.get("matches", [])
    if not name or not button or (played and stage_number(name) != stage_number(played[-1]["stage"]) + 1):
        raise RuntimeError("冠军赛当前轮次或教练入场未核实")
    index = len(played) + 1
    folder = f"match-{index:02d}"
    (log.directory / folder).mkdir(exist_ok=True)
    evidence = log.event("intent", "cup-coach-entry", game.image, stage=name, point=button)
    log.save("match-requested", pending={"index": index, "stage": name, "dir": folder, "evidence": evidence["image"]})
    game.action(button)


def tournament_page(screen, event):
    if next_stage(screen):
        return Decision("cup-detail")
    decision = entry(screen, event)
    if decision.page in {"cup-schedule", "cup-card-complete", "cup-final-board"}:
        return decision
    return None


def round_results(screen, stage):
    heading = screen.value(r"^(.+)$", (48, 64, 283, 128))
    if not heading or stage_number(heading) != stage_number(stage):
        return None
    if (screen.has(r"^\d{4}-\d{2}-\d{2}\d{2}:\d{2}:\d{2}$", (395, 156, 724, 545))
            and screen.has(r"^\d{1,2}[:：]\d{1,2}$", (477, 191, 650, 555))):
        return Decision("cup-round-results", screen.point(ladder.NEXT, RIGHT_FOOTER))
    return None


def knockout_outcome(stage, score):
    number = stage_number(stage)
    if not number or number < 4 or not score:
        return None
    side = score.get("our_side")
    if not side:
        ours = [key for key in ("home", "away") if score.get(key) == TEAM]
        if len(ours) != 1:
            return None
        side = ours[0]
    goals = score["goals"]
    if goals[0] == goals[1]:
        goals = score.get("penalties")
    if not goals or goals[0] == goals[1]:
        return None
    won = goals[0] > goals[1] if side == "home" else goals[1] > goals[0]
    if not won:
        return "亚军" if number == 7 else "淘汰"
    return "冠军" if number == 7 else None


def play_pending(game, log):
    pending = log.data["pending"]
    directory = log.directory / pending["dir"]
    stop = log.directory / "STOP_TAPS"
    event = log.data.get("event")
    score = None

    def identify(screen, classify):
        nonlocal score
        decision = (result_notice(screen) or round_results(screen, pending["stage"])
                    or tournament_page(screen, event) or classify(screen))
        if decision.page == "cup-champion" and not (directory / "champion.jpg").exists():
            shutil.copyfile(game.image, directory / "champion.jpg")
        if decision.page == "cup-round-results" and not (directory / "round-results.jpg").exists():
            shutil.copyfile(game.image, directory / "round-results.jpg")
        if (stage_number(pending["stage"]) >= 4 and decision.page in {"cup-schedule", "cup-detail", "cup-card-complete", "cup-final-board"}
                and (directory / "round-results.jpg").is_file()):
            # A completed knockout must never enter a fresh tournament from its schedule.
            score = score or ladder.read_final_score(directory)
            if knockout_outcome(pending["stage"], score):
                return Decision("cup-finished")
        if decision.page == "cup-detail" and next_stage(screen) == pending["stage"] and log.phase == "match-requested":
            return WAIT
        if decision.page in ladder.FINAL:
            path = directory / f"official-{decision.page}.jpg"
            if not path.exists():
                shutil.copyfile(game.image, path)
        return decision

    destinations = {"cup-detail", "cup-card-complete", "cup-finished", "cup-final-board"}
    if log.phase in {"match-requested", "playing"}:
        resume_open_menu(game, directory, stop)
        while True:
            _, decision = navigate(game, log, lambda s: identify(s, ladder.pregame),
                                   ladder.LIVE | ladder.FINAL | destinations, 200)
            if decision.page not in ladder.LIVE:
                break
            log.save("playing")
            result = coach_advance.play_one(game, directory, stop, seconds=coach_advance.DEFAULT_SECONDS)
            log.save("playing", pending={**pending, "match": result})
            if result["status"] == "stopped" or stop.exists():
                raise RuntimeError("本轮定点连点已停止")
            if result["status"] != "time-limit":
                break
        log.save("settling")
    screen, page = navigate(game, log, lambda s: identify(s, ladder.finish), destinations, 80)
    following = next_stage(screen)
    if page.page == "cup-detail" and stage_number(following) != stage_number(pending["stage"]) + 1:
        raise RuntimeError("回到冠军赛详情后未见晋级到下一轮，需核对本场结算")
    proof = log.event("verified", "cup-stage-settled", game.image, stage=pending["stage"], following=following)
    score = score or ladder.read_final_score(directory)
    match = {**log.data["pending"], "score": score, "official": proof["image"]}
    matches = [*log.data.get("matches", []), match]
    log.save("cup-home", pending=None, matches=matches, settled_matches=len(matches),
             tournament_complete=page.page in {"cup-card-complete", "cup-finished", "cup-final-board"},
             outcome=final_standing(screen) or knockout_outcome(pending["stage"], score))
    print(pending["stage"], ladder.score_text(score), flush=True)


def play(game, log):
    while True:
        if log.data.get("pending"):
            play_pending(game, log)
        if log.data.get("tournament_complete") or log.data.get("settled_matches", 0) == log.data["target"]:
            return
        screen, page = navigate(game, log, lambda s: entry(s, log.data.get("event")),
                                {"cup-detail", "cup-card-complete", "cup-final-board"}, 150, retry_delays={"title-start": 12})
        if page.page in {"cup-card-complete", "cup-final-board"}:
            log.save("cup-home", tournament_complete=True, outcome=final_standing(screen))
            return
        start(game, log, screen, page.point)
