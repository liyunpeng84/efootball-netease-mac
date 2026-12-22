"""队套超级联赛道具市场。计算下一件，或从联赛主页进出球队阵容。不会购买。"""
import argparse
import json
import subprocess
import tempfile
import time
from pathlib import Path

import mobile
from runtime_paths import ROOT, exclusive

POSITIONS = ("前场", "中场", "后场")


def next_item(remaining, cap, funds, upgrade_price, boost_price):
    """Use season counters, not the number of receipts available on this Mac."""
    if cap < 0 or funds < 0 or min(upgrade_price, boost_price) <= 0:
        raise ValueError("上限、资金或单价有误")
    if len(remaining) != 3:
        raise ValueError("需要前、中、后场三个升级限购数")
    bought = []
    for counter in remaining:
        left, total = map(int, counter.split("/"))
        if not 0 <= left <= total or total < cap:
            raise ValueError("限购与上限不符，请重新核对升级卡")
        bought.append(total - left)
    index = bought.index(min(bought))
    if bought[index] < cap:
        return POSITIONS[index] + "升级" if funds >= upgrade_price else None
    return "属性加成" if funds >= boost_price else None


def page_point(words, team, size):
    name = "返回" if team else "球队阵容"
    point = mobile.locate(words, name)
    if not point:
        return None
    labels = {mobile.label(w["text"]) for w in words}
    x, y = point[0]/size[0], point[1]/size[1]
    if team:
        if (labels & {"整体实力", "整体实カ"} and not labels & {"推进日程", "前往比赛"}
                and x < .3 and y > .8):
            return point
    elif (mobile.league_page(words) == "联赛主页" and "阵容实力" in labels
          and .35 < x < .65 and .35 < y < .65):
        return point
    return None


def refresh(read, click, size, expected=None):
    # Require two stable observations for each step. Never repeat a sent click.
    for step in ("主页", "阵容", "返回主页"):
        previous = None
        for _ in range(10):
            words = read()
            point = page_point(words, step == "阵容", size)
            if step == "返回主页" and expected is not None and mobile.league_funds(words, size) != expected:
                point = None
            if point and previous and max(abs(a-b) for a,b in zip(point, previous)) <= 6:
                if step == "返回主页":
                    return words
                click(point)
                break
            previous = point
            time.sleep(.3)
        else:
            if step == "返回主页" and expected is not None:
                raise SystemExit(f"未核实返回主页及预期余额 {expected} 万，暂停采购并对账，不要重付")
            raise SystemExit(f"未核实{step}，暂停并重新读屏，不要重复购买")


def refresh_game(full, expected=None):
    game = [mobile.GAME, "--full"] if full else [mobile.GAME]
    size = (1280, 800) if full else (1478, 859)

    def get():
        return subprocess.check_output([*game, "get"], text=True, timeout=5).strip()

    def check():
        if get() != window:
            raise SystemExit("手游窗口已变化，暂停核对")

    def read():
        check()
        mobile.capture(window, frame, size).save(frame, quality=94)
        return json.loads(subprocess.check_output([mobile.OCR, frame, "--json"], timeout=8))

    def click(point):
        check()
        mobile.point_click(game, size, point)

    with exclusive(ROOT/"GAME_CONTROL.lock"), tempfile.TemporaryDirectory() as tmp:
        frame = Path(tmp)/"league.jpg"
        window = get()
        words = refresh(read, click, size, expected)
        check()
        print("已进出球队阵容。核对资金、实力和市场限购后再决定下一件。")
        print(" ".join(w["text"] for w in words if w["y"] < size[1]*.5))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmd = parser.add_subparsers(dest="action", required=True)
    plan = cmd.add_parser("plan", help="只算下一件。金额统一用万为单位")
    plan.add_argument("--remaining", nargs=3, required=True, help="前中后场升级各自的剩余/总数")
    for arg in ("cap", "funds", "upgrade-price", "boost-price"):
        plan.add_argument("--"+arg, type=int, required=True)
    update = cmd.add_parser("refresh", help="已退回队套主页后运行")
    update.add_argument("--full", action="store_true")
    update.add_argument("--payment", type=int, nargs=2, metavar=("BEFORE", "PRICE"),
                        help="买前余额和本件实付（万），返回后核算两帧余额")
    args = parser.parse_args()
    if args.action == "refresh":
        expected = None
        if args.payment:
            before, price = args.payment
            if not 0 < price <= before:
                parser.error("实付金额须为正且不能超过买前余额")
            expected = before - price
        refresh_game(args.full, expected)
        return
    try:
        item = next_item(args.remaining, args.cap, args.funds, args.upgrade_price, args.boost_price)
    except ValueError as exc:
        parser.error(str(exc))
    print(f"下一件建议购买{item} ×1，用后立即刷新" if item else "余额不足，保留资金")


if __name__ == "__main__":
    main()
