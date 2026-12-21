"""Keep the working set beside the checkout, independent of the caller's cwd."""
import fcntl
import os
from contextlib import contextmanager
import tempfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent / ".local"
ROOT.mkdir(mode=0o700, exist_ok=True)
if ROOT.is_symlink():
    raise ValueError(".local 不能是符号链接")
for folder in ("tmp", "runs"):
    path = ROOT / folder
    if path.is_symlink():
        raise ValueError(f"{path} 不能是符号链接")
    path.mkdir(exist_ok=True)
tempfile.tempdir = os.environ["TMPDIR"] = str(ROOT / "tmp")
os.environ["CLANG_MODULE_CACHE_PATH"] = str(ROOT / "tmp/clang")
os.environ["SWIFT_MODULECACHE_PATH"] = str(ROOT / "tmp/swift")

name_file = ROOT / "team.txt"
TEAM = name_file.read_text(encoding="utf-8").strip() if name_file.is_file() else "我方"


@contextmanager
def exclusive(path):
    with path.open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def run_path(value):
    path = Path(value).resolve()
    if ROOT / "runs" not in path.parents:
        raise ValueError("请使用项目 .local/runs/ 下的路径")
    return path
