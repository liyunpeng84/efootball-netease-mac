"""Coach Tour navigation, Superstar difficulty, and official activity points."""

import re
import shutil
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

import coach_advance
from coach_tools.individual_instructions import resume_open_menu
import coach_skip
import lobby
from coach_tools.navigation import WAIT, navigate
from modes import ladder

Decision = coach_skip.Decision
TOUR_TITLE = r"^.{2,30}巡回赛$"
HOME_TITLE = (85, 39, 517, 124)
CARD_TITLES = (55, 168, 1115, 230)


def activities(screen):
    return (
        screen.has(r"^对阵电脑$", (335, 40, 540, 105))
        and screen.has(r"^对阵玩家$", (570, 40, 800, 105))
    )


def card_targets(screen, event):
    cards = []
    for word in screen.words:
        x, y = word["x"], word["y"] + word["h"]/2
        text = word["text"]
        if CARD_TITLES[0] <= x <= CARD_TITLES[2] and CARD_TITLES[1] <= y <= CARD_TITLES[3]:
            if re.fullmatch(TOUR_TITLE, text) and (event is None or event == text):
                bounds = (x - 15, 490, min(x+295, 1120), 565)
                control = screen.point(r"^(?:进入|继续)$", bounds)
                # The blue 进入 text is sometimes missed on the dark bar.
                if control or x+136 < 1090:
                    cards.append((text, control or (x+136, 527)))
    return cards


def event_home(screen, event=None):
    if screen.has(r"^使用加成球员$", (370, 231, 753, 316)):
        return Decision("bonus-player-tip", screen.point(r"^确定$", (397, 352, 725, 447)))
    pattern = f"^{re.escape(event)}$" if event else TOUR_TITLE
    if screen.has(pattern, HOME_TITLE):
        intro = screen.point(r"^进入$", (207, 427, 432, 482))
        if intro and screen.has(r"^在巡回赛中", (40, 160, 609, 222)):
            return Decision("open-tour-intro", intro)
        if screen.has(r"前往比赛|活动设置|总活动积分"):
            return Decision("tour-home")
    if activities(screen):
        selected = card_targets(screen, event)
        if len(selected) > 1:
            raise RuntimeError("对阵电脑中有多个巡回赛，请用 --event 指定活动全名")
        if selected:
            return Decision("enter-tour-card", selected[0][1])
        return WAIT
    if lobby.match_lobby(screen):
        return Decision("open-activities", screen.point(r"^比赛活动$", (45, 420, 365, 520)))
    return lobby.identify(screen)


def coach_on(screen):
    if not screen.has(r"^教练模式$", (755, 49, 841, 105)):
        return False
    return coach_advance.color_fraction(
        screen.image, (891, 66, 911, 81),
        lambda r, g, b: g > 95 and g > 1.5*r and g > 1.3*b,
    ) > 0.5


def setup(screen, event=None):
    home = event_home(screen, event)
    if home.page == "tour-home" and not coach_on(screen):
        # During the slide into difficulty the entire header moves left. Only
        # operate a stable switch with a white thumb visibly on the off side.
        thumb_left = coach_advance.color_fraction(screen.image, (895, 70, 900, 78), lambda r,g,b: min(r,g,b)>200)
        thumb_right = coach_advance.color_fraction(screen.image, (917, 70, 923, 78), lambda r,g,b: min(r,g,b)>200)
        if screen.has(r"^教练模式$", (755, 49, 841, 105)) and thumb_left > 0.6 and thumb_right < 0.2:
            return Decision("enable-coach", (909, 74))
        return WAIT
    return home


def difficulty(screen, event=None):
    if screen.has(r"^选择比赛难度$", (55, 49, 385, 132)):
        return Decision("difficulty-selection")
    home = setup(screen, event)
    if home.page == "tour-home":
        if event:
            prove_home(screen, event)
        return Decision("open-difficulty", screen.point(r"^前往比赛$", (73, 150, 277, 211)))
    return home


def total_points(screen):
    # A lone zero on the black scoreboard often disappears in full-window OCR.
    value = screen.value(r"^(\d[\d,]{0,7})$", (408, 165, 575, 213))
    if value:
        return int(value.replace(",", ""))
    crop = ImageOps.invert(screen.image.crop((410, 168, 575, 210)).convert("L")).resize((495, 126))
    work = Image.new("L", (640, 126), 255)
    work.paste(crop, (145, 0))
    font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 64)
    ImageDraw.Draw(work).text((7, 25), "Pts", font=font, fill=0)
    with tempfile.TemporaryDirectory(prefix="tour-points-") as scratch:
        file = Path(scratch) / "field.png"
        work.save(file)
        text = coach_skip.run(coach_skip.TOOLS / "ocr", file)
    match = re.search(r"\bPts\s*([\d,Oo]+)\s*$", text, re.I)
    if match:
        return int(match[1].replace(",", "").upper().replace("O", "0"))
    return None


def prove_home(screen, event=None):
    if setup(screen, event).page != "tour-home" or not coach_on(screen):
        raise RuntimeError("巡回主页尚未确认教练模式")
    value = total_points(screen)
    if value is None:
        raise RuntimeError("读不到官方总活动积分")
    return value


def selected_superstar(screen, point):
    x = round(point[0])
    return coach_advance.color_fraction(
        screen.image, (x-55, 246, x+55, 290), lambda r,g,b: min(r,g,b) >= 232
    ) > 0.8


def superstar(screen, event=None):
    result = difficulty(screen, event)
    if result.page != "difficulty-selection":
        return result
    point = screen.point(r"^超级(?:球星|巨星)$", (40, 181, 1085, 250))
    if not point:
        return WAIT
    if not selected_superstar(screen, point):
        return Decision("select-superstar", point)
    confirm = screen.point(r"^确定[>›〉]?$", (912, 584, 1102, 643))
    if confirm:
        return Decision("superstar-confirmed", confirm)
    return WAIT


def settle_page(screen, event=None):
    if screen.has(r"^获得的活动积分$", (380, 310, 745, 398)):
        # The background scoreboard remains readable while this panel fades in.
        if receipt_points(screen) is not None:
            return Decision("tour-receipt", screen.point(r"^确定$", (400, 443, 715, 540)))
        return WAIT
    if screen.has(r"物品已送到收件箱|物品已发送到收件箱", (320, 200, 804, 500)):
        return Decision("reward-delivered", screen.point(r"^确定$", (360, 350, 759, 570)))
    if setup(screen, event).page == "tour-home":
        return Decision("credited-tour-home")
    return ladder.finish(screen)


def receipt_points(screen):
    for word in screen.words:
        x, y = word["x"] + word["w"]/2, word["y"] + word["h"]/2
        if 450 < x < 680 and 200 < y < 301 and word["h"] > 70:
            if re.fullmatch(r"\d[\d,]{0,6}", word["text"]):
                return int(word["text"].replace(",", ""))
    return None


def goal_reached(data):
    if data["options"]["goal"] == "matches":
        return len(data["matches"]) >= data["target"]
    return data["latest_points"] >= data["target"]


def roster_intro(screen):
    # These five tabs belong to the pre-kickoff player presentation, unlike
    # the editable lineup or the in-match HUD.
    bands = (375, 565, 733, 609)
    return (screen.has(r"中场", bands) and screen.has(r"替补", bands)
            and screen.has(r"门将|后场", bands)
            and not screen.has(coach_advance.HUD_CLOCK, (244, 52, 365, 104)))


def join(game, log):
    event = log.data["settings"]["event"]

    def identify(screen):
        finished = settle_page(screen, event)
        if finished.page in {"tour-receipt", "reward-delivered"}:
            return finished
        decision = ladder.pregame(screen)
        if decision.page != "loading":
            return decision
        pending = log.data["pending"]
        if log.data["options"]["probe_intro"] and not pending.get("intro_probe") and roster_intro(screen):
            probe = log.event("probe", "intro-confirm-key", game.image, key="C")
            log.save(log.phase, pending={**pending, "intro_probe": probe})
            game.action(key=8)  # C is the Confirm key shown on the game's difficulty screen.
        return WAIT

    destinations = ladder.LIVE | ladder.FINAL | {"tour-receipt", "reward-delivered"}
    _, decision = navigate(game, log, identify, destinations, 190)
    return decision.page


def accept_result(game, log, directory, event):
    captured = set()

    def identify(screen):
        decision = settle_page(screen, event)
        if decision.page in ladder.FINAL and decision.page not in captured:
            shutil.copyfile(game.image, directory / f"official-{decision.page}.jpg")
            captured.add(decision.page)
        return decision

    destinations = {"tour-receipt", "reward-delivered", "credited-tour-home"}
    for _ in range(18):
        screen, page = navigate(game, log, identify, destinations, 70)
        pending = log.data["pending"]
        if page.page == "credited-tour-home":
            total = prove_home(screen, event)
            gain = total - pending["before"]
            if "receipt" not in pending or gain <= 0 or pending["earned"] != gain:
                raise RuntimeError(f"巡回官方结算与主页不一致：本场前 {pending['before']}，当前 {total}")
            home = log.event("verified", "tour-total", game.image, total=total, gained=gain)
            match = {**pending, "total": total, "home": home["image"], "settled_at": home["time"]}
            score = ladder.read_final_score(directory)
            if score:
                match["score"] = score
            played = [*log.data["matches"], match]
            log.save("tour-home", pending=None, latest_points=total, matches=played, settled_matches=len(played))
            return
        if not page.point:
            raise RuntimeError(f"{page.page} 的确定按钮未确认")
        if page.page == "tour-receipt" and "receipt" not in pending:
            evidence = log.event("credit", "official-tour-points", game.image)
            log.save("settling", pending={**pending, "receipt": evidence["image"], "earned": receipt_points(screen)})
        log.event("click", page.page, game.image, point=page.point)
        game.action(page.point)
        time.sleep(1.3)
    raise RuntimeError("结算后奖励提示超过处理上限")


def play(game, log):
    if "baseline" not in log.data:
        requested = log.data["options"]["event"]
        screen, _ = navigate(game, log, lambda screen: setup(screen, requested), {"tour-home"}, 110,
                             retry_delays={"title-start": 12})
        title = screen.value(r"^(.{2,30}巡回赛)$", HOME_TITLE)
        baseline = prove_home(screen, title)
        evidence = log.event("verified", "tour-settings", game.image, event_title=title, baseline=baseline)
        log.save("tour-home", baseline=baseline, latest_points=baseline, matches=[], settled_matches=0,
                 settings={"event": title, "coach": True, "difficulty": "超级球星", "coach_evidence": evidence["image"]})

    event = log.data["settings"]["event"]
    while not goal_reached(log.data):
        if not log.data.get("pending"):
            _, decision = navigate(game, log, lambda screen: superstar(screen, event), {"superstar-confirmed"}, 70)
            before = log.data["latest_points"]
            evidence = log.event("intent", "tour-superstar-start", game.image, before=before, point=decision.point)
            log.save("match-requested", pending={"number": len(log.data["matches"])+1, "before": before,
                                                "difficulty_evidence": evidence["image"]})
            game.action(decision.point)
        directory = log.directory / f"match-{log.data['pending']['number']:02d}"
        directory.mkdir(exist_ok=True)
        if log.phase in {"match-requested", "playing"}:
            resume_open_menu(game, directory, log.directory / "STOP_TAPS")
            page = join(game, log)
            if page in ladder.LIVE:
                log.save("playing")
                result = coach_advance.play_one(game, directory, log.directory / "STOP_TAPS")
                log.event("end-taps", result["page"] or result["status"], result=result)
                if result["status"] == "stopped":
                    raise RuntimeError("已停止赛中连点")
                log.save("settling", pending={**log.data["pending"], "in_match": result})
        accept_result(game, log, directory, event)
