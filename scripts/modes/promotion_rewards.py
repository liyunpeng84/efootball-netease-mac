"""Select promotion rewards by total and save a readable review of player ratings."""

import re
import shutil
import time

from PIL import Image, ImageChops

import coach_advance
from coach_tools.navigation import Screen
from modes import promotion


CENTERS = (249, 560, 872)


def heading(s):
    return s.value(r"^(阵容奖励|超级球员|增幅道具|增能教练|特殊奖励)$", (31, 47, 416, 138))


def names(s, kind):
    rows = (365, 415) if kind == "超级球员" else (173, 223)
    return [s.value(r"^(.+)$", (x - 120, rows[0], x + 120, rows[1])) or f"第{i+1}项"
            for i, x in enumerate(CENTERS)]


def rating_review(native_path, output, kind):
    if kind not in {"超级球员", "阵容奖励"}:
        return
    cols = (191, 502, 814) if kind == "超级球员" else (132, 266, 443, 577, 755, 888)
    y = 254 if kind == "超级球员" else 265
    with Image.open(native_path) as src:
        img = src.convert("RGB")
    scale = img.width / 1120
    sheet = Image.new("RGB", (140 * len(cols), 180), "#222222")
    for i, x in enumerate(cols):
        box = tuple(round(v * scale) for v in (x, y, x + 36, y + 23))
        tile = img.crop(box).resize((133, 80), Image.Resampling.NEAREST)
        red, green, blue = tile.split()
        white = ImageChops.darker(ImageChops.darker(red, green), blue).point(lambda v: 255 if v > 237 else 0)
        sheet.paste(tile, (140 * i, 0))
        sheet.paste(white, (140 * i, 96))
    sheet.save(output)


def reviewed_cards(game, log, s, kind, ratings):
    pending = log.data["pending"]
    labels = names(s, kind)
    previous = log.data.get("reward_review") or {}
    same_page = (previous.get("stage"), previous.get("kind"), previous.get("names")) == (pending["stage"], kind, labels)
    if ratings and same_page:
        required = {"阵容奖励": 2, "超级球员": 1}.get(kind)
        groups = ratings.split(",")
        if len(groups) != 3 or any(not re.fullmatch(r"\d{1,3}(?:\+\d{1,3})*", g) for g in groups):
            raise ValueError("按从左到右填写三组选项，例如 81+82,80+81,83+82")
        values = [[int(v) for v in group.split("+")] for group in groups]
        if required and any(len(group) != required for group in values):
            raise ValueError("每组选项的评分数量与当前画面不符")
        return [dict(name=name, values=v) for name, v in zip(labels, values)]
    evidence = log.event("review", "promotion-options", game.image, stage=pending["stage"], category=kind)
    directory = log.directory / pending["dir"]
    native = directory / (evidence["image"][:-4] + "-native.png")
    shutil.copyfile(game.image.with_name("game.png"), native)
    crop = native.with_name(native.stem + "-ratings.png")
    rating_review(native, crop, kind)
    log.save(log.phase, reward_review=dict(stage=pending["stage"], kind=kind, names=labels, evidence=evidence["image"]))
    raise RuntimeError(f"待核对{kind}三组选项。{crop if crop.exists() else native}")


def selected(s, index):
    x = CENTERS[index]
    return (s.has("已选", (x - 123, 443, x + 123, 516))
            or coach_advance.color_fraction(s.image, (x - 106, 182, x - 61, 225),
                                            lambda r, g, b: b > 90 and b > 1.9 * max(r, g)) > 0.3)


def choose(game, log, s, kind, cards, tie=None):
    totals = [sum(c["values"]) for c in cards]
    best = [i for i, v in enumerate(totals) if v == max(totals)]
    index = best[0] if tie is None else tie - 1
    if index not in best:
        raise ValueError("指定选项不在最高总和之列")
    if not selected(s, index):
        proof = log.event("decision", "promotion-highest-total", game.image, category=kind,
                          cards=cards, totals=totals, selected=cards[index]["name"], index=index)
        # The lower band also selects a player bundle and avoids the header and magnifiers.
        bundle = kind == "阵容奖励" and cards[index]["name"].endswith("捆绑包")
        game.action((CENTERS[index], 465 if bundle else 200))
        time.sleep(0.8)
        s = game.capture()
    else:
        proof = log.event("verified", "promotion-already-selected", game.image, index=index)
    point = s.point(r"^下一[步歩][>›〉]?$", (905, 578, 1101, 644))
    if not selected(s, index) or not point or not coach_advance.is_active_button(s.image, point):
        raise RuntimeError("最高分奖励的选中标记或下一步尚未就绪")
    pick = dict(category=kind, candidates=cards, totals=totals, index=index, name=cards[index]["name"],
                values=cards[index]["values"], decision=proof["image"])
    proof = log.event("select", "promotion-selected-option", game.image, **pick)
    pick["image"] = proof["image"]
    pending = log.data["pending"]
    log.save(log.phase, pending={**pending, "selection_in_progress": pick}, reward_review=None)
    game.action(point)
    time.sleep(1.7)


def advance(game, log, ratings=None, tie=None):
    game.scanner = Screen.read
    deadline = time.monotonic() + 105
    while time.monotonic() < deadline:
        s = game.capture()
        kind = heading(s)
        pending = log.data["pending"]
        sent = pending.get("selection_in_progress")
        popup = promotion.claim_notice(s)
        if sent:
            if kind == sent["category"] and selected(s, sent["index"]):
                time.sleep(0.7)
                continue
            if not kind and not popup and not promotion.home(s):
                time.sleep(0.6)
                continue
            log.save(log.phase, pending={**pending, "selection_in_progress": None,
                                         "selections": [*pending.get("selections", []), sent]})
        if popup and popup.point:
            log.event("click", popup.page, game.image, point=popup.point)
            game.action(popup.point)
            time.sleep(1.3)
            continue
        if promotion.finish_rewards(game, log, s):
            return
        if not kind:
            if s.has("强制登录|^未登录$|确认支付|确认放弃|重新挑战"):
                raise RuntimeError("需要核对晋级活动状态")
            time.sleep(0.6)
            continue
        if log.data["options"]["reward"] == "manual":
            log.event("review", "promotion-options", game.image, category=kind)
            raise RuntimeError(f"请手动选择{kind}并前往下一页，再续跑原轮次")
        cards = promotion.item_cards(s) if kind == "增幅道具" else None
        if cards:
            choose(game, log, s, kind, cards)
        else:
            cards = reviewed_cards(game, log, s, kind, ratings)
            choose(game, log, s, kind, cards, tie)
            ratings, tie = None, None
    raise RuntimeError("等待奖励或下一关主页超时，需要核对当前画面")
