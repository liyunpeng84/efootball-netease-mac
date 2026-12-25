"""Read the verified game window and advance through recognized menu pages."""

import json
import re
import time
from dataclasses import dataclass

from PIL import Image

from coach_skip import Decision, PREVIEW, TOOLS, find, normalize, run


FULL = (0, 25, 1120, 655)
RIGHT_FOOTER = (885, 590, 1105, 642)
SPELLINGS = str.maketrans("賽練競遊戲關閉獎勵領確陣場隊積級連勝", "赛练竞游戏关闭奖励领确阵场队积级连胜")


@dataclass
class Screen:
    image: Image.Image
    words: list

    @classmethod
    def read(cls, path):
        with Image.open(path) as source:
            image = source.convert("RGB")
        if image.size != PREVIEW:
            raise RuntimeError(f"比赛窗口截图应为 {PREVIEW}，实际为 {image.size}")
        words = json.loads(run(TOOLS / "ocr", path, "--json"))
        for word in words:
            word["text"] = normalize(word["text"]).translate(SPELLINGS)
            label = re.sub(r"天[様样禅挮](?=赛|巅峰赛|积分)", "天梯", word["text"])
            label = re.sub(r"^天赛(?=[-一–—](手动|教练)$)", "天梯赛", label)
            if 230 < word["x"] < 320 and 120 < word["y"] < 155:
                label = {"町人": "盯人", "叮人": "盯人", "繁逼肪守": "紧逼防守"}.get(label, label)
            word["text"] = re.sub(r"^(天梯巅峰赛[-一–—])教线$", r"\1教练", label)
        return cls(image, words)

    def point(self, pattern, bounds=FULL):
        hits = find(self.words, pattern, bounds)
        return hits[0] if len(hits) == 1 else None

    def has(self, pattern, bounds=FULL):
        return bool(find(self.words, pattern, bounds))

    def value(self, pattern, bounds):
        """Read a single value in a fixed field of the verified layout."""
        left, top, right, bottom = bounds
        for word in self.words:
            x = word["x"] + word["w"] / 2
            y = word["y"] + word["h"] / 2
            if left <= x <= right and top <= y <= bottom:
                match = re.search(pattern, word["text"])
                if match:
                    return match.group(1)
        return None


def navigate(game, log, identify, destinations, seconds, *, retry_delays=None, initial=None):
    """Return the destination frame before clicking it. Each retry uses a fresh frame."""
    game.scanner = Screen.read
    deadline = time.monotonic() + seconds
    attempts = {}
    last_seen = "loading"
    while time.monotonic() < deadline:
        screen = initial if initial is not None else game.capture()
        initial = None
        if screen.has(r"强制登录|其他设备.*登录|消耗资金.*挑战|确认支付|确认放弃"):
            raise RuntimeError(f"{log.phase} 出现需要决定的游戏提示")
        decision = identify(screen)
        if decision.page in destinations:
            log.event("arrived", decision.page, game.image)
            return screen, decision
        if decision.page != "loading":
            last_seen = decision.page
        if decision.point:
            count, last = attempts.get(decision.page, (0, 0))
            now = time.monotonic()
            retry_delay = retry_delays.get(decision.page, 4) if retry_delays else 4
            if not count or now - last > retry_delay:
                if count == 3:
                    raise RuntimeError(f"{decision.page} 三次点击后仍停在原页")
                log.event("click", decision.page, game.image, point=decision.point)
                game.action(decision.point)
                attempts[decision.page] = (count + 1, now)
        time.sleep(0.45)
    raise RuntimeError(f"{log.phase} 等待超时，最近识别到 {last_seen}")


WAIT = Decision("loading")
