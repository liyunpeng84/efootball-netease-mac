"""Ordinary ladder coach mode, from the Match tab to the credited result."""

import re
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageOps

import coach_advance
import lobby
from runtime_paths import TEAM
from coach_skip import Decision, TOOLS, run
from coach_tools.navigation import RIGHT_FOOTER, WAIT, Screen, navigate


NEXT = r"^下一[步歩][>›〉]?$"
GO = r"^前往比赛[>›〉]?$"
FOOTER = (34, 590, 1100, 640)
LIVE = {"match-hud", "half-time", "regulation", "extra-time-half", "extra-time"}
FINAL = coach_advance.FINAL_PAGES


def season_reward_notice(screen):
    heading = r"^天梯赛\(教练模式\)奖励:赛季目标奖励$"
    if not screen.has(heading, (225, 342, 885, 410)):
        return None
    if not screen.has(r"^已达成传奇联赛\d+星[,，]请前往收件箱收取物品[。.]?$", (235, 411, 890, 475)):
        return WAIT
    return Decision("season-reward-notice", screen.point(r"^确定$", (360, 476, 758, 538)))


def home_notice(screen):
    if (screen.has(r"教练模式", (35, 30, 475, 95)) and
            screen.has(r"^今日已经参加了\d+场教练", (239, 246, 876, 318))):
        reminder = r"^今日已经参加了\d+场教练天[梯样様][,，]还可以尝试其余教练模式的玩法哦[。!！]?$"
        if (not screen.has(reminder, (239, 246, 876, 318))
                or screen.has(r"购买|消耗|支付|取消|花费|额外场次|上限|无法参赛", (239, 215, 878, 457))):
            return WAIT
        return Decision("coach-count-notice", screen.point(r"^确定$", (365, 344, 756, 412)))
    return season_reward_notice(screen)


def is_home(screen):
    return (
        screen.has(r"教练模式", (35, 30, 475, 95))
        and screen.has(r"天梯积分|传奇之路|连胜\d/\d", (780, 100, 1095, 575))
        and not screen.has(r"巅峰|本周可参赛场次", (28, 27, 1100, 575))
        and screen.point(GO, RIGHT_FOOTER) is not None
        and home_notice(screen) is None
    )


def home_progress(screen):
    return {
        "stars": number(screen.value(r"^[★☆*x×大]?(\d{1,3})$", (520, 463, 618, 510))),
        "meter": number(screen.value(r"天梯积分(\d{1,3})/100", (790, 500, 1100, 560))),
    }


def number(value):
    return int(value) if value is not None else None


def entry(screen):
    notice = home_notice(screen)
    if notice is not None:
        return notice
    if is_home(screen):
        return Decision("ladder-home", screen.point(GO, RIGHT_FOOTER))
    return ordinary_selector(screen) or lobby.identify(screen)


def ordinary_selector(screen):
    # The trophy opens the four-card picker; only its upper-right card is ordinary coach.
    if lobby.match_lobby(screen):
        return Decision("ladder-trophy", (560, 284))
    manual = screen.point(r"^天梯赛[-一–—]手动$", (65, 165, 465, 280))
    coach = screen.point(r"^天梯赛[-一–—]教练$", (590, 165, 1045, 280))
    if manual and coach:
        return Decision("ordinary-coach-card", coach)
    return None


def active_next(screen):
    if not coach_advance.is_active_button(screen.image, (1040, 614)):
        return None
    # Win32 sometimes renders the blue button before OCR recognizes its white caption.
    # This fallback is used only after the surrounding stadium, kit or lineup page is identified.
    return screen.point(NEXT, RIGHT_FOOTER) or (1040, 614)


def pregame(screen):
    if screen.has(r"^首发阵容$|^替补球员$", (38, 94, 485, 182)) and screen.has(r"^球队阵容$", FOOTER):
        return Decision("confirm-lineup", screen.point(GO, RIGHT_FOOTER) or active_next(screen))
    if screen.has(r"^主场球衣$", FOOTER) and screen.has(r"^客场球衣$", FOOTER):
        return Decision("confirm-kits", active_next(screen))
    if screen.has(r"^设置$", FOOTER) and screen.has(r"^球场$", FOOTER):
        return Decision("confirm-stadium", active_next(screen))
    match = coach_advance.classify(screen.image, screen.words)
    if match.page in LIVE | FINAL:
        return match
    if receipt(screen) is not None:
        return Decision("ladder-receipt")
    return WAIT


def receipt(screen):
    exit_button = screen.point(r"^退出[>›〉]?$", RIGHT_FOOTER)
    delta = screen.value(r"^积分([+\-−]\d+)$", (310, 400, 920, 600))
    if not exit_button or delta is None:
        return None
    bounds = (290, 465, 505, 565)
    meter = screen.value(r"^(\d{1,3})/100$", bounds)
    if meter is None and screen.has(r"/100$", bounds):
        # At normal size Vision can read 86/100 as B6/100. Re-read the pixels.
        field = screen.image.crop((343, 499, 473, 550))
        with tempfile.NamedTemporaryFile(suffix=".png") as enlarged:
            field.resize((field.width * 3, field.height * 3), Image.Resampling.LANCZOS).save(enlarged.name)
            raw = run(TOOLS / "ocr", enlarged.name)
            reading = re.search(r"\t\s*(\d{1,3})\s*/\s*100\s*$", raw)
        meter = reading.group(1) if reading else None
        # A clipped 8 can still read as B. Require the orange bar to agree.
        ambiguous = re.search(r"\t\s*B(\d)\s*/\s*100\s*$", raw)
        if ambiguous and screen.has(r"^B" + ambiguous[1] + r"/100$", bounds):
            pixels = screen.image.crop((369, 504, 748, 505)).getdata()
            filled = sum(r > 205 and g > 95 and b < 80 for r, g, b in pixels)
            candidate = 80 + int(ambiguous[1])
            if round(100 * filled / len(pixels)) == candidate:
                meter = str(candidate)
    if meter is not None:
        return {
            "points": int(delta.replace("−", "-")),
            "meter": int(meter),
            "stars": number(screen.value(r"^[★☆*x×大]?(\d{1,3})$", (515, 445, 625, 503))),
        }
    return None


def finish(screen):
    if receipt(screen) is not None:
        return Decision("ladder-receipt", screen.point(r"^退出[>›〉]?$", RIGHT_FOOTER))
    result = coach_advance.classify(screen.image, screen.words)
    if result.page in FINAL:
        return result
    if screen.has(r"^球员状态$", (30, 30, 790, 260)):
        return Decision("player-status", screen.point(r"^确定[>›〉]?$"))
    return WAIT


def exit_receipt(screen):
    notice = home_notice(screen)
    if notice is not None:
        return notice
    if is_home(screen):
        return Decision("verified-ladder-home")
    if receipt(screen) is not None:
        return finish(screen)
    # Exit can land on Match. Reopen only the selector, never request a new match.
    return ordinary_selector(screen) or WAIT


def start_one(game, log):
    screen, home = navigate(game, log, entry, {"ladder-home"}, 90)
    log.event("intent", "request-one-match", game.image, point=home.point)
    # Persist before sending the only input that can spend a new ladder entry.
    log.save("match-requested", before=home_progress(screen))
    game.action(home.point)


def join_or_resume(game, log):
    return navigate(game, log, pregame, LIVE | FINAL | {"ladder-receipt"}, 150)[1].page


def collect(game, log):
    screen, _ = navigate(game, log, finish, {"ladder-receipt"}, 65)
    event = log.event("credit", "official-result", game.image)
    log.save("settled", settled_matches=1, official={**receipt(screen), "evidence": event["image"]},
             settled_at=event["time"])


def verify_home(game, log):
    credited = log.data["official"]
    before_meter = log.data.get("before", {}).get("meter")
    earned = credited.get("points")

    def identify(screen):
        decision = exit_receipt(screen)
        if decision.page == "verified-ladder-home":
            actual = home_progress(screen)
            if credited.get("stars") is not None and actual["stars"] != credited["stars"]:
                return Decision("waiting-for-credited-home-values")
            if actual["meter"] != credited["meter"]:
                # The left edge of the receipt can clip the first meter digit.
                if (credited.get("stars") is None or before_meter is None or earned is None
                        or actual["meter"] != (before_meter + earned) % 100):
                    return Decision("waiting-for-credited-home-values")
        return decision

    screen, _ = navigate(game, log, identify, {"verified-ladder-home"}, 45)
    after = home_progress(screen)
    if credited["meter"] != after["meter"]:
        credited = {**credited, "receipt_meter_ocr": credited["meter"], "meter": after["meter"],
                    "meter_source": "verified-home-and-points"}
        log.event("verified", "reconciled-ladder-meter", game.image, before=before_meter, official=credited)
    log.save("closing", after=after, official=credited)


def score_text(score):
    if not score:
        return "已结算，比分待核"
    if isinstance(score, str):
        return score
    home, away = score["home"], score["away"]
    goals, pens = score["goals"], score.get("penalties")
    if score.get("our_side") == "away" or (away == TEAM and home != away):
        home, away = away, home
        goals = goals[::-1]
        pens = pens[::-1] if pens else None
    if home == away and score.get("our_side"):
        home = "我方"
    result = f"{home} {goals[0]}–{goals[1]} {away}"
    if pens:
        result += f"（点球 {pens[0]}–{pens[1]}）"
    return result


def player_rating_score(screen):
    if (not screen.has(r"^全场$", (650, 49, 740, 86))
            or not screen.has(r"^球员评[价價]$", (630, 202, 764, 236))):
        return None
    home = screen.value(r"^(.+)$", (291, 173, 659, 207))
    away = screen.value(r"^(.+)$", (719, 173, 1089, 207))
    if not home or not away:
        return None
    penalties = screen.value(r"^(\d{1,2}点球\d{1,2})$", (611, 147, 773, 178))
    green = screen.image.getchannel("G")
    score_field = green.crop((578, 82, 810, 147))
    low, high = score_field.getextrema()
    if high - low < 35:
        return None
    threshold = (low + high) // 2
    if not penalties and sum(green.crop((610, 151, 774, 178)).histogram()[threshold + 1:]) > 40:
        return None
    # The yellow score digits on this card have narrow cuts. Join them before OCR
    # so the two halves of a zero are not read as a one or parentheses.
    mask = score_field.point(lambda v: 255 if v > threshold else 0)
    digits = mask.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.MinFilter(5))
    with tempfile.TemporaryDirectory(prefix="efb-rating-score-") as tmp:
        field = Path(tmp) / "score.png"
        ImageOps.expand(ImageOps.invert(digits), border=12, fill=255).save(field)
        text = run(TOOLS / "ocr", field)
    match = re.search(r"\t\s*(\d{1,2})\s*[-–−]\s*(\d{1,2})\s*$", text)
    if match:
        goals = list(map(int, match.groups()))
        if not penalties or goals[0] == goals[1]:
            return {"home": home, "away": away, "goals": goals,
                    "penalties": list(map(int, penalties.split("点球"))) if penalties else None}
    return None


def plate_goals(readings, top):
    """Read a digit only when its whole OCR box fits on its team's number plate."""
    values = [set(), set()]
    for label, x, y, width, height in readings:
        if not (top + 3 <= y + height / 2 <= top + 41) or not re.fullmatch(r"\d{1,2}", label):
            continue
        for start, side in zip((492, 583), values):
            if start - 2 <= x and x + width <= start + 46:
                side.add(int(label))
    if all(len(side) == 1 for side in values):
        return [next(iter(side)) for side in values]
    return None


def read_final_score(directory):
    """Read the official full-time frame offline. Penalty results supersede regulation."""
    for page in ("penalties-result", "full-time", "stop-frame", "player-rating"):
        pattern = "stop-frame.jpg" if page == "stop-frame" else f"*-{page}.jpg"
        for path in sorted(directory.rglob(pattern)):
            screen = Screen.read(path)
            if not screen.has(r"^全场(?:结束)?$", (485, 160, 635, 200)):
                if page in {"stop-frame", "player-rating"}:
                    score = player_rating_score(screen)
                    if score:
                        return {**score, "evidence": str(path.relative_to(directory))}
                continue
            penalties = screen.value(r"^(\d+点球\d+)$", (470, 140, 650, 169))
            top = 98 if penalties else 124
            home = screen.value(r"^(.+)$", (40, top, 484, top + 38))
            away = screen.value(r"^(.+)$", (634, top, 1085, top + 38))
            if not home or not away:
                continue
            penalty_goals = list(map(int, penalties.split("点球"))) if penalties else None
            goals = plate_goals(((w["text"], w["x"], w["y"], w["w"], w["h"]) for w in screen.words), top)
            if goals is not None:
                return {"home": home, "away": away, "goals": goals,
                        "penalties": penalty_goals, "evidence": str(path.relative_to(directory))}
            # Full-frame OCR sometimes merges the eFootball emblem with a score or drops a zero.
            # Read both number plates together with a plain separator. Keep the original as evidence.
            pair = Image.new("L", (215, 94), 255)
            for x, offset in ((492, 0), (583, 117)):
                tile = screen.image.crop((x, top + 1, x + 44, top + 43)).convert("L")
                tile = tile.point(lambda gray: 255 if gray > 105 else 0)
                pair.paste(tile.resize((98, 94)), (offset, 0))
            ImageDraw.Draw(pair).rectangle((99, 42, 115, 48), fill=0)
            with tempfile.TemporaryDirectory(prefix="efb-score-") as tmp:
                field = Path(tmp) / "score.png"
                pair.save(field)
                raw = run(TOOLS / "ocr", field)
            match = re.search(r"\t\s*(\d{1,2})\s*[-–−]\s*(\d{1,2})\s*$", raw)
            if match:
                return {"home": home, "away": away, "goals": list(map(int, match.groups())),
                        "penalties": penalty_goals, "evidence": str(path.relative_to(directory))}
            # The OCR tool's text output sometimes retains isolated digits
            # that its JSON pass drops. Only accept them inside the score plates.
            readings = []
            for line in run(TOOLS / "ocr", path).splitlines():
                box, separator, label = line.partition("\t")
                if separator and re.fullmatch(r"\d{1,2}", label):
                    readings.append((label, *map(float, box.split())))
            goals = plate_goals(readings, top)
            if goals is not None:
                return {"home": home, "away": away, "goals": goals,
                        "penalties": penalty_goals, "evidence": str(path.relative_to(directory))}
    return None
