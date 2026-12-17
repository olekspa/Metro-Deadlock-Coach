"""Bounded storage for opt-in calibration. Never recurse or follow links."""

import json
import re
import time
from pathlib import Path

PRIVATE = Path(__file__).resolve().parents[1] / "private"
IMAGE = re.compile(r"(\d{4})(?:-map\.jpg|\.jpg|-(?:hp|clock|wallet|banner)\.png)")
MARK = ".coach-calibration-v1"


def safe(root):
    root = Path(root)
    return (
        root.parent == PRIVATE
        and root.is_dir()
        and not root.is_symlink()
        and not root.is_junction()
        and root.resolve().parent == PRIVATE.resolve()
        and not PRIVATE.is_symlink()
        and not PRIVATE.is_junction()
    )


def register(root):
    if not safe(root) or not re.fullmatch(r"bot-\d{6}(?:-\d{6})?", root.name):
        raise ValueError("Invalid calibration directory")
    (root / MARK).touch(exist_ok=False)


def trim(root, finished=False, limit=96 * 1024**2, frames=120):
    if not safe(root) or not (root / MARK).is_file():
        return 0
    groups = {}
    for p in root.iterdir():
        m = IMAGE.fullmatch(p.name)
        if m and not p.is_symlink() and p.is_file():
            groups.setdefault(int(m[1]), []).append(p)
    kept = removed = 0
    for rank, n in enumerate(sorted(groups, reverse=True)):
        files = groups[n]
        size = sum(p.stat().st_size for p in files)
        if not finished and rank < frames and kept + size <= limit:
            kept += size
            continue
        for p in files:
            try:
                p.unlink(missing_ok=True)
                removed += 1
            except PermissionError:
                pass
    return removed


def finish(root):
    if not safe(root) or not (root / MARK).is_file():
        return
    log = root / "samples.jsonl"
    if log.is_file() and not log.is_symlink():
        counts = dict(frames=0, hp=0, clock=0, souls=0)
        with log.open() as src:
            for line in src:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(row, dict):
                    continue
                counts["frames"] += 1
                for k in ("hp", "clock", "souls"):
                    counts[k] += int(row.get(k) is not None)
        summary = PRIVATE / "last-calibration.json"
        if not summary.is_symlink():
            summary.write_text(json.dumps(counts))
            log.unlink()
    trim(root, finished=True)
    if any(IMAGE.fullmatch(p.name) for p in root.iterdir()):
        return
    for name in ("finished", "stop", MARK):
        p = root / name
        if not p.is_symlink() and p.is_file():
            p.unlink()
    if not any(root.iterdir()):
        root.rmdir()


def recover():
    for root in PRIVATE.glob("bot-*"):
        if (
            safe(root)
            and re.fullmatch(r"bot-\d{6}(?:-\d{6})?", root.name)
            and (root / MARK).is_file()
            and not (root / MARK).is_symlink()
        ):
            log = root / "samples.jsonl"
            stamp = log if log.exists() else root / MARK
            if (
                root / "finished"
            ).exists() or time.time() - stamp.stat().st_mtime > 3600:
                finish(root)
