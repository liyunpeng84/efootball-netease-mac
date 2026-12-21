# PC 教练赛

[环境准备](setup.md) · [占用、续跑与福利](night.md) · [启动器](update.md)

从项目根目录运行。只查进程用 `python3 -B scripts/game_power.py status`。下表每行都是独立任务，按需求选一行。比赛脚本会控制前台，结束时依次退出游戏、发烧游戏和 CrossOver。先确认该容器没有其他工作。

| 目标 | 命令 | 怎么验收 |
|---|---|---|
| 普通天梯一场 | `python3 -B scripts/run_matches.py ladder` | 正式结算，再查主页星数和积分 |
| 传奇之路每日任务 | `python3 -B scripts/daily_ladder.py` | 至少两场普通天梯，任务未达标继续，核对收件箱回执 |
| 只查巅峰名额 | `python3 -B scripts/run_matches.py peak --inspect` | 会开游戏，读取剩余名额后退出 |
| 巅峰最多五场 | `python3 -B scripts/run_matches.py peak --matches 5` | 按组结算与周名额变化对账 |
| 巡回达到总分 | `python3 -B scripts/run_matches.py tour --points 18000` | 已有活动积分计入，达到即停 |
| 巡回追加两场 | `python3 -B scripts/run_matches.py tour --matches 2` | 只数本轮新结算 |
| 编号挑战赛 | `python3 -B scripts/run_matches.py challenge` | 逐关核对条件，直到活动卡出现绿勾 |
| 晋级挑战一场 | `python3 -B scripts/run_matches.py promotion --matches 1` | 看通关提示、下一关或累计奖励变化 |
| 冠军赛 | `python3 -B scripts/run_matches.py championship` | 继续当前赛程至本届结束，勿点重置 |

## 容易混淆的目标

- 当天首次开赛前会检查传奇之路。经验奖励可刷新时会换一次，其他奖励保留。只想看历史赛果就读账本。
- 巡回和编号挑战有同名活动时用 `--event "活动全名"`。巡回每日兑换徽章要逐场返回活动卡核对，不能把徽章上限传给 `--points`。
- 晋级关卡若有难度栏，可用 `promotion --before-top` 停在顶尖球员之前。无难度栏时按指定场数。奖励卡核对数值总和与选中标记，收费重试要停。
- 冠军赛、编号挑战可以加 `--matches 1`。有点球时同时记录常规比分与点球比分。

## 每场怎么核对

开球、时钟走动后按 B 暂停，进「球队阵容 → 战术 → 个别指示」。防守 1 选盯人，优先本方中后卫盯对方前锋或边锋。防守 2 选紧逼防守，优先另一名进攻球员。逐项看姓名和勾选，再回概览核对两槽，恢复后确认时钟走动。换对手重新设置。

连点只在比赛窗口内推进回放和下一步。进至少三球且领先后，还要看到游戏允许跳过的绿勾和获胜确认。跳过成功仍需核对正式结算。脚本中断先读最后一张图，别重开一场。

原轮次续跑示例，先把目录换成脚本实际打印的路径。参数必须与原目标一致。

```sh
python3 -B scripts/run_matches.py tour --matches 2 --run-dir .local/runs/原轮次目录
```

只排查旧图时用 `python3 -B scripts/coach_skip.py --image 图片路径`。排查启动看 `.local/launch_runs/`，赛中看轮次的 `individual-instructions/` 和 `coach-advance-*/taps.jsonl`。未知页面或目标窗口变化时先核对现场。
