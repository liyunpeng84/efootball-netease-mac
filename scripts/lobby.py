"""From the title or home screen, navigate to the Match tab."""

from coach_skip import Decision
from coach_tools.navigation import WAIT, navigate


HEADER = (20, 39, 1100, 112)


def match_lobby(screen):
    return (
        screen.has(r"^比赛活动$", (45, 420, 365, 520))
        and screen.has(r"^天[梯様]巅峰赛$", (385, 415, 720, 520))
        and screen.has(r"^我的联赛$|^好友对战$", (730, 135, 1050, 570))
    )


def identify(screen):
    # Look for modal-specific controls before reading the hub behind them.
    if screen.has(r"实时更新正在进行|正在应用实时更新", (215, 185, 913, 465)):
        return WAIT
    if screen.has(r"^(?:游戏公告|公告详情|公告)$", (35, 30, 750, 250)):
        return Decision("notice", screen.point(r"(?i)^(?:(?:esc)?关闭|我知道了|知道了)$"))
    if (screen.has(r"国服最强16人集结.*实况足球2026", (220, 175, 905, 290))
            and screen.has(r"大师杯本周末开战", (220, 290, 900, 340))):
        return Decision("notice", screen.point(r"(?i)^esc关闭$", (920, 36, 1100, 105)))
    if (screen.has(r"公告$", (220, 175, 905, 340))
            and screen.has(r"^(?:亲爱的|尊敬的)玩家[:：]?$", (220, 280, 625, 460))):
        return Decision("notice", screen.point(r"(?i)^(?:esc)?关闭$", (920, 36, 1100, 105)))
    if screen.has(r"登录奖励|今日已获得奖励", (30, 35, 1070, 540)):
        return Decision("login-reward", screen.point(r"^继续[>〉›]?$"))
    if screen.has(r"^菜单$", (920, 35, 1100, 100)):
        start = screen.point(r"^开始游戏$", (475, 475, 765, 600))
        if start:
            return Decision("title-start", start)
    if match_lobby(screen):
        return Decision("match-lobby")
    if screen.has(r"^推荐$", HEADER) and screen.has(r"^俱乐部$|^签约$", HEADER):
        return Decision("match-tab", screen.point(r"^比赛$", (365, 42, 495, 102)))
    return WAIT


def enter(game, log):
    # The title can stay visible while sign-in is already in flight.
    navigate(game, log, identify, {"match-lobby"}, 90, retry_delays={"title-start": 12})
