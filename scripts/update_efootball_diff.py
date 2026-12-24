#!/usr/bin/env python3
import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path

from runtime_paths import ROOT

UPDATES = ROOT / "updates"


DEFAULT_ROOT = (
    Path.home()
    / "Library/Application Support/CrossOver/Bottles/win10/drive_c/FeverApps/FOOTBALL"
)
HEADERS = {
    "User-Agent": "FeverGamePlatform",
    "channel": "mkt-ma172-official",
    "cv": "w1.18.36.32",
    "locale": "zh_Hans",
}


def log(message: str) -> None:
    print(time.strftime("[%Y-%m-%d %H:%M:%S]"), message, flush=True)


def md5_file(path: Path) -> str:
    digest = hashlib.md5()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fetch_diff(origin_version: str) -> dict:
    query = urllib.parse.urlencode(
        {"app_id": "61", "origin_version_code": origin_version}
    )
    url = (
        "https://loadingbaycn.webapp.163.com/app/v1/file_distribution/"
        f"main_content_difference?{query}"
    )
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def inside(root, relative):
    path = root / relative.replace("\\", "/")
    if not relative or ":" in relative or root.resolve() not in path.resolve().parents or path.is_symlink():
        raise ValueError(f"清单路径越界: {relative!r}")
    return path


def write_install_script_files(root: Path, install_script: dict) -> None:
    for item in install_script.get("write_local_file", []):
        rel = item["path"].lstrip("/\\").replace("\\", "/")
        target = inside(root, rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(item.get("value", ""), encoding="utf-8")


def verified(path: Path, item: dict) -> bool:
    return (
        path.exists()
        and path.stat().st_size == int(item["size"])
        and md5_file(path) == item["md5"].lower()
    )


def download_one(root: Path, item: dict, no_resume: bool = False) -> tuple[str, str]:
    rel_path = item["path"].replace("\\", "/")
    target = inside(root, rel_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    if verified(target, item):
        return rel_path, "already-current"

    url = urllib.parse.urlsplit(item["url"])
    if url.scheme != "https" or url.hostname != "ma172.gdl.netease.com":
        raise ValueError("请核实新下载域名")
    if not re.fullmatch("[A-Fa-f0-9]{32}", item["md5"]):
        raise ValueError("清单缺少有效的 MD5")
    tmp = inside(UPDATES, f"partial/{item['md5']}/{rel_path}.download")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    # no_resume: discard any partial file so curl issues a fresh full request (HTTP 200)
    # instead of a Range request (HTTP 206), which this CDN throttles heavily.
    if no_resume and tmp.exists():
        tmp.unlink()
    elif tmp.exists() and tmp.stat().st_size > int(item["size"]):
        tmp.unlink()

    cmd = [
        "curl",
        "-L", "--proto", "=https", "--globoff",
        "--fail",
        "--retry",
        "20",
        "--retry-delay",
        "3",
        "--retry-all-errors",
        "--connect-timeout",
        "20",
    ]
    if not no_resume:
        cmd += ["--continue-at", "-"]
    cmd += ["--silent", "--show-error", "-o", str(tmp), item["url"]]
    subprocess.run(cmd, check=True)

    if tmp.stat().st_size != int(item["size"]):
        raise RuntimeError(f"{rel_path} size mismatch after download")
    actual_md5 = md5_file(tmp)
    if actual_md5 != item["md5"].lower():
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"{rel_path} md5 mismatch: {actual_md5}")

    os.replace(tmp, target)
    return rel_path, "updated"


def main() -> int:
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="只查询并保存清单")
    mode.add_argument("--stage", action="store_true", help="只下载校验，不改游戏目录")
    parser.add_argument("--origin-version", required=True)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument(
        "--no-resume",
        action="store_true",
        help="fresh full download (HTTP 200) instead of throttled Range resume",
    )
    args = parser.parse_args()

    root = args.root.expanduser()
    manifest = fetch_diff(args.origin_version)
    if manifest.get("code") != 200:
        raise RuntimeError(f"unexpected response: {manifest}")

    data = manifest["data"]["main_content"]
    version = data["version_code"]
    files = [item for item in data["files"] if item.get("op") in (1, 2)]
    expected_total = sum(int(item["size"]) for item in files)

    if not re.fullmatch(r"[A-Za-z0-9_.-]+", version):
        raise ValueError("清单版本格式异常")
    UPDATES.mkdir(exist_ok=True)
    manifest_path = UPDATES / f"efootball_update_manifest_{version}.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    log(f"origin: {args.origin_version}")
    log(f"target version: {version}")
    log(f"files: {len(files)}, total: {expected_total / (1024 ** 2):.1f} MiB")
    log(f"manifest saved: {manifest_path}")

    if args.check:
        return 0
    if any(i.get("op") not in (1, 2) for i in data["files"]):
        raise ValueError("发现其他操作，请用官方启动器更新")
    if not files:
        return 0
    if not (root / "version").is_file() or root.stat().st_dev != UPDATES.stat().st_dev:
        raise ValueError("请核对游戏根目录和 version 文件，原子替换要求与项目在同一卷")

    stage = inside(UPDATES, "stage")
    pending = [item for item in files if not verified(inside(root, item["path"]), item)]
    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = [pool.submit(download_one, stage, item, args.no_resume) for item in pending]
        for future in concurrent.futures.as_completed(futures):
            rel_path, status = future.result()
            done += 1
            log(f"{done}/{len(pending)} {status}: {rel_path}")

    if args.stage:
        log("staged only; game files unchanged")
        return 0

    for item in sorted(pending, key=lambda i: i["path"].lower() == "version"):
        source = inside(stage, item["path"])
        target = inside(root, item["path"])
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(source, target)

    write_install_script_files(root, data.get("install_script", {}))
    log("diff update complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
