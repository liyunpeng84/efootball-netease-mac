"""Ordinary ladder → Legend Road → today's task and its reward."""

import re
import time

from coach_skip import Decision
from coach_tools.navigation import WAIT, Screen, navigate
from modes import ladder, legend_inbox, peak
from run_state import now


BACK = (34, 588, 250, 645)
REFRESH = (1016, 263)


def task_page(screen):
    return screen.has(r"^天梯赛任[务務]$", (55, 73, 318, 123))


def road_page(screen):
    return screen.has(r"^传奇之路", (20, 30, 400, 81)) and screen.has(
        r"端游和手游共享段位奖励|传奇结算奖励", (400, 29, 925, 642))


def open_task(screen):
    if task_page(screen):
        return Decision("ladder-daily-task")
    if road_page(screen):
        # This icon has no text. Verify its white clipboard on the darker header.
        icon = screen.image.crop((957, 42, 977, 66))
        if sum(min(rgb) > 208 for rgb in icon.getdata()) >= 75:
            return Decision("legend-checklist", (967, 53))
        return WAIT
    if ladder.is_home(screen):
        return Decision("legend-road", screen.point(r"传奇之路", (776, 95, 1100, 210)))
    if peak.peak_home(screen):
        return Decision("leave-peak-for-ordinary", screen.point(r"^返回$", BACK))
    return ladder.entry(screen)


def back_to_ladder(screen):
    if task_page(screen):
        return Decision("leave-daily-task", screen.point(r"^返回$", BACK))
    if road_page(screen):
        return Decision("leave-legend-road", screen.point(r"^返回$", BACK))
    return ladder.entry(screen)


def refresh_icon(screen):
    patch = screen.image.crop((996, 243, 1036, 284))
    return sum(b > 145 and g - r > 42 and b - g > 28 for r, g, b in patch.getdata()) >= 100


def read_task(screen):
    if not task_page(screen):
        return None
    status_box = (60, 135, 1066, 550)
    done = screen.has(r"^(?:已领取|已领取奖励|奖励已领取|今日奖励已领取)[。!]?$", status_box)
    claim = screen.point(r"^(?:领取|领取奖励|领取报酬|点击领取)$", status_box)
    complete = screen.has(r"^(?:今日任务已完成|今日任务已全部完成|已完成|任务已完成)[。!]?$", status_box)
    condition = screen.value(r"^(.{2,80})$", (68, 152, 825, 207))
    reward = screen.value(r"^(.{1,52})$", (194, 213, 660, 270))
    amount = screen.value(r"^[xX×✕]([\d,，.万]+)$", (183, 263, 600, 317))
    refresh = refresh_icon(screen) if condition and reward else False
    if claim:
        state = "claimable"
    elif done:
        state = "claimed"
    elif complete:
        state = "complete"
    elif condition and reward and (amount or refresh):
        state = "pending"
    else:
        return None
    return dict(condition=condition, reward=reward, amount=amount, state=state, refresh=refresh)


def reward_popup(screen):
    title = screen.has(r"^(?:获得奖励|领取成功|已领取奖励|任务奖励|获得物品)$", (275, 150, 851, 370))
    if title:
        return screen.point(r"^(?:确定|确认|关闭|继续)[>〉›]?$", (300, 350, 820, 586))
    return None


def refresh_dialog(screen):
    center = (225, 185, 890, 501)
    cancel = screen.point(r"^取消$", (255, 325, 865, 565))
    if not cancel or not screen.has(r"刷新|更换任务", center):
        return None
    paid = screen.has(r"(?:消耗|花费|支付|扣除).*(?:金币|资金|[1-9]\d*)", center)
    confirm = screen.point(r"^(?:免费刷新|确定|确认|刷新)$", (252, 328, 869, 570))
    return ("cancel", cancel) if paid else ("confirm", confirm)


def current_task(game, log):
    """Wait for the card (or a recorded action's dialog) to finish rendering."""
    game.scanner = Screen.read
    end = time.monotonic() + 15
    while time.monotonic() < end:
        screen = game.capture()
        dialog = refresh_dialog(screen) if log.data.get("refresh") in {"requested", "confirmed", "paid-skipped"} else None
        if dialog:
            verb, point = dialog
            if not point:
                raise RuntimeError("任务刷新确认页缺少可识别的按钮")
            log.event("click", f"daily-refresh-{verb}", game.image, point=point)
            log.save(log.phase, refresh="paid-skipped" if verb == "cancel" else "confirmed")
            game.action(point)
        elif (point := reward_popup(screen)) and log.data.get("claim_requested"):
            log.event("click", "acknowledge-daily-reward", game.image, point=point)
            game.action(point)
        elif (card := read_task(screen)) is not None:
            return screen, card
        time.sleep(0.6)
    raise RuntimeError("未能读清天梯赛任务或奖励，保留现场")


def inspect(game, log, *, refresh_if=None, claim=False):
    game.scanner = Screen.read
    first = game.capture()
    prior = log.data.get("task", {})
    if claim and prior.get("state") in {"complete", "claimed", "no-pending-mail"} and legend_inbox.is_inbox(first):
        task = legend_inbox.collect(game, log, prior)
        log.save(log.phase, task=task)
        return task
    in_dialog = (log.data.get("refresh") in {"requested", "confirmed", "paid-skipped"} and refresh_dialog(first)) or (
        log.data.get("claim_requested") and reward_popup(first))
    if in_dialog and ((refresh_dialog(first) and not refresh_if) or (reward_popup(first) and not claim)):
        raise RuntimeError("有待处理的任务弹窗，请先核对原操作")
    if not in_dialog:
        navigate(game, log, open_task, {"ladder-daily-task"}, 105, retry_delays={"title-start": 12}, initial=first)
    screen, card = current_task(game, log)
    log.event("observed", "daily-task-before", game.image, **card)
    if (refresh_if and card["state"] == "pending" and re.search(refresh_if, card["reward"] or "")
            and card["refresh"] and not log.data.get("refresh")):
        log.save(log.phase, refresh="requested", before_refresh=card)
        log.event("click", "refresh-task", game.image, point=REFRESH)
        game.action(REFRESH)
        time.sleep(1)
        screen, card = current_task(game, log)
        if log.data.get("refresh") == "requested":
            log.save(log.phase, refresh="pressed")
    if claim and card["state"] == "claimable":
        point = screen.point(r"^(?:领取|领取奖励|领取报酬|点击领取)$", (60, 135, 1066, 550))
        log.save(log.phase, claim_requested=True)
        log.event("click", "claim-daily-reward", game.image, point=point, **card)
        game.action(point)
        time.sleep(1)
        screen, card = current_task(game, log)
        if card["state"] == "claimable":
            raise RuntimeError("已点领取，尚未看到领取结果")
    frame = log.event("verified", "daily-task-status", game.image, **card)
    prev = log.data.get("task", {})
    task = {**card, "evidence": frame["image"]}
    if card["state"] in {"claimed", "complete"}:
        for key in ("condition", "reward", "amount"):
            task[key] = task[key] or prev.get(key)
    log.save(log.phase, task=task, prechecked_at=log.data.get("prechecked_at") or now())
    if claim and task["state"] == "complete":
        task = legend_inbox.collect(game, log, task)
        log.save(log.phase, task=task)
    return task
