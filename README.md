# 网易国服《实况足球》Mac 助手

`efootball-netease-mac` 面向网易运营的中国大陆版《实况足球 ONLINE》端游和《实况足球》手游。国际服的登录、活动和界面布局不在本项目的适配范围内。

用 CrossOver 跑 PC 教练赛，用 PlayCover 操作 iOS 手游与网易大神，用 BlueStacks Air 查易球成名福利。脚本读窗口、识别文字、记录官方结算，AI 负责核对界面、衔接步骤和处理中断。

**先选一条路线。** 只用其中一端就只装这一端。账号、游戏包和截图由使用者自行准备。非官方项目，请遵守游戏及活动规则。

| 想做什么 | 从这里开始 | 能自动做到哪一步 |
| --- | --- | --- |
| 在 Mac 安装、更新端游，修复“立即下载” | [安装](docs/setup.md) · [更新与修复](docs/update.md) | 先查版本，按需校验差分，注册表人工核对 |
| 踢一场天梯、巡回到指定分数、查巅峰名额 | [PC 比赛手册](docs/pc.md) | 按指定目标进场、结算、退出，可选双防守和晋级选卡 |
| [手游巡回赛](docs/mobile.md#巡回赛)、挑战、[队套超级联赛](docs/mobile.md#队套超级联赛) | [启动、遮挡和续跑](docs/mobile.md#启动与中断恢复) · [退出手游和 PlayCover](docs/mobile.md#退出手游和-playcover) | 启动置前、按文字点按钮、比对比赛时钟、[三球跳过](docs/mobile.md#三球跳过)，识别[客场待结算](docs/mobile.md#客场待结算时怎么继续)并核对采购余额 |
| 查比赛进度、接着踢 | [轮次与续跑](docs/welfare.md#查赛果与续跑) | 读已有记录，核对结算，按原目标续跑 |
| 网易大神签到、查人品值、短视频与观赛奖励 | [大神](docs/welfare.md#网易大神用-playcover) | 定位实况足球圈，核对计数与领取状态 |
| 易球成名 Club 签到、查资金包、金币和道具礼包 | [易球](docs/welfare.md#易球用-bluestacks-air) | 按物品、价格和份数筛选，经授权再领 |

## 复制给能操作本机的 AI

用本机 AI 打开 `efootball-netease-mac` 文件夹，粘贴下面这段话，把最后一句换成你的目标。首次使用建议保留只读检查。

```text
请在 efootball-netease-mac 项目根目录工作，目标是网易国服。先读 README.md、AGENTS.md，再按目标只读对应手册。
若有 .local/README.md，先核对本机配置、轮次和授权。所有截图、日志、临时文件只放 .local/。
自动截图按本地读屏步骤处理，必要时直接看原图。
先查同机占用和已有进度，避免重复比赛或兑换。登录交给我，未知页面停下来，别猜坐标。
本次只检查 PC 教练赛的依赖、权限和启动路径，告诉我缺什么。不要开游戏或操作账号。
```

## 第一次运行

按[环境准备](docs/setup.md)装好 Python、Pillow 和 Swift。在仓库根目录执行以下命令。测试不会发起比赛。

```sh
make test
python3 -B scripts/run_matches.py --help
python3 -B scripts/game_power.py status
```

先核对界面语言、窗口尺寸和本人队名，再试一场。运行中保留桌面前台，避免切换窗口。游戏改版、OCR 误读、网络中断都可能需要人工接手。

## 目录与贡献

- [scripts](scripts/) 放命令和 Swift 源码，[modes](scripts/modes/) 放比赛规则，[coach_tools](scripts/coach_tools/) 放窗口、识别和防守操作。
- [tests](tests/) 放离线测试。原图回放用例单独放在本机 .local/tests/，有样本时自动追加运行。新增识别规则请补一组模拟文字和坐标，先跑 `make test`。
- `.local/` 只在本机使用，包含配置、赛报、缓存和原始凭证。反馈问题只贴打码后的错误和复现步骤。提交前看 `git diff --cached`，不要强制添加被忽略的文件。

采用 [MIT 许可](LICENSE)。游戏、应用、商标及其资源归各自权利人所有。

## 本地读屏

PC、手游和福利共用这套步骤。用户发来的图片照常查看。自动截图原件留在本机，脚本继续用原分辨率识别和点击。登录、验证码和协议页面不截图。

1. 先读本轮进度、最新事件和脚本返回的文字。能判断就继续，等待期间不用逐帧把图发进对话。
2. 需要补读时先运行第一条命令。输出每行是左上角 x、y、宽、高和文字，单位为原图像素。只需核对一个数字或按钮时用第二条。需要判断布局时用第三条。

```sh
shot=".local/runs/轮次/截图.png"  # 替换成实际文件
python3 -B scripts/screen_read.py "$shot"
python3 -B scripts/screen_read.py "$shot" --crop 100 80 320 120
python3 -B scripts/screen_read.py "$shot" --preview
```

3. 后两条只输出预览路径。用看图工具打开返回的文件，同一路径无需反复发送。预览最长边 960 像素，不放大小图。文字模糊、颜色或图标难辨、识别矛盾时直接看原图。点击前用最新原图和窗口坐标重新核对，不能直接使用预览坐标。
4. 按[原轮次续跑](docs/welfare.md#查赛果与续跑)。每场结算、领取和中断都记录结果与下一步。对话压缩后重新读取账本，按回执去重。只有截图路径无法证明已领奖。

工具依赖[本机安装步骤](docs/setup.md)里的 Pillow 和 Vision OCR。只读取项目 `.local/runs/`、`.local/launch_runs/` 和 `.local/tmp/` 内的图片，预览放在 `.local/tmp/`。不改变原图和比赛逻辑。
