# 夜间任务、福利与续跑

[首页](../README.md) · [环境准备](setup.md) · [PC 比赛](pc.md)

推荐把同一仓库用作三个对话的工作目录。PC、iOS 各管自己的临时轮次，只有夜间对话负责定时和赛后福利。克隆仓库不会开启定时。

## 先检查占用

```sh
lsof .local/GAME_CONTROL.lock
pgrep -fl 'daily_ladder\.py|run_matches\.py|coach_advance\.py|mobile\.py|league\.py|challenge\.py|dashen_ios\.py|android_welfare\.py'
python3 -B scripts/game_power.py status
```

锁文件可以长期存在。进程、前台窗口、其他任务状态和最后一条记录要一起看。福利和手游跨步骤操作不会一直持锁。有人使用就等，遇到中断先确认属于哪一轮。不要按进程名批量退出。

## 只查赛果

按北京时间找 `.local/runs/daily_YYYY-MM-DD/`，先看当天赛报，再看 `legend-daily/progress.json` 和各场 `ladder-N/progress.json`。巅峰看 `peak/progress.json` 下的组结算。触发记录、请求和开球都不能当成已结算。

```sh
day=".local/runs/daily_$(TZ=Asia/Shanghai date +%F)"
python3 -B scripts/match_timing.py night "$day"
```

中断时看最后一个事件、截图和原窗口，先核对是否已记场。当天定时用原命令恢复。跨日只对账，不用今天的命令补昨天。临时赛见 [PC 手册](pc.md)。

## 设定一轮

可以把下面这段交给支持本机定时的 AI。先明确星期、时区、场数和奖励范围。建立前查同名任务，避免重复。

> 以北京时间为准，周一 01:00 先读每日任务、再踢剩余巅峰，最多 20 场，然后完成普通天梯每日任务。周二至周日 02:00 只做普通天梯每日任务。开始前检查占用。按官方结算计场，任务完成后核对领奖与进程退出，再按本手册依次检查大神与易球。不花积分或货币。登录失效时由本人处理。赛报和中断原因写入当天目录。

周一执行下列命令。其他日期去掉 `--with-peak`。命令会实际开赛。只在当前轮次需要比赛时执行。

```sh
python3 -B scripts/daily_ladder.py --with-peak && python3 -B scripts/android_welfare.py ready
```

`ready` 核对当天普通天梯至少两场、任务状态和端游退出情况。失败先恢复端游。成功只表示可以交接，下面两项需要 AI 逐步执行。

## 网易大神用 PlayCover

1. `python3 -B scripts/dashen_ios.py open` 后用 `read` 读取文字。需要时用 `open --fit` 恢复 1478 × 860。确认实况足球圈，避开名称带 Online 的其他圈。
2. 打开“玩必备”，用 `hub` 查签到，待签到才用 `sign`，再查一次。用 `wallet` 查人品值与任务，`video` 查视频福利。依据可见计数和领取回执判断，不能用等待时长推算。
3. 兑换前核对卡片、价格、库存、次数、余额和授权。断线先查获奖记录。登录、下载和充值提示停下。用 `close` 退出并核对进程。

## 易球用 BlueStacks Air

```sh
python3 -B scripts/android_welfare.py open
python3 -B scripts/android_welfare.py read
python3 -B scripts/android_welfare.py tap 福利
python3 -B scripts/android_welfare.py read
```

确认顶部选中“实况足球”。核对签到和余额。用 `scroll down` 翻页，逐个查看详情，`back` 返回。卡片重排后重新读取。兑换 G 的范围由本人指定，默认只查。确认回执、余额与剩余份数后再处理下一项。确认没有其他任务或 ADB 客户端在使用后退出蓝叠。安卓大神和 WebView 脚本为历史兼容工具，不进入此流程。
