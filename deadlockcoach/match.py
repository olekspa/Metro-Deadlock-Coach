"""Local 4K event candidates and short, match-scoped coaching memory."""

from collections import deque

import cv2
import numpy as np

CENTERS = tuple(start + 176 * i for start in (746, 2202) for i in range(6))


def portrait_mask(frame):
    """Only count desaturated portraits with a central red countdown."""
    if frame.shape[:2] != (2160, 3840):
        return 0
    mask = 0
    for i, x in enumerate(CENTERS):
        patch = frame[56:154, x - 48 : x + 48]
        low, high = (0, 20, 167), (80, 118, 255)
        if patch.shape[2] == 4:
            low, high = (*low, 0), (*high, 255)
        red = cv2.inRange(patch, low, high)
        if cv2.countNonZero(red) < 200:
            continue
        if (np.ptp(patch[::3, ::3, :3], axis=2) < 14).mean() > 0.45:
            mask |= 1 << i
    return mask


def map_candidates(frame):
    """Activity proxy only. A second visual check must establish the play."""
    if frame.shape[:2] != (2160, 3840):
        return ""
    # Keep native channels and shrink before thresholding. Match colored
    # horizontal health fills with dark outlines, not arbitrary dark scenery.
    m = cv2.resize(
        frame[780:2060, 2520:3800], (426, 426), interpolation=cv2.INTER_NEAREST
    )

    def mask(lo, hi):
        if m.shape[2] == 4:
            lo, hi = (*lo, 0), (*hi, 255)
        return cv2.inRange(m, lo, hi)

    gold = mask((0, 155, 190), (130, 255, 255))
    cream = mask((158, 198, 205), (248, 254, 255))
    fills = cv2.bitwise_or(gold, cream)
    dark = mask((0, 0, 0), (54, 54, 54))
    bars = cv2.morphologyEx(fills, cv2.MORPH_OPEN, np.ones((1, 7), np.uint8))
    stats = cv2.connectedComponentsWithStats(bars)[2][1:]
    points = []
    for x, y, w, h, _ in stats.tolist():
        if not (7 <= w <= 23 and 1 <= h <= 4 and 4 <= y < 418):
            continue
        if cv2.countNonZero(dark[y - 3 : y, x : x + w]) < w * 0.55:
            continue
        if cv2.countNonZero(dark[y + h : y + h + 3, x : x + w]) < w * 0.55:
            continue
        points.append((x + w // 2, y))
    if sum(140 < x < 285 and y > 328 for x, y in points) >= 2:
        return "base_check"
    for x, y in points:
        if (
            sum(
                (x - u) ** 2 + (y - v) ** 2 < 57**2 and abs(y - v) > 4
                for u, v in points
            )
            >= 2
        ):
            return "cluster"
    return ""


class Match:
    def __init__(self):
        self.prev = 0
        self.last = None
        self.activity = ""
        self.mask = 0
        self.next_map = 0

    def scan(self, frame, row, now):
        if row.get("clock") is None or row.get("status") != "experimental":
            self.prev = self.mask = 0
            self.last = None
            return
        raw = portrait_mask(frame)
        if self.last is None or now - self.last > 1.5:
            self.prev = 0
            self.activity = ""
        stable = raw & self.prev
        self.prev = raw
        self.last = now
        row["allies_down"] = (stable & 63).bit_count()
        row["enemies_down"] = (stable >> 6).bit_count()
        if (
            row["allies_down"] == 6
            and row.get("hp")
            and row.get("respawn_banner") is False
        ):
            # A living player contradicts a team wipe on the assumed side.
            row.pop("allies_down")
            row.pop("enemies_down")
            row["portraits_conflict"] = True
        if now >= self.next_map:
            self.next_map = now + 3
            self.activity = map_candidates(frame)
        row["map_candidate"] = self.activity
        row["new_casualty"] = bool(stable & ~self.mask)
        self.mask = stable


SWINGS = {
    "lost": (
        "All six allied portraits show timers. Regroup before leaving base.",
        "Six timers. We really made the respawn screen a team activity. Reset together. No solo revenge tour.",
    ),
    "won": (
        "All six enemies down. Check the fastest objective your wave can reach.",
        "SIX down! If you start farming boxes now I’m gonna lose it. Push the closest open objective!",
    ),
    "outnumbered": (
        "Several allies down. Defend together and wait for respawns.",
        "Look at those damn death timers. Back up. Don’t volunteer to be the next one.",
    ),
    "advantage": (
        "Several opponents down. Push with your team and check the nearest objective.",
        "Numbers advantage! Get the wave moving. What can we take before they respawn?",
    ),
    "both": (
        "Both teams are down. Plan the next defense.",
        "Everybody’s dead. Beautiful. Check who respawns first before calling the next push.",
    ),
}


def swing(row):
    a, b = row.get("allies_down", 0), row.get("enemies_down", 0)
    if a == b == 6:
        return "both"
    if a == 6:
        return "lost"
    if b == 6:
        return "won"
    if a >= 3 and a - b >= 2:
        return "outnumbered"
    if b >= 3 and b - a >= 2:
        return "advantage"


class Memory:
    def __init__(self):
        self.history = deque(maxlen=12)
        self.last_swing = None
        self.swing_time = -100
        self.kills = 0
        self.deaths = 0
        self.recent_kill = -100
        self.pressure_until = -1

    def remember(self, t, key):
        self.history.append((t, key))
        if key == "kill":
            self.kills += 1
            self.recent_kill = t
        if key == "death":
            self.deaths += 1
        if key in (
            "gank",
            "fight",
            "base_defense",
            "walker_defense",
            "guardian_defense",
            "rift",
            "mid_fight",
            "push_base",
        ):
            self.pressure_until = t + 12

    def team(self, row, tone, now):
        key = swing(row)
        if key is None:
            self.last_swing = None
            return
        if self.last_swing == key or now - self.swing_time < 5:
            return
        if key in ("advantage", "won") and (
            row.get("respawn_banner") or not row.get("hp")
        ):
            return
        self.last_swing = key
        self.swing_time = now
        self.remember(row["clock"], key)
        return SWINGS[key][int(tone == "rage")]
