"""Play the current promotion stage and leave its reward choices on screen."""

import re
import shutil
import tempfile
import time
from pathlib import Path

import coach_advance
from coach_tools.individual_instructions import resume_open_menu
from PIL import ImageOps
from coach_skip import Decision, TOOLS, run
from coach_tools.navigation import Screen, WAIT, navigate
from modes import ladder


BELOW_TOP = {"新手", "入门", "初学者", "业余", "标准", "职业"}
TOP_OR_HIGHER = {"顶尖球员", "超级球星", "超级巨星", "传奇"}
GO = (883, 577, 1091, 644)


def stage_number(s):
    # The pink tab moves horizontally as new stages are unlocked.
    row = s.image.crop((458, 95, 1091, 96))
    pink = [458 + x for x, (r, g, b) in enumerate(row.getdata()) if r > 130 and r > 1.8 * g and b > 1.3 * g]
    tab = None
    if pink and 72 <= pink[-1] - pink[0] <= 109:
        tab = s.value(r"^0?(\d{1,2})$", (pink[0] + 1, 88, pink[0] + 32, 126))
    number = s.value(r"^0?(\d{1,2})$", (885, 236, 1008, 322))
    if tab and number and int(tab) != int(number):
        return None
    if tab or number:
        return int(tab or number)
    # The oversized pale numeral is sometimes transcribed as a Chinese character.
    # Isolate its gray ink against the white stage banner and read the two digits together.
    tile = s.image.crop((814, 194, 1070, 356)).convert("L").point(lambda v: 0 if 205 < v < 239 else 255)
    tile = ImageOps.expand(tile, border=10, fill=255).resize((tile.width * 3, tile.height * 3))
    with tempfile.TemporaryDirectory(prefix="promotion-number-") as tmp:
        field = Path(tmp) / "number.png"
        tile.save(field)
        values = [x.split("\t")[-1].strip() for x in run(TOOLS / "ocr", field).splitlines()]
    return int(values[0]) if len(values) == 1 and re.fullmatch(r"\d{1,2}", values[0]) else None


def cup_home(s):
    """Five-stage 晋级挑战 shows the current ring, not a difficulty label."""
    if not (s.has("^晋级挑战$", (485, 113, 718, 179))
            and s.has("^阵容管理$", (342, 576, 706, 643))
            and s.has("^球队实力$", (98, 100, 251, 152))):
        return None
    count = s.value(r"累计领取(\d+/\d+)次", (801, 484, 1087, 541))
    retry = s.value(r"重试次数(\d+/\d+)", (490, 479, 701, 547))
    opponent = s.value(r"^(.+)$", (675, 302, 922, 373))
    strength = s.value(r"^(\d{3,5})$", (103, 143, 239, 188))
    yellow = lambda r, g, b: min(r, g) > 155 and b < 110
    # Completed stages can also have yellow centres. Only the current one has an outer ring.
    stages = [i for i, x in enumerate((527, 630, 732, 835, 938), 1)
              if all(coach_advance.color_fraction(s.image, (x+dx-2, 209, x+dx+3, 227), yellow) > .24
                     for dx in (-26, 26))]
    if len(stages) != 1 or not (opponent and count and retry):
        return None
    return dict(stage=stages[0], opponent=opponent, difficulty=None, counter=count,
                strength=strength, retry=retry, layout="cup")


def home(s):
    if s.has("^晋级挑战$", (485, 113, 718, 179)):
        return cup_home(s)
    if not (s.has("^球队实力$", (102, 96, 241, 153)) and s.has("^阵容管理$", (339, 577, 741, 642))
            and s.has("通关随机奖励累计领取", (565, 519, 1006, 582))):
        return None
    level = s.value(r"^(.+)$", (544, 276, 738, 318))
    opponent = s.value(r"^(.+)$", (573, 215, 844, 277))
    stage = stage_number(s)
    count = s.value(r"累计领取(\d+/\d+)次", (565, 519, 1006, 582))
    strength = s.value(r"^(\d{3,5})$", (107, 129, 243, 174))
    if not (level and opponent and stage and count):
        return None
    level = level.translate(str.maketrans("頂業標員傳", "顶业标员传"))
    return dict(stage=int(stage), opponent=opponent, difficulty=level, counter=count, strength=strength)


def coach_selected(s):
    coach = min(s.image.getpixel((821, 47)))
    manual = min(s.image.getpixel((774, 48)))
    if coach > 215 and manual < 173:
        return True
    if manual > 215 and coach < 173:
        return False
    raise RuntimeError("教练和手动图标尚未显示明确的选中状态")


def request_stage(game, log):
    game.scanner = Screen.read
    screen = game.capture()
    before = home(screen)
    if not before:
        raise RuntimeError("需要核对当前关卡、对手、难度和累计奖励")
    if log.data["options"].get("until_before") and before["difficulty"] in TOP_OR_HIGHER:
        proof = log.event("verified", "promotion-difficulty-limit", game.image, **before)
        log.save("limit-reached", boundary={**before, "evidence": proof["image"]})
        return False
    if before.get("layout") == "cup":
        if log.data["options"].get("until_before"):
            raise RuntimeError("五关晋级挑战没有标明难度，不能按难度上限开赛")
    elif before["difficulty"] not in BELOW_TOP | TOP_OR_HIGHER:
        raise RuntimeError(f"需要核对难度「{before['difficulty']}」")
    if not coach_selected(screen):
        log.event("select", "enable-promotion-coach", game.image)
        game.action((821, 53))
        time.sleep(0.7)
        screen = game.capture()
    if before != home(screen) or not coach_selected(screen):
        raise RuntimeError("当前关卡尚未核实为教练模式")
    point = screen.point(r"^前往比赛[>›〉]?$", GO)
    if not point or not coach_advance.is_active_button(screen.image, (1041, 613)):
        raise RuntimeError("本关没有显示前往比赛")
    proof = log.event("intent", "promotion-coach-kick", game.image, **before)
    path = f"stage-{before['stage']:02d}-{log.sequence:03d}"
    log.save("match-requested", pending={**before, "dir": path, "coach": True, "evidence": proof["image"]})
    game.action(point)
    return True


def cup_clear_notice(s):
    return s.has(r"^你已通关晋级挑战全部关卡[!！]?$", (302, 381, 804, 470))


def reward_page(s):
    if cup_clear_notice(s):
        return True
    return s.has(r"^阵容奖励$|^增幅道具$|^增能教练$|^特殊奖励$|^超级球员$|^特殊能力$|^通关奖励$",
                 (30, 49, 459, 130)) or s.has(r"选择一个.{0,16}(?:奖励|道具|教练|球员)", (233, 511, 889, 578))


def play_to_rewards(game, log):
    if log.phase == "stage-home" and not request_stage(game, log):
        return
    pending = log.data["pending"]
    directory = log.directory / pending["dir"]
    directory.mkdir(exist_ok=True)

    def identify(s, match_page):
        if s.has("^未登录$|强制登录"):
            return Decision("promotion-offline")
        if reward_page(s):
            return Decision("promotion-rewards")
        current = home(s)
        if current:
            if log.phase == "match-requested" and current["stage"] == pending["stage"]:
                return WAIT
            return Decision("promotion-home")
        decision = match_page(s)
        if decision.page in ladder.FINAL:
            dest = directory / f"official-{decision.page}.jpg"
            if not dest.exists():
                shutil.copyfile(game.image, dest)
        return decision

    post = {"promotion-rewards", "promotion-offline", "promotion-home"}
    if log.phase in {"match-requested", "playing"}:
        resume_open_menu(game, directory, directory / "STOP_TAPS")
        while True:
            _, d = navigate(game, log, lambda s: identify(s, ladder.pregame), ladder.LIVE | ladder.FINAL | post, 260)
            if d.page == "promotion-offline":
                raise RuntimeError("实况已离线，先回原活动核对场次")
            if d.page not in ladder.LIVE:
                break
            log.save("playing")
            value = coach_advance.play_one(game, directory, directory / "STOP_TAPS",
                                           seconds=coach_advance.DEFAULT_SECONDS)
            pending = {**pending, "advance": value}
            log.save("playing", pending=pending)
            if value["status"] == "stopped":
                raise RuntimeError("本场连点已停止")
            if value["status"] != "time-limit":
                break
        log.save("settling")
    if log.phase == "settling":
        _, d = navigate(game, log, lambda s: identify(s, ladder.finish), post, 80)
        if d.page == "promotion-offline":
            raise RuntimeError("实况已离线，先回原活动核对场次")
        score = ladder.read_final_score(directory)
        if not score:
            raise RuntimeError("尚无本场终场比分，需核对官方记录")
        proof = log.event("official", "promotion-settled", game.image, stage=pending["stage"], score=score)
        log.save("rewards", pending={**pending, "score": score, "settlement": proof["image"]})
        print(ladder.score_text(score), flush=True)


def item_cards(s):
    """Read every signed effect in its own column and match it to an ability name."""
    if not s.has("^增幅道具$", (37, 55, 367, 133)) or not s.has("选择一个增幅道具", (291, 516, 830, 585)):
        return None
    cards = []
    for left in (110, 422, 733):
        right = left + 292
        title = s.value(r"^(.+)$", (left + 83, 170, right - 10, 219))
        if not title or not s.has("^能力加成$", (left + 7, 252, left + 125, 290)):
            return None
        labels, values = [], []
        for word in s.words:
            x, y = word["x"] + word["w"] / 2, word["y"] + word["h"] / 2
            if not 294 < y < 505:
                continue
            if left + 4 < x < right - 70 and re.search(r"[\u4e00-\u9fff]", word["text"]) and word["text"] != "已选":
                labels.append((y, word["text"]))
            elif right - 62 < x < right - 4:
                value = word["text"].replace("−", "-").replace("＋", "+")
                if re.fullmatch(r"[+-]\d+", value):
                    values.append((y, int(value)))
        labels.sort()
        values.sort()
        if not labels or len(labels) != len(values) or any(abs(a[0] - v[0]) > 9 for a, v in zip(labels, values)):
            return None
        cards.append(dict(name=title, values=[v for _, v in values], effects=[name for _, name in labels]))
    return cards


def claim_notice(s):
    if cup_clear_notice(s):
        return Decision("promotion-cup-cleared", s.point("^确认$", (368, 476, 751, 553)))
    if s.has("^奖励已发放至收件[箱簯]$", (254, 295, 889, 387)):
        return Decision("promotion-mail", s.point("^确认$|^确定$", (356, 426, 763, 558)))
    if s.has("新球员加入", (315, 44, 806, 127)) and s.has("加入你的挑战阵容"):
        return Decision("promotion-new-players", s.point("^确定$", (376, 533, 781, 609)))
    if s.has("等级未达上限球员提升", (320, 266, 841, 399)) and s.has("点击任意区域关闭"):
        return Decision("promotion-level-up", (556, 352))
    return None


def finish_rewards(game, log, s):
    """Only advance the ledger when the next stage and the official counter agree."""
    after = home(s)
    if not after or not coach_advance.is_active_button(s.image, (1041, 613)):
        return False
    pending = log.data["pending"]
    cleared = (pending.get("layout") == after.get("layout") == "cup"
               and pending["stage"] == after["stage"] == 5
               and pending["opponent"] == after["opponent"]
               and s.has("挑战成功", (881, 376, 1065, 469))
               and s.has(r"^再次挑战[>›〉]?$", GO))
    if not cleared and not s.point(r"^前往比赛[>›〉]?$", GO):
        return False
    if not cleared and after["stage"] != pending["stage"] + 1:
        raise RuntimeError("赛后进度未到下一关，需核对本场赛果")
    got, cap = map(int, after["counter"].split("/"))
    old, old_cap = map(int, pending["counter"].split("/"))
    if cap != old_cap or got != min(old + 1, cap):
        raise RuntimeError("活动奖励计数与已结算场次不吻合")
    proof = log.event("credit", "promotion-cup-complete" if cleared else "promotion-stage-advanced", game.image, **after)
    match = {**pending, "after": after, "official": proof["image"]}
    rows = [*log.data.get("matches", []), match]
    log.save("cup-complete" if cleared else "stage-home", pending=None, matches=rows, settled_matches=len(rows))
    return True


def enter(s):
    from modes import challenge, tour

    if home(s):
        return Decision("promotion-home")
    if tour.activities(s):
        computer = challenge.computer_catalog(s)
        if computer.page != "computer-activities":
            return computer
        names = [w for w in s.words if re.search(r"晋级之路$|晋级挑战$", w["text"])
                 and 170 < w["y"] + w["h"] / 2 < 228]
        if len(names) == 1:
            x = int(names[0]["x"])
            point = s.point(r"^参赛中$|^继续$", (x - 20, 491, min(1090, x + 296), 556))
            if point:
                return Decision("enter-promotion", point)
        raise RuntimeError("当前列表未找到唯一已参赛的晋级之路")
    return challenge.computer_catalog(s)


def play(game, log, *, ratings=None, tie=None):
    from modes import promotion_rewards

    if ratings and (log.phase != "rewards" or not log.data.get("reward_review")):
        raise ValueError("评分只适用于本轮当前待核对的奖励页")
    if log.phase == "entering":
        navigate(game, log, enter, {"promotion-home"}, 170, retry_delays={"title-start": 14})
        log.save("stage-home")
    while log.phase not in {"limit-reached", "matches-complete"}:
        numbered_goal = log.data["options"].get("goal") == "matches"
        if log.phase == "cup-complete":
            if numbered_goal and log.data.get("settled_matches", 0) >= log.data["target"]:
                log.save("matches-complete")
                return
            raise RuntimeError("五关已通关，先核对累计奖励和免费再次挑战入口")
        if log.phase == "stage-home" and numbered_goal and log.data.get("settled_matches", 0) >= log.data["target"]:
            log.save("matches-complete")
            return
        if log.phase in {"stage-home", "match-requested", "playing", "settling"}:
            play_to_rewards(game, log)
        elif log.phase == "rewards":
            promotion_rewards.advance(game, log, ratings, tie)
            ratings, tie = None, None
        else:
            raise RuntimeError("晋级轮次状态需要核对：" + log.phase)
