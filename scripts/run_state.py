"""Durable progress and evidence for one run of a selected mode."""

import json
import os
import shutil
from datetime import datetime
from pathlib import Path


def now():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


class RunState:
    def __init__(self, directory, *, mode="ladder", target=1, options=None):
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / "progress.json"
        self.events = self.directory / "events.jsonl"
        if self.path.exists():
            self.data = json.loads(self.path.read_text())
            if (self.data.get("schema"), self.data.get("mode"), self.data.get("target"),
                self.data.get("options")) != (1, mode, target, options):
                raise ValueError("原轮次的玩法或目标与本次参数不一致")
        else:
            if any(self.directory.iterdir()):
                raise ValueError("新任务请使用空目录，已有轮次请使用其原目录")
            self.data = dict(schema=1, mode=mode, target=target, started_at=now())
            if options is not None:
                self.data["options"] = options
            self.save("starting")
        self.sequence = len(self.events.read_text().splitlines()) if self.events.exists() else 0

    @property
    def phase(self):
        return self.data["phase"]

    def save(self, phase, **fields):
        data = {**self.data, **fields, "phase": phase, "updated_at": now()}
        temporary = self.path.with_suffix(".tmp")
        with temporary.open("w") as out:
            json.dump(data, out, ensure_ascii=False, indent=2)
            out.write("\n")
            out.flush()
            os.fsync(out.fileno())
        temporary.replace(self.path)
        self.data = data

    def event(self, kind, page, image=None, **details):
        self.sequence += 1
        row = dict(time=now(), phase=self.phase, event=kind, page=page, **details)
        if image is not None and Path(image).is_file():
            name = f"{self.sequence:03d}-{page}.jpg"
            shutil.copyfile(image, self.directory / name)
            row["image"] = name
        with self.events.open("a") as out:
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(f'{row["time"]}  {self.phase}  {kind}  {page}', flush=True)
        return row
