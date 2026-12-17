"""Bounded practice sampling for local Codex requests."""

import math
import msvcrt
import threading
import time
from collections import deque
from contextlib import contextmanager
from copy import deepcopy
from itertools import pairwise
from pathlib import Path

from windows_capture import WindowsCapture

from .analysis import last_respawn

DEMO = [
    (29, 880),
    (33, 832),
    (36, 538),
    (37, 424),
    (41, 142),
    (44, None),
    (45, None),
    (55, 880),
]


@contextmanager
def exclusive(path: Path, label: str):
    path.parent.mkdir(exist_ok=True)
    with path.open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise SystemExit(f"A {label} session is already running.") from exc
        yield


def p95(values):
    values = sorted(values)
    return round(values[math.ceil(0.95 * len(values)) - 1], 2) if values else None


class Session:
    def __init__(self, hz=1):
        self.ttl = max(0.75, 1.5 / hz)
        self.lock = threading.RLock()
        self.reset("idle")

    def reset(self, mode):
        with self.lock:
            self.mode = mode
            self.frames = deque(maxlen=900)
            self.last = None
            self.fight = {}
            self.health = deque(maxlen=100)
            self.timing = deque(maxlen=150)
            self.banner = False
            self.confirm = 0
            self.count = 0
            self.size = None
            self.events = 0
            self.last_clock = None
            self.gaps = 0
            self.coverage = dict.fromkeys(("hp", "clock", "souls", "respawn_banner"), 0)
            self.callbacks = deque(maxlen=150)

    def push(self, row, now, ms=0):
        with self.lock:
            if (
                self.mode == "practice"
                and self.last is not None
                and now - self.last >= self.ttl
            ):
                self.confirm = 0
                self.frames.clear()
                self.health.clear()
                self.gaps += 1
                # A missing frame is not proof of a respawn. Keep the latch
                # until HP is visible again to avoid double counting a death.
            if row["clock"] is not None:
                old = self.last_clock
                if old is not None and old > row["clock"] + 2:
                    size = self.size
                    self.reset(self.mode)
                    self.size = size
                self.last_clock = row["clock"]
            for field in self.coverage:
                self.coverage[field] += int(row.get(field) is not None)
            if row.get("hp") is None or row.get("respawn_banner"):
                self.health.clear()
            else:
                while self.health and now - self.health[0][0] > 5.25:
                    self.health.popleft()
                self.health.append((now, row["hp"]))
            self.last = now
            self.frames.append(row)
            self.timing.append((now, ms))
            self.count += 1
            self.confirm = self.confirm + 1 if row["respawn_banner"] else 0
            if self.confirm == 2 and not self.banner:
                self.banner = True
                self.events += 1
                fight = last_respawn(list(self.frames))
                # Keep a compact trail with the first and last values in each second.
                samples = fight.get("samples", [])
                fight["samples"] = [
                    p
                    for i, p in enumerate(samples)
                    if i == 0
                    or i == len(samples) - 1
                    or p["clock"] != samples[i - 1]["clock"]
                    or p["clock"] != samples[i + 1]["clock"]
                ]
                self.fight = fight
            if row["respawn_banner"] is False and row["hp"] is not None:
                if self.banner and self.fight:
                    self.fight["hp_visible_again"] = row["clock"]
                self.banner = False

    def snapshot(self):
        with self.lock:
            age = time.monotonic() - self.last if self.last is not None else None
            current = (
                self.mode == "practice" and age is not None and 0 <= age < self.ttl
            )
            available = current or self.mode in ("demo", "screenshots")
            latest = self.frames[-1] if available and self.frames else None
            hz = 0
            if len(self.timing) > 1 and self.timing[-1][0] > self.timing[0][0]:
                hz = (len(self.timing) - 1) / (self.timing[-1][0] - self.timing[0][0])
            recent = None
            if current and len(self.health) > 1:
                stamp, peak = max(self.health, key=lambda sample: sample[1])
                if peak == self.health[-1][1]:
                    stamp, peak = self.health[0]
                recent = dict(hp=peak, seconds=round(self.last - stamp, 2))
            readable = (
                latest
                and latest["status"] in ("experimental", "partial")
                and (
                    any(latest.get(k) is not None for k in ("hp", "clock", "souls"))
                    or latest.get("respawn_banner")
                )
            )
            return dict(
                recent_hp=recent,
                receiving=current,
                banner_confirmed=bool(self.banner and self.confirm >= 2),
                coverage=dict(self.coverage),
                gaps=self.gaps,
                reader_p95_ms=p95(ms for _, ms in self.timing),
                callback_p95_ms=p95(self.callbacks),
                interval_p95_ms=p95(
                    (b[0] - a[0]) * 1000 for a, b in pairwise(self.timing)
                ),
                ttl_ms=int(self.ttl * 1000),
                size=self.size,
                mode=self.mode,
                live=bool(current and readable),
                sample=self.count,
                age_ms=round(age * 1000) if age is not None else None,
                observation=latest,
                events=self.events,
                last_respawn=deepcopy(self.fight),
                delivered_hz=round(hz, 1) if current else 0,
                reader_ms=round(self.timing[-1][1], 2) if self.timing else None,
            )


def attach(hwnd, hz, callback, closed, *, borderless=False):
    if not hwnd:
        raise ValueError("No game window")
    cap = WindowsCapture(
        window_hwnd=hwnd,
        cursor_capture=False,
        draw_border=False if borderless else None,
        minimum_update_interval=round(1000 / hz),
    )

    @cap.event
    def on_frame_arrived(frame, control):
        callback(frame.frame_buffer)

    @cap.event
    def on_closed():
        closed()

    return cap, cap.start_free_threaded()
