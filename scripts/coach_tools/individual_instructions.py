"""Apply and verify the two defensive instructions inside one live coach match."""

import argparse
from runtime_paths import run_path
import copy
import fcntl
import json
import re
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

from coach_skip import GameWindow, ROOT, select_helpers
from coach_tools import pc_defense
from coach_tools.navigation import Screen
from run_state import RunState


MAN, TIGHT = "盯人", "紧逼防守"
KINDS = (MAN, TIGHT)
TITLE = r"^(?:个别|个人)(?:指示|指令)$"
TEAM = r"^(?:W)?球队[阵降]容$"
BACK = r"^(?:(?i:Esc))?返回(?:比赛)?[>〉›]?$"
SLOT = re.compile(r"^(进攻|防守)(?:指示|指令)?([12一二①②])$")
FOLDS = str.maketrans("個別緊盯隊員選擇鋒衛對陣術進練", "个别紧盯队员选择锋卫对阵术进练")
LABELS = {MAN: {"盯人", "人盯人", "人盯人防守", "盯人防守"}, TIGHT: {"紧逼防守", "紧密盯防"}}
POSITION = re.compile(r"^(中后卫|中卫|左后卫|右后卫|边后卫|中锋|影锋|左边锋|右边锋|边锋|前腰|前锋|左前卫|右前卫|中前卫|CB|LB|RB|CF|SS|LWF|RWF|AMF|LMF|RMF|CMF)(?:[-:：·|]?(.*))?$", re.I)
CB, FB = {"CB", "中后卫", "中卫"}, {"LB", "RB", "左后卫", "右后卫", "边后卫"}
CF, WIDE = {"CF", "中锋", "前锋"}, {"LWF", "RWF", "左边锋", "右边锋", "边锋"}
ICON_MAP = ROOT / "evidence/individual-instructions"


def words(screen):
    return [(w["text"].translate(FOLDS), (w["x"] + w["w"] / 2, w["y"] + w["h"] / 2))
            for w in screen.words]


def slot_rows(screen):
    """Read assigned values in the overview, isolated from the adjacent slots."""
    if not screen.has(TITLE):
        return {}
    labels = words(screen)
    slots = [(m[1] + ("1" if m[2] in "1一①" else "2"), x, y)
             for text, (x, y) in labels if (m := SLOT.fullmatch(text))]
    if sorted(name for name, _, _ in slots if name.startswith("防守")) != ["防守1", "防守2"]:
        return {}
    result = {}
    for name, x, y in slots:
        if not name.startswith("防守"):
            continue
        peers = [xx for _, xx, yy in slots if abs(y - yy) < 24 and abs(xx - x) > 48]
        left = max(((xx + x)/2 for xx in peers if xx < x), default=0)
        right = min(((xx + x)/2 for xx in peers if xx > x), default=1120)
        bottom = min((yy - 14 for _, xx, yy in slots if yy > y + 26 and left < xx < right),
                     default=min(590, y + 122))
        values = [t for t, (u, v) in labels if left < u < right and y - 14 <= v < bottom]
        kinds = [kind for kind in KINDS if LABELS[kind].intersection(values)]
        result[name] = {"point": (x, y), "kind": kinds[0] if len(kinds) == 1 else None, "values": values}
    return result


def select_slots(rows):
    # Preserve a previously assigned slot order when the opponent changes.
    man_slot = next((name for name, row in rows.items() if row["kind"] == MAN), None)
    tight_slot = next((name for name, row in rows.items() if row["kind"] == TIGHT), None)
    if not man_slot:
        man_slot = "防守2" if tight_slot == "防守1" else "防守1"
    return {MAN: man_slot, TIGHT: "防守2" if man_slot == "防守1" else "防守1"}


def picking_side(screen):
    prompts = [t for t, _ in words(screen) if re.search(r"(?:请选择|选择|指定).{0,22}球员", t)]
    own = any(re.search(r"本方|我方|本队|己方|执行(?:该)?指示", t) for t in prompts)
    other = any(re.search(r"对方|对手|对面|对阵", t) for t in prompts)
    return "own" if own and not other else "opponent" if other and not own else None


def position_token(text):
    match = POSITION.fullmatch(text)
    if not match:
        return None
    suffix = match[2] or ""
    # A badge is a role, optionally with its rating or an identifiable player name.
    return match if not suffix or suffix.isdigit() or len(suffix) >= 2 else None


def player_choices(screen, side=None):
    """Read role + name on the active team's card or in one unambiguous list row."""
    labels = words(screen)
    headings = {}
    for team, pattern in (("own", r"^(?:本方|我方|本队)(?:球员|阵容)?$"), ("opponent", r"^(?:对方|对手)(?:球员|阵容)?$")):
        hits = [pt for t, pt in labels if re.fullmatch(pattern, t)]
        if len(hits) == 1:
            headings[team] = hits[0]
    if len(headings) == 2:
        if side not in headings or abs(headings["own"][0] - headings["opponent"][0]) < 160:
            return []
        middle = (headings["own"][0] + headings["opponent"][0]) / 2
        labels = [(t, pt) for t, pt in labels if (pt[0] < middle) == (headings[side][0] < middle)]

    labels = [(t, pt) for t, pt in labels if 65 < pt[1] < 590]
    players = []
    for text, point in labels:
        m = position_token(text)
        if not m:
            continue
        name = re.sub(r"^\d{1,3}", "", m[2] or "").strip("-:：·|")
        if not name:
            names = [t for t, (x, y) in labels if 5 < x - point[0] < 210 and abs(y - point[1]) <= 8
                     and not position_token(t) and not t.isdigit() and re.fullmatch(r"[\w·・.\-]{2,38}", t)]
            if len(names) != 1:
                continue
            name = names[0]
        if (not name.isdigit() and re.fullmatch(r"[\w·・.\-]{2,38}", name)
                and not re.search(r"选择|球员|阵容|替补|防守|指示|确认|确定|返回", name)):
            players.append({"role": m[1].upper(), "name": name, "point": point})
    return players


def choose_player(players, side, kind, picks, *, extra_pair=False):
    used = {p["name"] for p in picks if p["side"] == side}
    choices = [p for p in players if p["name"] not in used]
    if side == "own":
        groups = (CB,) if kind == MAN and not extra_pair else (FB, CB)
    elif kind == MAN and extra_pair:
        groups = (CB,)
    else:
        forwards = [p for p in players if p["role"] in CF]
        if len(forwards) >= 2:
            ordered = forwards[1:] + forwards[:1] if kind == MAN else forwards
            free_forward = next((p for p in ordered if p["name"] not in used), None)
            if free_forward:
                return free_forward
        if kind == MAN:
            groups = (WIDE, {"SS", "影锋"}, CF, {"AMF", "前腰"})
        else:
            groups = (CF, WIDE, {"SS", "影锋"}, {"AMF", "前腰"},
                      {"LMF", "RMF", "左前卫", "右前卫"}, {"CMF", "中前卫"})
    return next((p for group in groups for p in choices if p["role"] in group), None)


def positive_clock(screen):
    from coach_advance import classify
    if classify(screen.image, screen.words).page != "match-hud":
        return False
    clock = screen.value(r"^(\d{1,3}[:：.]\d{2})\D*$", (244, 52, 365, 104))
    return bool(clock and any(c in "123456789" for c in clock))


def coach_pause_action(screen, log):
    if not positive_clock(screen) or screen.has(r"已请求|等待暂停|取消暂停"):
        return None
    attempts = log.data.get("pause_requests", 0)
    if attempts >= 5:
        return None
    # Cups can show a two-column control guide with the B row below both columns.
    cup_guide = (screen.has(r"^请求暂停$", (870, 260, 950, 288))
                 and screen.has(r"^请求暂停$", (984, 260, 1062, 288)))
    pause_row = screen.has(r"^请求暂停$", (975, 192, 1105, 238)) or cup_guide
    controls = screen.has(r"可申请.*暂停", (850, 42, 1110, 100)) and pause_row
    now = time.time()
    if log.phase != "starting":
        if not controls:
            return None
        if not log.data.get("awaiting_coach_controls") and now - log.data.get("last_pause_at", 0) < 6:
            return None
    # Opening the coach overlay and requesting a pause are distinct inputs.
    # Only a repeated request on the same overlay needs the cooldown.
    log.save("pause-requested", pause_requests=attempts + 1, last_pause_at=now,
             awaiting_coach_controls=not controls)
    # After two ignored requests in the cup, try the same short B used by the skip menu.
    if controls and cup_guide and attempts in (2, 4):
        return "request-pause-B", None
    return ("request-pause-from-coach-controls" if controls else "request-pause-B"), None


def pause_lineup(screen):
    pause = screen.has(r"^(?:比赛回放|重新开始|放弃(?:比赛)?|返回比赛)$")
    interval = (screen.has(r"^(?:半场时间|中场休息|上半场结束|加时赛上半场结束)$")
                and screen.has(r"^控球率$") and screen.has(r"^射门$"))
    if pause or interval:
        return screen.point(TEAM, (395, 580, 880, 642))
    return None


def roster_page(screen):
    return (screen.has(r"^(?:球队阵容|比赛计划|战术(?:设置)?)$")
            or (screen.has(r"^首发(?:球员|阵容)$") and screen.has(r"^替补(?:球员|阵容)$")))


def icon_box(point):
    x, y = point
    return x - 18, y - 18, x + 19, y + 19


def saved_entry(screen, phase):
    record = ICON_MAP / f"{phase}.json"
    if not record.is_file() or not roster_page(screen):
        return None
    data = json.loads(record.read_text())
    point = tuple(data["point"])
    with Image.open(record.parent / data["icon"]) as template:
        delta = ImageChops.difference(screen.image.crop(icon_box(point)), template.convert("RGB"))
        return point if max(ImageStat.Stat(delta).mean) <= 8 else None


def learn_entry(game, log, point):
    phase = log.phase
    if phase not in {"lineup", "tactics-menu"}:
        raise RuntimeError("只在原场球队阵容或战术菜单定位入口图标")
    screen = game.capture()
    if (list(game.pinned) != log.data.get("window") or not roster_page(screen) or pause_lineup(screen)
            or screen.has(r"^前往比赛[>›〉]?$") or screen.has(TITLE)):
        raise RuntimeError("当前画面与待定位的赛中阵容菜单不符")
    x, y = point
    if not (19 <= x < 1101 and 45 <= y < 629):
        raise ValueError("入口坐标须位于 1120 × 655 游戏画面内")
    crop = screen.image.crop(icon_box(point))
    if max(ImageStat.Stat(crop).stddev) < 10:
        raise ValueError("该位置的图像缺少可复认的图标，请核对中心位置")
    before = log.event("click", "inspect-entry-icon", game.image, point=point)
    game.action(point)
    for _ in range(8):
        time.sleep(0.35)
        after = game.capture()
        if after.has(TITLE):
            proof = log.event("verified", "entry-shows-instructions", game.image)
            ICON_MAP.mkdir(parents=True, exist_ok=True)
            icon = ICON_MAP / f"{phase}-{before['time'].replace(':', '-')}.png"
            crop.save(icon)
            data = {"point": point, "icon": icon.name,
                    "before": str(log.directory / before["image"]), "after": str(log.directory / proof["image"])}
            record = ICON_MAP / f"{phase}.json"
            tmp = record.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2))
            tmp.replace(record)
            log.save("instructions" if slot_rows(after) else "tactics-menu")
            return
    needs_live_check(log, game, "该图标的下一页尚未证实通往个别指示")


def needs_live_check(log, game, reason):
    proof = log.event("inspect", "check-current-page", game.image, reason=reason)
    log.save(log.phase, last_check=proof.get("image"), reason=reason)
    raise RuntimeError(f"赛中个别指示待实机核对：{reason}。原场目录 {log.directory.parent}，画面 {proof.get('image')}")


def confirmed(row, kind, picks, man_pairs=1):
    needed = {"own", "opponent"} if kind == MAN else {"opponent"}
    groups = (False, True) if kind == MAN and man_pairs == 2 else (False,)
    if row["kind"] != kind or any(not needed <= {p["side"] for p in picks if bool(p.get("extra_pair")) == group}
                                  for group in groups):
        return False
    return all(any(p["name"] in text for text in row["values"]) for p in picks)


def overview_action(screen, rows, game, log):
    active = log.data.get("active")
    picks = log.data.get("picks", {})
    slots = log.data.get("slots") or select_slots(rows)
    verified = list(log.data.get("verified", []))
    pairs = log.data.get("man_pairs", 1)
    if active:
        if not confirmed(rows[slots[active]], active, picks.get(active, []), pairs):
            needs_live_check(log, game, "核对当前槽的选项、球员及确认方式")
        if active == MAN and pairs == 1:
            add = screen.point(r"^(?:添加|新增)(?:盯人配对|盯人组合|盯人球员)$")
            if add:
                log.save("selecting", extra_pair=True, man_pairs=2)
                return "add-marking-pair", add
        if active not in verified:
            verified.append(active)
    target = next((k for k in KINDS if k not in verified), None)
    if target:
        log.save("choose-type", slots=slots, active=target, verified=verified, extra_pair=False)
        return "open-defense-slot", rows[slots[target]]["point"]
    if not all(confirmed(rows[slots[k]], k, picks.get(k, []), pairs) for k in KINDS):
        needs_live_check(log, game, "两项防守及当场球员需在设置概览复核")
    proof = log.event("verified", "both-defensive-slots", game.image, slots=slots, picks=picks)
    log.save("returning", active=None, verified=verified, overview_evidence=proof["image"])
    return None


def picker_action(screen, side, game, log):
    active = log.data["active"]
    picks = copy.deepcopy(log.data.get("picks", {}))
    extra = bool(log.data.get("extra_pair"))
    selected = picks.setdefault(active, [])
    if any(p["side"] == side and bool(p.get("extra_pair")) == extra for p in selected):
        needs_live_check(log, game, "选人页仍在，需核对所选球员")
    taken = [p for entries in picks.values() for p in entries]
    player = choose_player(player_choices(screen, side), side, active, taken, extra_pair=extra)
    if not player:
        needs_live_check(log, game, "核对选人页的所属球队、位置及姓名")
    selected.append({**player, "side": side, "extra_pair": extra})
    log.save("selecting", picks=picks)
    return f"pick-{side}", player["point"]


def menu_action(screen, game, log):
    rows = slot_rows(screen)
    lineup = pause_lineup(screen)
    active = log.data.get("active")
    if log.phase in {"returning", "returning-unavailable"}:
        if positive_clock(screen):
            if log.phase == "returning":
                frame = log.event("verified", "resumed-match-clock", game.image)
                log.save("complete", resume_evidence=frame["image"])
            else:
                log.save("unavailable")
            return None
        if lineup and screen.has(r"^(?:半场时间|中场休息|上半场结束|加时赛上半场结束)$"):
            from coach_advance import classify
            next_half = classify(screen.image, screen.words)
            if next_half.point and next_half.page in {"half-time", "extra-time-half"}:
                return "resume-next-half", next_half.point
        if rows or lineup or screen.has(TITLE) or roster_page(screen) or log.phase == "returning-unavailable":
            back = screen.point(BACK, (0, 578, 300, 646)) or screen.point(r"^返回比赛$")
            if not back and log.phase == "returning-unavailable" and screen.has(r"无法|不支持|禁止"):
                back = screen.point(r"^(?:确定|关闭)$")
            if back:
                return "return-to-match", back
        needs_live_check(log, game, "核对返回比赛的按钮")
    side = picking_side(screen)
    if active and side:
        return picker_action(screen, side, game, log)
    chooser = not rows or screen.has(r"^(?:请选择|选择)(?:防守)?(?:个别)?(?:指示|指令)$")
    if log.phase == "choose-type" and active and chooser:
        options = {k: screen.point("^(?:" + "|".join(LABELS[k]) + ")$") for k in KINDS}
        if all(options.values()):
            log.save("selecting")
            return "select-instruction", options[active]
    if active and log.phase == "selecting" and screen.has(r"^(?:是否|确认).{0,15}(?:盯人|紧逼防守|个别指示)"):
        picked = log.data.get("picks", {}).get(active, [])
        ok = screen.point(r"^(?:确定|确认|应用)$")
        if (ok and picked and screen.has(re.escape(picked[-1]["name"]))
                and not screen.has(r"放弃|购买|消耗|支付")):
            signature = [active, picked[-1]["side"], picked[-1]["name"]]
            if log.data.get("last_confirm") == signature:
                needs_live_check(log, game, "已确认的选人弹窗仍在显示")
            log.save("selecting", last_confirm=signature)
            return "confirm-selected-player", ok
    if rows:
        return overview_action(screen, rows, game, log)
    if lineup and not active:
        log.save("lineup")
        return "open-match-lineup", lineup
    if log.phase in {"lineup", "tactics-menu"}:
        entry = screen.point(TITLE)
        if entry:
            log.save("instructions")
            return "open-individual-instructions", entry
        tactics = screen.point(r"^(?:战术|战术设置)$")
        if log.phase == "lineup" and roster_page(screen) and tactics:
            log.save("tactics-menu")
            return "open-tactics", tactics
        point = saved_entry(screen, log.phase)
        if point:
            log.save("tactics-menu" if log.phase == "lineup" else "instructions")
            return "open-verified-entry-icon", point
    if log.phase in {"starting", "pause-requested"}:
        return coach_pause_action(screen, log)
    needs_live_check(log, game, "现场定位阵容菜单、指示选项或选人确认控件")


# Only shorten waits where the next sidebar has a distinct, verifiable layout.
NEXT_SIDEBARS = {
    "open-coach-tactics": {"tactics", "cup-tactics"},
    "open-individual-instructions": {"overview"},
    "open-defense-slot": {"types"},
    "select-盯人": {"players"},
    "select-紧逼防守": {"players"},
    "return-from-verified-player": {"overview"},
    "close-verified-overview": {"tactics", "cup-tactics"},
}


def prepare(game, match_dir, stop_file):
    """Called with the game controller lock held, before a timed clicker starts."""
    from coach_advance import FINAL_PAGES, classify
    if stop_file.exists():
        raise RuntimeError("本场已停止，未启动个别指示")
    log = RunState(Path(match_dir) / "individual-instructions", mode="individual-instructions")
    if log.phase == "disabled":
        return "disabled"
    proof = log.data.get("overview_evidence")
    if log.phase == "complete" and proof and (log.directory / proof).is_file():
        return "verified"
    if log.phase == "unavailable":
        return "unverified"
    game.scanner = Screen.read
    end = time.monotonic() + 75
    active_menu_limit = end + 105
    transition_until = time.monotonic() + 5
    entered_pc_menu = False
    expected = None
    while time.monotonic() < end:
        if stop_file.exists():
            raise RuntimeError("本场已停止，已保存个别指示进度")
        screen = game.capture()
        pin = list(game.pinned)
        if log.data.get("window") and log.data["window"] != pin:
            raise RuntimeError("个别指示记录与当前比赛窗口不一致")
        if not log.data.get("window"):
            log.save(log.phase, window=pin, stop_file=str(stop_file.resolve()))
        page = classify(screen.image, screen.words).page
        if page in FINAL_PAGES:
            if log.phase == "returning" and log.data.get("overview_evidence"):
                log.save("complete", finished_on_result_page=page)
                return "verified"
            log.event("unverified", "match-ended", game.image)
            log.save("unavailable", reason="本场已结束")
            return "unverified"
        if not log.data.get("kickoff_evidence"):
            if not (positive_clock(screen) or pause_lineup(screen)):
                if page == "outside-match" or slot_rows(screen) or roster_page(screen):
                    needs_live_check(log, game, "须先确认已开球，当前是赛前或阵容界面")
                time.sleep(0.6)
                continue
            frame = log.event("verified", "after-kickoff", game.image)
            if not (ROOT / "defense.enabled").is_file():
                if not positive_clock(screen):
                    raise RuntimeError("比赛已暂停，请核对前台并恢复比赛")
                log.save("disabled", kickoff_evidence=frame["image"])
                return "disabled"
            log.save(log.phase, kickoff_evidence=frame["image"])
        if log.phase not in {"returning", "returning-unavailable"} and screen.has(
            r"(?:本场|本模式|该模式|此模式|当前比赛).{0,15}(?:不支持|无法|禁止).{0,8}(?:个别指示|个人指示|调整战术)"
        ):
            saved = log.event("unverified", "mode-limits-instructions", game.image)
            log.save("returning-unavailable", reason="玩法限制个别指示", limitation_evidence=saved["image"])
        if log.phase in {"lineup", "tactics-menu", "instructions", "choose-type", "selecting"} and positive_clock(screen):
            # Online pauses may expire during discovery. Recheck the same opponent's slots.
            log.event("observed", "pause-expired", game.image)
            if log.data.get("pause_requests", 0) >= 2:
                log.save("pause-requested", reason="暂停时间已到，待下次比赛中断复核")
                return "pause-pending"
            kept = {k: v for k, v in log.data.get("picks", {}).items() if k in log.data.get("verified", [])}
            log.save("starting", active=None, picks=kept, extra_pair=False,
                     man_pairs=log.data.get("man_pairs", 1) if MAN in kept else 1)
        native = pc_defense.sidebar(screen) if log.phase not in {"starting", "pause-requested"} else None
        if expected:
            ready = native in expected
            expected = None
            if not ready:
                # Discard the early frame. Never click through a transition.
                time.sleep(.45)
                continue
        if (log.phase == "returning" and log.data.get("pc_defense") and not native
                and not pause_lineup(screen) and not positive_clock(screen) and time.monotonic() < transition_until):
            time.sleep(.25)
            continue
        if native:
            if not entered_pc_menu:
                end = max(end, time.monotonic() + 65)
                entered_pc_menu = True
            decision = pc_defense.advance(screen, game, log, stop_file, native)
        else:
            decision = menu_action(screen, game, log)
        if log.phase == "complete":
            return "verified"
        if log.phase == "unavailable":
            return "unverified"
        if decision:
            name, point = decision
            log.event("click" if point else "key", name, game.image, point=point, instruction=log.data.get("active"))
            if point:
                game.action(point)
            elif name == "request-pause-from-coach-controls":
                game.request_coach_pause()
            else:
                game.action(key=11)
            transition_until = time.monotonic() + 5
            if point and entered_pc_menu:
                end = max(end, min(active_menu_limit, time.monotonic() + 15))
            if native:
                expected = NEXT_SIDEBARS.get(name)
        time.sleep(.35 if expected else .8 if decision else .45)
    if log.phase == "pause-requested" and positive_clock(screen):
        log.event("unverified", "pause-not-opened", game.image)
        log.save("pause-requested", reason="已请求暂停，比赛仍在进行")
        return "pause-pending"
    needs_live_check(log, game, "等待比赛或战术页面超时")


def verification_summary(match_dirs):
    directories = list(dict.fromkeys(Path(p) for p in match_dirs))
    count = 0
    seen_proofs = set()
    for directory in directories:
        record = directory / "individual-instructions/progress.json"
        if not record.is_file():
            continue
        data = json.loads(record.read_text())
        proof = record.parent / (data.get("overview_evidence") or "")
        if data.get("pc_defense") or "detail_evidence" in data:
            details = data.get("detail_evidence") or {}
            if any(not (record.parent / details.get(kind, "")).is_file() for kind in KINDS):
                continue
        if (data.get("phase") in {"returning", "complete"} and set(data.get("verified", [])) == set(KINDS)
                and proof.is_file() and proof.resolve() not in seen_proofs):
            seen_proofs.add(proof.resolve())
            count += 1
    return f"盯人、紧逼防守均已核对 {count}/{len(directories)} 场"


def resume_open_menu(game, match_dir, stop_file):
    """A restarted match controller may still be in its own tactical submenu."""
    record = Path(match_dir) / "individual-instructions/progress.json"
    if not record.is_file():
        return
    data = json.loads(record.read_text())
    if not data.get("kickoff_evidence") or data["phase"] in {"complete", "unavailable", "disabled"}:
        return
    game.scanner = Screen.read
    screen = game.capture()
    if (pc_defense.sidebar(screen) or pause_lineup(screen) or slot_rows(screen) or picking_side(screen) or screen.has(TITLE)
            or (roster_page(screen) and not screen.has(r"^前往比赛[>›〉]?$"))
            or (data.get("active") and all(any(screen.has("^" + label + "$") for label in LABELS[k]) for k in KINDS))):
        prepare(game, match_dir, stop_file)


def main():
    parser = argparse.ArgumentParser(description="在原场窗口续办赛中个别指示")
    parser.add_argument("--resume", required=True, type=run_path, metavar="本场目录")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--peek", action="store_true", help="只保存原窗口新截图")
    action.add_argument("--learn-entry", type=int, nargs=2, metavar=("X", "Y"), help="实测并记下通往个别指示的阵容菜单图标")
    args = parser.parse_args()
    match_dir = args.resume.resolve()
    if not (match_dir / "individual-instructions/progress.json").is_file():
        parser.error("请选择已有个别指示记录的本场目录")
    from game_power import ensure_input_allowed, ensure_no_controller
    with (ROOT / "GAME_CONTROL.lock").open("a") as lock, tempfile.TemporaryDirectory() as tmp:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ensure_input_allowed()
        ensure_no_controller()
        game = GameWindow(select_helpers(ROOT), Path(tmp), scanner=Screen.read)
        log = RunState(match_dir / "individual-instructions", mode="individual-instructions")
        stop = Path(log.data.get("stop_file", match_dir / "STOP_TAPS"))
        if args.peek or args.learn_entry:
            if args.learn_entry:
                if stop.exists():
                    raise RuntimeError("本场已停止")
                learn_entry(game, log, args.learn_entry)
            else:
                game.capture()
                if list(game.pinned) != log.data.get("window"):
                    raise RuntimeError("游戏窗口与原场记录不一致")
                print(log.directory / log.event("inspect", "current-menu", game.image)["image"])
            return
        print(prepare(game, match_dir, stop), flush=True)


if __name__ == "__main__":
    main()
