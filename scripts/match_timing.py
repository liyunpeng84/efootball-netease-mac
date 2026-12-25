#!/usr/bin/env python3
"""从保存的比赛记录复算耗时。所有命令仅读取文件。"""

import argparse
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median
from zoneinfo import ZoneInfo


SHANGHAI = ZoneInfo("Asia/Shanghai")


def timeline(points):
    start = previous = points[0][1]
    for label, stamp in points:
        if stamp < previous:
            raise ValueError(f"{label} 的时间早于上一项，请按发生顺序提供原始记录")
        delta = timedelta(seconds=round((stamp - previous).total_seconds()))
        elapsed = timedelta(seconds=round((stamp - start).total_seconds()))
        print(f"  {stamp.astimezone(SHANGHAI):%m-%d %H:%M:%S}  +{delta}  累计 {elapsed}  {label}")
        previous = stamp


def rows(path):
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def elapsed(start, end):
    a, b = (datetime.fromisoformat(s) for s in (start, end))
    if a.utcoffset() is None or b.utcoffset() is None or b < a:
        raise ValueError("起止时间缺少时区或顺序不符")
    return (b-a).total_seconds()


def duration(seconds):
    minutes, s = divmod(round(seconds), 60)
    if minutes >= 60:
        hours, minutes = divmod(minutes, 60)
        return f"{hours} 小时 {minutes} 分 {s:02d} 秒"
    return f"{minutes} 分 {s:02d} 秒" if minutes else f"{s} 秒"


def defense_times(match_dir):
    """Return seconds to the two-slot overview and from there to completion."""
    from coach_tools.individual_instructions import KINDS

    tactics = match_dir / "individual-instructions"
    path = tactics / "progress.json"
    if not path.is_file():
        return None
    data = json.loads(path.read_text())
    if (data.get("phase") != "complete" or data.get("finished_on_result_page")
            or set(data.get("verified", [])) != set(KINDS)):
        return None
    kickoff = data.get("kickoff_evidence")
    overview = data.get("overview_evidence")
    proofs = [kickoff, overview]
    resumed = data.get("resume_evidence")
    if resumed:
        proofs.append(resumed)
    if data.get("pc_defense") or "detail_evidence" in data:
        proofs.extend(data.get("detail_evidence", {}).get(k) for k in KINDS)
    if not all(p and (tactics / p).is_file() for p in proofs):
        return None
    # Early runs saved a manually verified overview under a different event name.
    stamps = {e["image"]: e["time"] for e in rows(tactics / "events.jsonl") if e.get("image") in proofs}
    if kickoff not in stamps or overview not in stamps or (resumed and resumed not in stamps):
        return None
    end = stamps[resumed] if resumed else data["updated_at"]
    return elapsed(stamps[kickoff], stamps[overview]), elapsed(stamps[overview], end)


def action_gaps(paths):
    """Time from a logged input to the next event, never across files."""
    gaps = {}
    for path in paths:
        previous = None
        for item in rows(path):
            if previous and previous.get("event") in {"click", "key"}:
                gap = elapsed(previous["time"], item["time"])
                gaps.setdefault(previous["page"], []).append(gap)
            previous = item
    return gaps


def history(directory):
    config = json.loads((directory / "config.json").read_text(encoding="utf-8"))
    mode = config["mode"]
    if mode not in ("ladder", "challenge") or (mode == "challenge" and config.get("variant", "grouped") != "grouped"):
        raise ValueError("历史日志支持普通天梯和分组挑战")
    times = {}
    for item in rows(directory / "input_events.jsonl"):
        key = (item["seq"], item["action"])
        stamp = datetime.fromisoformat(item["at"])
        if stamp.utcoffset() is None:
            raise ValueError(f"{key} 的输入时间缺少时区")
        if key in times and times[key] != stamp:
            raise ValueError(f"{key} 有多个输入时间")
        times[key] = stamp
    seen = set()
    points = []
    ratings = 0
    for event in rows(directory / "events.jsonl"):
        action = event["action"]
        key = (event["seq"], action)
        if key not in times or key in seen:
            continue
        seen.add(key)
        stamp = times[key]
        screen = event.get("ocr", "").replace(" ", "")
        if mode == "ladder":
            if not points and action == "go" and event.get("completed") == 0 and "教练模式" in screen:
                points.append(("天梯主页首次前往比赛", stamp))
            elif (points and action == "exit_result" and event.get("completed") == len(points)
                  and "积分" in screen and "退出" in screen):
                points.append((f"第 {len(points)} 场官方结算", stamp))
        else:
            if not points:
                points.append(("关卡或清单首次操作", stamp))
            if action == "rating_next":
                ratings += 1
            match = re.search(r"完成挑战(\d+)", screen)
            expected = config["start_group"] + len(points) - 1
            if action == "confirm" and match and int(match.group(1)) == expected:
                points.append((f"官方完成挑战 {expected}", stamp))
                if expected == config["end_group"]:
                    break
    if len(points) < 2 or (mode == "challenge" and len(points) != config["end_group"] - config["start_group"] + 2):
        raise ValueError("缺少起点或完整的官方结算记录，无法计算该段耗时")
    print(directory.name, config.get("event_name", "") if mode == "challenge" else "普通天梯")
    timeline(points)
    if mode == "challenge":
        print(f"  已对齐的赛后评价操作共 {ratings} 次")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    old = commands.add_parser("history", help="用同序号的页面记录和输入日志复算旧轮次")
    old.add_argument("directories", nargs="+", type=Path)
    defense = commands.add_parser("defense", help="用逐场截图和回读时间比较防守设置，精确到 0.1 秒")
    defense.add_argument("directories", nargs="+", type=Path, help="含 individual-instructions 的比赛目录")
    gaps = commands.add_parser("gaps", help="按按钮汇总输入记录到下一事件的间隔（含加载和中断）")
    gaps.add_argument("paths", nargs="+", type=Path, help="同类轮次的 events.jsonl")
    files = commands.add_parser("files", help="按提供的顺序计算原始证据文件最后写入时间的间隔")
    files.add_argument("paths", nargs="+", type=Path)
    files.add_argument("--trigger", type=datetime.fromisoformat, help="带时区的起点时间")
    args = parser.parse_args()
    try:
        if args.command == "history":
            for directory in args.directories:
                history(directory)
        elif args.command == "gaps":
            samples = action_gaps(args.paths)
            if not samples:
                raise ValueError("没有可配对的点击或按键事件")
            for page, values in sorted(samples.items(), key=lambda item: max(item[1]), reverse=True):
                print(f"{page}　{len(values)} 次　中位 {median(values):.2f} 秒　最长 {max(values):.2f} 秒")
        elif args.command == "defense":
            for directory in args.directories:
                times = defense_times(directory)
                if times is None:
                    raise ValueError(f"{directory.name} 缺少已完成的防守回读凭证")
                settings, returning = times
                print(f"{directory.name}　开球确认到双槽回读 {settings:.1f} 秒，"
                      f"返回收尾 {returning:.1f} 秒，合计 {sum(times):.1f} 秒")
        else:
            if args.trigger and args.trigger.utcoffset() is None:
                raise ValueError("--trigger 需要时区，例如 2000-01-01T12:00:00+08:00")
            points = [("实际触发", args.trigger.replace(microsecond=0))] if args.trigger else []
            for path in args.paths:
                written = datetime.fromtimestamp(path.stat().st_mtime, SHANGHAI).replace(microsecond=0)
                points.append((path.name, written))
            print("证据文件最后写入时间（北京时间，按显示的整秒相减）")
            timeline(points)
    except (KeyError, OSError, ValueError) as error:
        print(f"无法复算：{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
