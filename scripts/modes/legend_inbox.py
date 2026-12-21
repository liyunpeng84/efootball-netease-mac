"""Collect the dated random-ladder-task attachment and verify the item receipt."""

import re
import time
from decimal import Decimal, InvalidOperation

import lobby
from coach_skip import Decision, find, normalize
from coach_tools.navigation import WAIT, Screen, navigate


TITLE = r"^天梯赛[随隨][机機]任[务務]奖励$"


def is_inbox(screen):
    return screen.has(r"^收件箱$", (329, 46, 556, 107)) and screen.has(r"^最新消息$", (558, 48, 798, 104))


def item_popup(screen):
    return screen.has(r"^已领取物品$", (371, 292, 753, 376))


def amount(value):
    raw = normalize(value or "").replace(",", "").lstrip("xX×")
    try:
        return Decimal(raw[:-1]) * 10000 if raw.endswith("万") else Decimal(raw)
    except InvalidOperation:
        return None


def attachment(screen, task, bounds):
    title = task.get("reward")
    target = amount(task.get("amount"))
    if not title or target is None:
        return False
    qty = r"([\d,.]+万?)"
    item = normalize(title)
    name = re.escape(item)
    # An agent's receipt joins the separate 签约 category to the item name.
    if item.endswith("经纪人") and item_popup(screen):
        name = rf"(?:签约)?{name}"
    for pattern in (rf"^[xX×]?{qty}{name}$", rf"^{name}[xX×]?{qty}$"):
        if amount(screen.value(pattern, bounds)) == target:
            return True
    return False


def matching_row(screen, task, date):
    if not is_inbox(screen) or item_popup(screen):
        return None
    rows = []
    for x, y in find(screen.words, TITLE, (319, 115, 705, 568)):
        dated = screen.has("^" + re.escape(date.replace("-", "/")) + "$", (735, y - 12, 881, y + 12))
        if dated and attachment(screen, task, (330, y + 8, 720, y + 37)):
            rows.append((x, y))
    if len(rows) > 1:
        raise RuntimeError("同一天有两封相同的天梯任务邮件，需核对附件")
    return rows[0] if rows else None


def scroll_thumb(screen):
    # The inbox's gray scroll thumb is just to the right of the white mail cards.
    ys = []
    for y in range(138, 579):
        rgb = screen.image.getpixel((906, y))
        if 80 <= min(rgb) and max(rgb) < 175 and max(rgb) - min(rgb) < 15:
            ys.append(y)
    if len(ys) >= 5 and ys[-1] - ys[0] + 1 == len(ys):
        return ys[0], ys[-1]
    return None


def locate_mail(game, log, screen, task, date):
    last_top = -1
    while is_inbox(screen) and not item_popup(screen):
        row = matching_row(screen, task, date)
        thumb = scroll_thumb(screen)
        if row or thumb is None or thumb[1] >= 576:
            return screen, row
        if thumb[0] <= last_top:
            raise RuntimeError("收件箱滚动后列表未向下移动")
        last_top = thumb[0]
        log.event("scroll", "daily-inbox-page", game.image)
        game.scroll_down((740, 430))
        time.sleep(0.5)
        screen = game.capture()
    raise RuntimeError("滚动时收件箱页面已变化")


def no_pending_reward(screen, date):
    if not is_inbox(screen) or item_popup(screen):
        return False
    if screen.has(r"收件箱(?:是)?空的|没有(?:可领取的)?物品|暂无(?:可领取的)?(?:奖励|物品)|收件箱中没有", (210, 200, 903, 515)):
        return True
    if scroll_thumb(screen) is not None:
        return False
    # A short list has blank space below its last white mail card. Require a readable
    # sender and date for every visible card before concluding only other mail remains.
    ys = [y for y in range(130, 576) if min(screen.image.getpixel((260, y))) > 246]
    spans = []
    for y in ys:
        if not spans or y > spans[-1][1] + 1:
            spans.append([y, y])
        else:
            spans[-1][1] = y
    cards = [(top, bottom) for top, bottom in spans if bottom - top >= 8]
    if not cards or cards[-1][1] > 520:
        return False
    today = date.replace("-", "/")
    for top, bottom in cards:
        heading = screen.value(r"^(.{2,})$", (325, top + 5, 720, top + 36))
        posted = screen.value(r"^(\d{4}/\d{2}/\d{2})$", (729, top + 4, 883, top + 36))
        if bottom - top < 47 or not heading or not posted or (posted == today and re.fullmatch(TITLE, heading)):
            return False
    return True


def open_inbox(screen):
    if is_inbox(screen):
        return Decision("daily-inbox")
    if screen.has(r"^天梯赛任[务務]$", (55, 73, 318, 123)):
        return Decision("daily-task-home-icon", (1063, 54))
    if lobby.match_lobby(screen):
        return Decision("match-hub-gifts", (1055, 72))
    return lobby.identify(screen)


def return_to_hub(screen):
    if item_popup(screen):
        return WAIT
    if is_inbox(screen):
        return Decision("close-daily-inbox", screen.point(r"(?i)^(?:esc)?关闭$", (945, 40, 1091, 103)))
    if lobby.match_lobby(screen):
        return Decision("match-hub")
    return WAIT


def collect(game, log, task):
    """A completed card and a collected attachment are separate official states."""
    date = log.directory.parent.name.removeprefix("daily_")
    identity = [date, task.get("condition"), task.get("reward"), task.get("amount")]
    saved = log.data.get("mail_receipt", {})
    game.scanner = Screen.read
    screen = game.capture()
    # OCR sometimes omits 的 on the same goal-difference card after a match.
    previous = saved.get("identity")
    if (isinstance(previous, list) and len(previous) == 4
            and previous[0] == identity[0] and previous[2:] == identity[2:]
            and re.fullmatch(r"单场比赛的?净胜球>=[0-9]+", identity[1] or "")
            and (previous[1] or "").replace("比赛的净胜球", "比赛净胜球")
                == identity[1].replace("比赛的净胜球", "比赛净胜球")):
        identity = previous
    if saved.get("identity") == identity and (log.directory / saved["evidence"]).is_file():
        task = {**task, "state": "claimed", "receipt": saved["evidence"]}
        if item_popup(screen):
            if not attachment(screen, task, (278, 373, 852, 433)):
                raise RuntimeError("当前领取回执与任务奖励不一致")
            ok = screen.point(r"^确定$", (355, 430, 771, 513))
            if not ok:
                raise RuntimeError("领取回执尚未显示确定按钮")
            game.action(ok)
        if is_inbox(screen):
            navigate(game, log, return_to_hub, {"match-hub"}, 30)
        return task

    if not item_popup(screen):
        screen, _ = navigate(game, log, open_inbox, {"daily-inbox"}, 50)
        screen, row = locate_mail(game, log, screen, task, date)
        if row is None:
            if no_pending_reward(screen, date):
                frame = log.event("verified", "no-daily-mail", game.image)
                navigate(game, log, return_to_hub, {"match-hub"}, 30)
                return {**task, "state": "no-pending-mail", "mailbox": frame["image"]}
            raise RuntimeError("任务已完成，当前收件箱未读到同日同金额的随机任务邮件")
        # The whole white card is the claim button. Its dated right edge is
        # also visible when a floating system panel covers the title on the left.
        y = row[1]
        date_point = screen.point("^" + re.escape(date.replace("-", "/")) + "$", (735, y - 12, 881, y + 12))
        point = date_point or row
        frame = log.event("intent", "receive-daily-mail", game.image, point=point)
        log.save(log.phase, mail_intent={"identity": identity, "evidence": frame["image"]})
        game.action(point)
    if log.data.get("mail_intent", {}).get("identity") != identity:
        raise RuntimeError("需先核对此领取弹窗所对应的天梯任务邮件")

    def receipt(s):
        if item_popup(s) and attachment(s, task, (278, 373, 852, 433)):
            return Decision("daily-item-receipt", s.point(r"^确定$", (354, 429, 772, 514)))
        return WAIT

    _, decision = navigate(game, log, receipt, {"daily-item-receipt"}, 20)
    if not decision.point:
        raise RuntimeError("物品领取已回执，等待确定按钮")
    evidence = log.event("verified", "daily-mail-collected", game.image)["image"]
    task = {**task, "state": "claimed", "receipt": evidence}
    log.save(log.phase, mail_receipt={"identity": identity, "evidence": evidence}, task=task)
    game.action(decision.point)
    navigate(game, log, return_to_hub, {"match-hub"}, 32)
    return task
