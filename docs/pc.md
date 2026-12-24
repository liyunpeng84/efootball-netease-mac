# PC 教练赛

[环境准备](setup.md) · [占用、续跑与福利](welfare.md) · [启动器](update.md) · [本地读屏](../README.md#本地读屏)

从项目根目录运行。只查进程用 `python3 -B scripts/game_power.py status`。下表每行都是独立任务，按需求选一行。比赛脚本会控制前台，结束时依次退出游戏、发烧游戏和 CrossOver。先确认该容器没有其他工作。

| 目标 | 命令 | 怎么验收 |
|---|---|---|
| 普通天梯一场 | `python3 -B scripts/run_matches.py ladder` | 正式结算，再查主页星数和积分 |
| 只查巅峰名额 | `python3 -B scripts/run_matches.py peak --inspect` | 会开游戏，读取剩余名额后退出 |
| 巅峰最多五场 | `python3 -B scripts/run_matches.py peak --matches 5` | 按组结算与周名额变化对账 |
| 巡回达到总分 | `python3 -B scripts/run_matches.py tour --points 5000` | 已有活动积分计入，达到即停 |
| 巡回追加两场 | `python3 -B scripts/run_matches.py tour --matches 2` | 只数本轮新结算 |
| 编号挑战赛 | `python3 -B scripts/run_matches.py challenge` | 逐关核对条件，直到活动卡出现绿勾 |
| 晋级挑战一场 | `python3 -B scripts/run_matches.py promotion --matches 1` | 看通关提示、下一关或累计奖励变化 |
| 冠军赛 | `python3 -B scripts/run_matches.py championship` | 继续当前赛程至本届结束，勿点重置 |

## 容易混淆的目标

- 巡回只支持「超级球星」，须指定积分或场数。巅峰须指定场数上限或只查名额。
- 巡回和编号挑战有同名活动时用 `--event "活动全名"`。巡回每日兑换徽章要逐场返回活动卡核对，不能把徽章上限传给 `--points`。
- 晋级关卡若有难度栏，可用 `promotion --before-top` 停在顶尖球员之前。无难度栏时按指定场数。奖励卡核对数值总和与选中标记，收费重试要停。
- 巅峰场数选择框可能挡住主页名额。以弹窗内的「剩余参赛场次」为准，须与进入前记录一致。按钮只识别出「一步」时还需核对标题、位置、颜色及返回键。
- 冠军赛、编号挑战可以加 `--matches 1`。有点球时同时记录常规比分与点球比分。

## 按需选择

- **传奇之路**。普通天梯教练主页 → 传奇之路 → 右上清单。读条件、奖励和完成状态。任务完成后核对当天收件箱的「天梯赛随机任务奖励」与实收附件。单场比赛命令不刷新任务或代领奖。AI 可用 [任务识别](../scripts/modes/legend_daily.py) 和 [邮件核对](../scripts/modes/legend_inbox.py) 模块，默认不刷新、不领取。
- **晋级选卡**。默认停在选项页，手动选完后续跑。希望按数值总和选最高项，可在开新轮次前创建空文件 `.local/highest-total.enabled`。球员评分需读图核实，按提示用原命令追加 `--reward-ratings 81+82,80+81,83+82` 形式的实际读数。并列时可加 `--tie-choice 2` 指定中间项。
- **盯人和紧逼防守**。默认沿用游戏战术。需要自动设置时创建空文件 `.local/defense.enabled`。两项偏好互相独立，删除对应文件可取消。请在轮次之间修改。

## 每场怎么核对

启用双防守时，开球、时钟走动后按 B 暂停，进「球队阵容 → 战术 → 个别指示」。防守 1 选盯人，优先本方中后卫盯对方前锋或边锋。防守 2 选紧逼防守，优先另一名进攻球员。逐项看姓名和勾选，再回概览核对两槽，恢复后确认时钟走动。换对手重新设置。

提示“须确认对手球员选择已生效”时，先看原场 `individual-instructions/` 的最新图。左侧有“无、紧逼防守、盯人”和蓝勾，底部有人名，说明已回到指示菜单，即使 OCR 漏读“反攻要员”也不要重选。确认原窗口、对手和当前暂停页一致，把 `MATCH_DIR` 设为这场的目录（上一级比赛目录，不含 `individual-instructions`），先只读现场。

```sh
PYTHONPATH=scripts python3 -B -m coach_tools.individual_instructions --resume "$MATCH_DIR" --peek
```

现场一致才去掉 `--peek` 接着核对姓名和两槽，回场后续跑原比赛命令。若已进入结算，按原场核对赛果，不再请求暂停。

连点只在比赛窗口内推进回放和下一步。所有玩法从我方累计进 3 球起检查官方跳过入口，3 比 2 也检查。脚本核对「跳过比赛」绿勾和游戏的获胜确认条件。只有「请求暂停」或无可用按钮时继续比赛。跳过成功仍需核对正式结算。脚本中断先读最后一张图，别重开一场。

原轮次续跑示例，先把目录换成脚本实际打印的路径。参数必须与原目标一致。

```sh
python3 -B scripts/run_matches.py tour --matches 2 --run-dir .local/runs/原轮次目录
```

只排查旧图时用 `python3 -B scripts/coach_skip.py --image 图片路径`。排查启动看 `.local/launch_runs/`，赛中看轮次的 `individual-instructions/` 和 `coach-advance-*/taps.jsonl`。未知页面或目标窗口变化时先核对现场。

## 遮挡与跨场停止

遇到通知遮挡，先检查前台归属。使用 1280 × 748 游戏窗口时，可选创建空文件 `.local/avoid-notification.enabled`。只在系统通知中心挡住菜单右上角时，脚本尝试暂时左移游戏窗口，复核窗口、按钮图像和点击归属，点一次后恢复原位。它需要系统事件自动化权限。其他应用遮挡或目标变化时停止，先核对现场，避免重复点击。删除该文件可停用。

巅峰连续比赛中要停止推进，在当前巅峰轮次根目录创建 `STOP_TAPS`。控制器在组申请和场间菜单也检查它。确认进程与锁释放，查看官方结算和是否已自动进入下一场。停止点击不能取消游戏已接受的组申请，不能据此推断已结算或可切换账号。
