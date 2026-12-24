# CrossOver 更新与启动器修复

[安装](setup.md) · [差分工具](../scripts/update_efootball_diff.py)

先在发烧游戏“我的游戏”里使用官方更新。看到“开始游戏”后验证能进大厅。若已有大部分资源，先核实路径和版本，保留现有目录。下面三种情况分开处理。

## 已经安装却显示“立即下载”

1. 确认选对 CrossOver 容器，检查 `drive_c/FeverApps/FOOTBALL/version` 和 `eFootball/Binaries/Win64/eFootballOnline.exe`。前者是资源清单，不能拿里面的数字充当启动器版本。
2. 只读查询当前容器里的启动器登记。示例使用默认容器，若路径不同先改变量。

```sh
bottle="$HOME/Library/Application Support/CrossOver/Bottles/win10"
game="$bottle/drive_c/FeverApps/FOOTBALL"
ls -lh "$game/version" "$game/eFootball/Binaries/Win64/eFootballOnline.exe"
awk '/^\[/{show=index($0, "FeverGames\\\\FeverGamesInstaller\\\\game\\\\61]")} show' "$bottle/user.reg" |
  grep -E '^"(InstallPath|LastInstallPath|StartupPath|StartupParams|VersionCode|UpdateVersionCode|DownloadVersionCode|UpdateFlag)"'
```

3. 在启动器日志 `drive_c/users/crossover/AppData/Local/FeverGames/FeverGamesInstaller/logs/FeverGamesInstallerLog.txt` 中找游戏 61 最后一次安装成功的版本和路径。目标下载版本可能尚未安装。
4. 若登记缺失，优先用启动器定位游戏。需要手动修复时，先确认无任务、正常退出、备份容器或导出相应注册表项，再用 CrossOver 的注册表编辑器检查 `HKCU\Software\FeverGames\FeverGamesInstaller\game\61`。只改已确认错误的值。

| 字段 | 核对依据 |
| --- | --- |
| InstallPath、LastInstallPath | 真实 Windows 安装路径，默认 `C:\FeverApps\FOOTBALL` |
| StartupPath、StartupParams | 日志中的相对路径和参数，历史值为 `eFootball\Binaries\Win64\eFootballOnline.exe` 和 `--start_from_launcher=1` |
| VersionCode、UpdateVersionCode、DownloadVersionCode、UpdateFlag | 区分已装和待更新状态。文件未全部校验时不要把目标版本写成已装版本 |

重开启动器，回查字段、按钮和大厅。异常时恢复备份，不要强制覆盖进度。

## 更新按钮无响应

先看同一时刻的启动器日志，区分网络下载慢与 IPC 初始化卡住。一个旧版 Wine 环境中，ZeroMQ 4.3.5 在回环通信时卡住，系统 TCP 发送缓冲区为 131072 字节。按 [ZeroMQ 的 Wine 说明](https://github.com/zeromq/libzmq/blob/v4.3.5/INSTALL#L57-L65)临时调至 1300000 后，IPCPlugin 初始化并完成原生更新。

只读检查用 `sysctl -n net.inet.tcp.sendspace`。调整会影响整台 Mac 的新连接。仅在症状、依赖版本都匹配，且机主明确同意时，由机主记录原值，临时执行 `sudo sysctl -w net.inet.tcp.sendspace=1300000`，复测后用实际原值恢复。不要写入启动项。

## 仅在原生更新失败时检查差分

用上面查到的完整已安装 VersionCode 替换占位符。首条命令只向网易查询并保存清单。

```sh
python3 -B scripts/update_efootball_diff.py --origin-version '完整已安装版本码' --check
```

检查 `.local/updates/` 的目标版本、文件、操作类型、空间和下载域名。仅支持新增与替换。存在删除或未知操作时回官方启动器。默认使用 win10，其他路径要传 `--root "$game"`。确认已授权更新，正常退出相关进程，核对没有下载或写入后，去掉 `--check` 执行。需要回滚时先按本机策略备份。无备份更新会覆盖原文件，中断后须继续校验或走官方修复。项目与安装目录需在同一卷。

启动器暂时无法正常退出时，将 `--check` 换成 `--stage`，只下载到 `.local/updates/stage/` 并校验，游戏文件保持不变。退出后重新核对已装版本，去掉 `--stage` 安装。工具默认四路下载，断点放在 `.local/updates/partial/`。全部文件通过大小和 MD5 校验后逐个原子替换，最后替换 `version`。中断时可能只完成部分文件，沿用原版本参数续传，遇到不支持续传的响应可加 `--no-resume`。不自动写注册表。最终复查所有目标文件、启动器版本和能否进大厅。
