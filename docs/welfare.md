# 查进度与领取福利

[首页](../README.md) · [环境准备](setup.md) · [PC 比赛](pc.md) · [本地读屏](../README.md#本地读屏)

大神和易球可以各自使用。先约定目标，例如“只查还有什么可领”“只领免费资金包”或“查官方观赛进度”。未指定兑换范围时只查。每次操作都重新核对应用、角色、商品和可用次数。

## 先检查占用

大神正常退出途中如果进程路径短暂消失，脚本会再查一次原 PID。只有确认进程已消失才按退出处理。路径仍异常时先核对窗口和进程归属，不能据此强退。

```sh
lsof .local/GAME_CONTROL.lock
pgrep -fl 'run_matches\.py|coach_advance\.py|mobile\.py|league\.py|challenge\.py|dashen_ios\.py|android_welfare\.py'
python3 -B scripts/game_power.py status
```

锁文件可以长期存在。进程、前台窗口、其他任务状态和最后一条记录要一起看。福利和手游跨步骤操作不会一直持锁。有人使用就等，遇到中断先确认属于哪一轮。不要按进程名批量退出。

## 查赛果与续跑

在 `.local/runs/` 找到原轮次，看 `progress.json`、最后一条 `events.jsonl` 和结算图。巅峰按组结算和剩余名额核对。开球、申请、等待时长均不能证明完成。对账无误后用原参数加 `--run-dir` [接续比赛](pc.md)。只查进度无需打开应用。

## 网易大神用 PlayCover

1. `python3 -B scripts/dashen_ios.py open` 后用 `read` 读取文字。需要时用 `open --fit` 恢复 1478 × 860。确认实况足球圈，避开名称带 Online 的其他圈。
2. 打开“玩必备”，用 `hub` 查签到，待签到才用 `sign`，再查一次。用 `wallet` 查人品值与任务，`video` 查视频福利。依据可见计数和领取回执判断，不能用等待时长推算。
3. 短视频看实际完成条数。观赛从官方直播进入，返回福利中心核对各档时长、已完成状态和可领取按钮。每日档位和每周观赛分开核对。上下滚动查看完整任务列表，尤其是积分任务标题下的第一行。周观赛显示“已完成 2700/2700”只表示时长达标。若同一行右侧仍有“领奖励”，按授权点击并核对积分增量与按钮状态。
4. 兑换前核对卡片、价格、库存、次数、余额和授权。金币卡会换位置，按面额找同一张卡。“每周限兑 0/1”表示还没兑，剩余 0 件时不能兑。断线先查获奖记录。关闭可跳过的登录邀请、推广下载和充值提示，返回原卡核对并继续。领取结束且本轮独占时，运行 `python3 -B scripts/dashen_ios.py close` 先退出大神，再[退出空闲的 PlayCover](mobile.md#退出手游和-playcover)。若还有其他任务或正在安装应用，改用 `close-app` 只退大神。核对两个进程再汇报。

### 大神启动超时

1. 先用 `python3 -B scripts/dashen_ios.py read` 复核。已有窗口就恢复前台。只有进程时用 `pgrep -x godlike_iOS` 找 PID，结合 `scripts/coach_tools/window_info` 查隐藏窗口和系统提示。
2. 若系统明确提示“应用程序网易大神无法打开”且错误码为 -10670，核对只有“好”后关闭该提示。别让它留在其他应用上方。非必要授权点取消，回到原入口。必须授权时先找已有可用路径。
3. 确认本轮独占、已获终止授权、启动确实卡死且没有窗口时，运行 `python3 -B scripts/dashen_ios.py recover PID`，将 PID 换成上一步的数字。脚本先请求退出，超时再发 TERM，仍未退出才发 KILL。每次发信号前复核路径、启动时间、唯一进程和窗口。旧进程退出后重开一次并读屏。核对领取记录再接续，别重复兑换。若仍失败，查新的报错，不循环重启。

## 易球用 BlueStacks Air

```sh
python3 -B scripts/android_welfare.py open
python3 -B scripts/android_welfare.py read
python3 -B scripts/android_welfare.py tap 福利
python3 -B scripts/android_welfare.py read
```

确认顶部选中“实况足球”。核对签到和余额。用 `scroll down` 翻页，逐个查看详情，`back` 返回。卡片重排后重新读取。可按需查每日资金包、周金币礼包、月礼包、经纪人和经验值等。预览可能省略混合道具，进详情读完所有内容，再按物品、G 单价、总预算和份数筛选。确认回执、余额与剩余份数后再处理下一项。确认没有其他任务或 ADB 客户端在使用后退出蓝叠。安卓大神和 WebView 是旧版兼容工具。易球不需要调整渲染设置。
