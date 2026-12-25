"""The PC coach's in-match tactical sidebar and its player lists."""

import json
import re
import tempfile
import time
from difflib import SequenceMatcher
from itertools import groupby

from PIL import Image, ImageOps

from coach_skip import TOOLS, normalize, run

MAN, TIGHT = "盯人", "紧逼防守"
DONE = (941, 46, 1090, 100)
DONE_LABEL = r"(?i)^(?:esc)?完成$"
SIDEBAR = (26, 123, 209, 155)
CAPTION = (235, 535, 553, 571)
ROLE_FOLDS = str.maketrans("鋒衛邊鋅邀錚", "锋卫边锋锋锋")
NAME_FOLDS = str.maketrans("茲奧徳聯蘇維羅倫馬貝萊爾達亞薩", "兹奥德联苏维罗伦马贝莱尔达亚萨")
CF = ("中锋", "前锋")
WING = ("左边锋", "右边锋", "边锋")
ATTACK = ("影锋", "前腰")
ROLES = set((*CF, *WING, *ATTACK, "中后卫", "左后卫", "右后卫", "后腰", "中前卫", "左前卫", "右前卫"))


def sidebar(screen):
    if not screen.has(DONE_LABEL, DONE):
        return None
    if screen.has(r"^(?:个别|个人)指示$", SIDEBAR):
        if all(screen.has(r"^防守" + n + "$", (30, y-14, 176, y+14)) for n, y in (("1", 336), ("2", 406))):
            return "overview"
        # Vision can omit the bottom row after a player is assigned.
        if screen.has("^无$", (39, 173, 177, 202)) and (
                screen.has(r"^[反友][攻政].{1,2}$", (39, 278, 177, 307))
                or (screen.has(r"^[紧緊繁終][逼通逦][防肪][守宇]$", (39, 208, 177, 236))
                    and screen.has(r"^[盯叮町訂钉][人入]$", (39, 243, 177, 271)))):
            return "types"
        if screen.has(r"^(?:盯人|紧逼防守)$", (235, 124, 355, 156)):
            return "players"
    if screen.has(r"^球队风格$", (35, 240, 160, 278)) and screen.has(r"指示", (32, 310, 179, 344)):
        return "tactics"
    # The Master Cup has a compact sidebar without the extra coach options.
    if (screen.has(r"^战术$", SIDEBAR)
            and screen.has(r"队风格$", (32, 206, 180, 235))
            and screen.has(r"(个别|个人)指示$", (32, 241, 180, 275))):
        return "cup-tactics"
    if (screen.has(r"对[战阵].*信息|对手信息", (30, 493, 203, 528))
            and screen.has(r"替补球员|暂补球员", (32, 445, 207, 480))):
        return "lineup"
    return None


def text_in(screen, box):
    x1, y1, x2, y2 = box
    return [w["text"] for w in screen.words if x1 <= w["x"] + w["w"]/2 <= x2 and y1 <= w["y"] + w["h"]/2 <= y2]


def ink(image, box, size):
    patch = image.crop(box).convert("L")
    if patch.getpixel((patch.width - 1, patch.height//2)) < 128:
        patch = ImageOps.invert(patch)
    return ImageOps.autocontrast(patch).resize(size, Image.Resampling.LANCZOS)


def ocr(image):
    with tempfile.NamedTemporaryFile(suffix=".png") as f:
        image.save(f.name)
        return json.loads(run(TOOLS / "ocr", f.name, "--json"))


def name_key(value):
    key = re.sub(r"[^\w]", "", value.translate(NAME_FOLDS)).lower()
    # The selected white row can merge 威廉 into one glyph.
    return "威廉萨利巴" if key == "濂萨利巴" else key


def same_name(short, full):
    a, b = name_key(short), name_key(full)
    n = min(len(a), len(b), 5)
    return n >= 2 and (a[:n] == b[:n] or n >= 3 and SequenceMatcher(None, a[:n], b[:n]).ratio() >= .66)


def caption(screen):
    enlarged = "".join(w["text"] for w in ocr(ink(screen.image, CAPTION, (954, 108))))
    original = "".join(text_in(screen, CAPTION))
    readings = [[t for t in re.split(r"[>＞›〉]", normalize(raw)) if len(name_key(t)) >= 2]
                for raw in (enlarged, original)]
    return max(readings, key=len)


def read_role(text):
    role = re.sub(r"[^\w]", "", text.translate(ROLE_FOLDS))
    if role == "左南卫":
        return "左前卫"
    if role in ROLES:
        return role
    # These prefixes each occur in one position only on a PC player card.
    for prefix, complete in (("左边", "左边锋"), ("右边", "右边锋"), ("影", "影锋"),
                             ("中后", "中后卫"), ("左后", "左后卫"), ("右后", "右后卫")):
        if role.startswith(prefix) and len(role) == len(complete):
            return complete
    return None


def view_players(screen):
    # The full rows are 63 px high, including portrait, name and position. Partial
    # rows at the scroll limits must never be selected.
    img = screen.image
    def card(y):
        r, g, b = img.getpixel((96, y))
        return min(r, g) >= 24 and abs(r-g) < 18 and max(r, g, b)-min(r, g, b)<30
    centers = []
    for present, segment in groupby(range(158, 572), key=card):
        rows = list(segment)
        if present and 56 <= len(rows) <= 69:
            centers.append(round((rows[0] + rows[-1])/2))
    if not centers:
        return []
    sheet = Image.new("L", (490, len(centers)*110), 255)
    for i, y in enumerate(centers):
        sheet.paste(ink(img, (99, y-24, 186, y-1), (208, 55)), (3, i*110+17))
        sheet.paste(ink(img, (100, y+3, 153, y+23), (212, 80)), (252, i*110+5))
    entries = [{} for _ in centers]
    for w in ocr(sheet):
        i = int((w["y"] + w["h"]/2) // 110)
        if 0 <= i < len(entries):
            entries[i]["role" if w["x"] >= 245 else "name"] = normalize(w["text"])
    players = []
    for i, y in enumerate(centers):
        raw_role = [entries[i].get("role", ""), *text_in(screen, (100, y+3, 148, y+23))]
        role = next((role for value in raw_role if (role := read_role(value))), None)
        candidates = [entries[i].get("name", ""), *text_in(screen, (101, y-22, 185, y))]
        name = next((s for s in candidates if len(name_key(s)) >= 2), None)
        if role and name:
            players.append({"role": role, "name": name, "point": (130, y)})
    return players


def slot_kind(screen, number):
    y = 357 if number == 1 else 427
    def identify(values):
        matches = set()
        for value in values:
            if re.fullmatch(r"[盯叮町訂钉][人入]", value):
                matches.add(MAN)
            # At this type size Vision reads 紧逼 as 不通 or 紧通 on verified frames.
            if re.fullmatch(r"(?:[紧緊繁][逼通逦]|不通)[防肪][守宇]", value):
                matches.add(TIGHT)
        return matches.pop() if len(matches) == 1 else None

    known = identify(text_in(screen, (39, y-9, 130, y+11)))
    if known:
        return known
    enlarged = ink(screen.image, (41, y-9, 110, y+11), (345, 100))
    return identify(normalize(w["text"]) for w in ocr(enlarged))


def checked(screen, kind):
    y = 257 if kind == MAN else 222
    crop = screen.image.crop((40, y-10, 60, y+10)).convert("RGB")
    return sum(b > 145 and g > 62 and b > r+70 and g > r+30 for r,g,b in crop.getdata()) >= 12


def advance(screen, game, log, stop_file, page):
    """Advance one observed PC screen. Persist selected player evidence before returning to play."""
    from coach_tools.individual_instructions import needs_live_check
    state = dict(log.data.get("pc_defense", {}))
    details = dict(state.get("details", {}))
    picks = dict(state.get("picks", {}))
    active = state.get("active")
    done = screen.point(DONE_LABEL, DONE)
    def save(**fields):
        state.update(fields)
        log.save(log.phase, pc_defense=state)
    def fail(message):
        needs_live_check(log, game, message)

    if log.phase == "returning" and log.data.get("overview_evidence"):
        return "close-verified-tactics", done
    if page == "lineup":
        return "open-coach-tactics", (119, 251)
    if page == "tactics":
        return "open-individual-instructions", (117, 328)
    if page == "cup-tactics":
        return "open-individual-instructions", (117, 257)
    if page == "overview":
        slots = state.get("slots")
        if not slots:
            reverse = slot_kind(screen, 1) == TIGHT or slot_kind(screen, 2) == MAN
            slots = {MAN: 2 if reverse else 1, TIGHT: 1 if reverse else 2}
        if len(details) == 2:
            if any(slot_kind(screen, slots[kind]) != kind for kind in (MAN,TIGHT)):
                fail("已记下两项球员，需复核左栏的两个防守槽")
            record = log.event("verified", "both-defensive-slots", game.image, details=details)
            log.save("returning", overview_evidence=record["image"], detail_evidence=details, verified=[MAN,TIGHT],
                     active=None, slots={k: "防守"+str(v) for k,v in slots.items()}, picks=picks, man_pairs=1)
            return "close-verified-overview", done
        kind = MAN if MAN not in details else TIGHT
        save(active=kind, slots=slots, picks=picks)
        return "open-defense-slot", (119, 342 if slots[kind]==1 else 416)
    if not state and page == "types" and log.phase == "choose-type" and done:
        return "recheck-defense-overview", done
    if active not in (MAN, TIGHT):
        fail("需要确认正在设置的防守槽")
    current = list(picks.get(active, []))
    if page == "types":
        if active in details:
            return "return-from-verified-player", done
        if current and current[-1]["side"] == "opponent" and checked(screen, active):
            names = caption(screen)
            if len(names) != len(current) or not all(same_name(p["name"], full) for p,full in zip(current,names)):
                fail("当前指示的球员姓名尚未与选人页对应")
            picks[active] = [{**p, "name": full} for p,full in zip(current,names)]
            frame = log.event("verified", "assigned-player-names", game.image, instruction=active, players=names)
            details[active] = frame["image"]
            save(picks=picks, details=details)
            return "return-from-verified-player", done
        if not current and checked(screen, active):
            return "clear-prior-opponent-assignment", (113,187)
        return "select-"+active, (113, 257 if active==MAN else 222)

    if not screen.has("^"+active+"$", (232,122,366,157)):
        fail("选人页面显示的指示与当前防守槽不一致")
    if current and current[-1]["side"]=="opponent":
        names=caption(screen)
        if active==TIGHT and len(names)==1 and same_name(current[-1]["name"],names[0]):
            return "save-tight-marking-player", done
        fail("须确认对手球员选择已生效")
    own = active==MAN and not current
    if not own:
        if active==MAN and not any(same_name(current[0]["name"], n) for n in caption(screen)):
            fail("未回读到本方中后卫，须核对下一页的所属球队")
        # The game orders the lineup from defenders to forwards. Scroll within
        # the player list and read it again after the motion has stopped.
        game.scroll_player_list(stop_file)
        time.sleep(.35)
        screen=game.capture()
        if sidebar(screen)!="players" or not screen.has("^"+active+"$", (232,122,366,157)):
            fail("对手球员列表在滚动中切换")
    players=view_players(screen)
    if own:
        candidate=next((p for p in players if p["role"]=="中后卫"),None)
    else:
        used=[p["name"] for group in picks.values() for p in group if p["side"]=="opponent"]
        forwards=[p for p in players if p["role"] in CF]
        ordered = ((forwards[1:]+forwards[:1]) if active==MAN and len(forwards)>=2 else [])
        priorities = ((WING, ("影锋",), CF, ("前腰",)) if active == MAN else
                      (CF, WING, ("影锋",), ("前腰",), ("左前卫", "右前卫"), ("中前卫",)))
        ordered += [p for roles in priorities for p in players if p["role"] in roles]
        candidate=next((p for p in ordered if not any(same_name(p["name"],name) for name in used)),None)
    if not candidate:
        fail("未从本场列表识别到合适的中后卫或进攻球员")
    picks[active]=[*current,{**candidate,"side":"own" if own else "opponent"}]
    save(picks=picks)
    return "pick-own-center-back" if own else "pick-opposing-attacker", candidate["point"]
