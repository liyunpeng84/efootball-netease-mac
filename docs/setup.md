# 在 Mac 上准备环境

[返回首页](../README.md) · 以下命令从仓库根目录执行。中文窗口、Apple 芯片 Mac 为基准。支持情况取决于游戏版本和显示设置。

## 共用工具

用 `xcode-select -p` 和 `swiftc --version` 检查开发工具。缺少时用 `xcode-select --install`，跟进安装到工具可用，仅系统要求输入管理员凭据时由本人输入。准备 Python 3.9 或以上版本。已能导入 Pillow 的环境可直接执行最后两行。

```sh
mkdir -p .local/tmp
export TMPDIR="$PWD/.local/tmp"
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install --no-cache-dir -r requirements.txt
make test
scripts/coach_tools/mactl check
```

第二次开终端先激活同一虚拟环境。编译得到窗口查询、鼠标键盘、Vision OCR 和手游控制四个工具。权限检查只读状态。若显示未授权，请在系统设置的隐私与安全性中确认实际执行工具的辅助功能和屏幕录制权限。首次用菜单退出还可能需要允许自动化。换宿主应用后重新检查。

## PC 端游

1. 安装 [CrossOver](https://www.codeweavers.com/crossover)。新装可用名为 `win10` 的 Windows 10 64 位容器。已有可用容器先保留。
2. 从[网易发烧游戏](https://fever.163.com/)下载安装程序，在该容器内安装。通过启动器安装[实况足球 ONLINE](https://skol.163.com/)。默认路径为 `C:\FeverApps\FOOTBALL`。先进入大厅，再退出重开验证。
3. 确认快捷方式 `~/Applications/CrossOver/网易发烧游戏.app`。不同路径核对 [game_power.py](../scripts/game_power.py) 开头的常量，更新脚本另用 `--root` 指向实际游戏目录。启动器卡住看[更新与修复](update.md)。
4. 采用窗口模式，助手等比缩小后的预览需为 1120 × 655。将比赛中显示的本人队名写到 `.local/team.txt`，单行纯文本，供客场和冠军赛识别。队名或队徽变化要重新核对主客方。
5. 执行 `python3 -B scripts/game_power.py status`。确认无占用后，按 [PC 手册](pc.md)试一场。先验证结算和退出，再安排连续任务。

## iOS 手游与网易大神

从 [PlayCover 发布页](https://github.com/PlayCover/PlayCover/releases)安装，按[导入说明](https://docs.playcover.io/getting_started/download_ipa)使用有权使用且来源可信、符合要求的 IPA。在应用库用加号分别导入手游和大神。核对包名 `com.netease.pes`、`com.netease.godlike`。仓库不提供安装包或客户端补丁。

建议先用 iPad 横屏，关闭冲突的键鼠映射。由本人登录，验证进入大厅、正常退出和重开。首屏黑屏先看音频初始化，登录后转圈先查资源下载和路径问题。旧版曾遇到两种不同故障，安装成功不保证能开赛。保留可用版本，不覆盖存档。操作见 [手游](mobile.md) 和 [大神](welfare.md)。

## 安卓易球成名 Club

安装 [BlueStacks Air](https://www.bluestacks.com/mac)，在模拟器内从可信渠道安装易球成名 Club，由本人登录。使用蓝叠自带的 hd-adb。核对模拟器设置中的本机 ADB 端口，示例只连接回环地址。不要开放到外网。

```sh
adb=/Applications/BlueStacks.app/Contents/MacOS/hd-adb
"$adb" connect 127.0.0.1:5555
"$adb" -s 127.0.0.1:5555 shell pm path com.Netease.BetaFanClub
```

应看到目标包路径。若端口不同，先核对 [android_welfare.py](../scripts/android_welfare.py) 的 SERIAL。不要对未确认身份的设备执行点击。
