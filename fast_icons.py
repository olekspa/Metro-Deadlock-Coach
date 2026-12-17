"""Local minimap measurements for the supported 4K profile, in the vision worker only."""

import json
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from fast_locator import position_at

ROOT = Path(__file__).parent / "private/fast/portraits"

Y, X = np.mgrid[-16:17, -16:17]
kernel = (
    (X * X + Y * Y >= 13**2)
    & (X * X + Y * Y <= 16**2)
    & (Y > -13)
    & ((X < 6) | (Y < 6))
).astype("float32")


def icons(m):
    b, g, r = cv2.split(m)
    for side, mask in [
        ("enemy", (r > 155) & (g < 118) & (b < 110)),
        ("ally", (r > 185) & (g > 185) & (b > 145)),
    ]:
        score = (
            cv2.matchTemplate(mask.astype("float32"), kernel, cv2.TM_CCORR)
            / kernel.sum()
        )
        used = []
        centers = np.argwhere(
            (score > 0.45) & (score == cv2.dilate(score, np.ones((15, 15), np.uint8)))
        )
        for v, u in centers:
            x, y = int(u + 16), int(v + 16)
            if y < 22 or y > 425:
                continue
            bar = m[y - 21 : y - 11, x - 11 : x + 11]
            if (bar.max(2) < 65).mean(1).max() < 0.7:
                continue
            if any(abs(x - i) < 10 and abs(y - j) < 10 for i, j in used):
                continue
            used.append((x, y))
            yield x, y, side

    # Stacked markers often lose the circle but retain the yellow bar,
    # black border and red shoulders. A bar is a search hint, never identity.
    hp = ((r > 184) & (g > 148) & (b < 108)).astype(np.uint8)
    for left, top, width, height, _ in cv2.connectedComponentsWithStats(hp)[2][1:]:
        if not (
            7 <= width <= 28 and 1 <= height <= 5 and 22 < left < 470 and 75 < top < 390
        ):
            continue
        x, y = int(left) + 11, int(top) + 14
        bar = m[y - 18 : y - 9, x - 11 : x + 11]
        if (bar.max(2) < 80).mean(1).max() < 0.6:
            continue
        shoulder = m[y - 12 : y + 10, x - 16 : x + 17]
        sb, sg, sr = cv2.split(shoulder)
        if ((sr > 150) & (sg < 120) & (sb < 125)).sum() < 55:
            continue
        yield x, y, "enemy"


@lru_cache(maxsize=1)
def bank():
    names = []
    refs = []
    for i, item in enumerate(
        json.loads((ROOT / "index.json").read_text(encoding="utf-8-sig"))
    ):
        im = cv2.imread(str(ROOT / f"{i}-small.png"), -1)
        if im is None or im.ndim != 3 or im.shape[2] != 4:
            continue
        for w in (24, 27, 30):
            tile = cv2.resize(im, (w, w), interpolation=3)
            crop = tile[w // 2 - 10 : w // 2 + 10, w // 2 - 10 : w // 2 + 10]
            names.append(item["name"])
            refs.append(crop)
    if len(refs) < 6:
        raise ValueError("Insufficient minimap assets")
    refs = np.array(refs)
    mask = (
        np.repeat(refs[:, :, :, 3:] > 160, 3, axis=3)
        .reshape(len(refs), -1)
        .astype("float32")
    )
    a = refs[:, :, :, :3].reshape(len(refs), -1).astype("float32")
    a = (a - (a * mask).sum(1, keepdims=True) / mask.sum(1, keepdims=True)) * mask
    a /= np.maximum(1, np.linalg.norm(a, axis=1, keepdims=True))

    return names, mask, a


def match(m, x, y, radius=2):
    names, mask, a = bank()

    b = (
        np.array(
            [
                m[y + j - 10 : y + j + 10, x + i - 10 : x + i + 10]
                for j in range(-radius, radius+1)
                for i in range(-radius, radius+1)
            ]
        )
        .reshape((2*radius+1)**2, -1)
        .astype("float32")
    )

    def dot(k, v):
        return k @ v.T

    scores = dot(a, b) / np.sqrt(
        np.maximum(1, dot(mask, b * b) - dot(mask, b) ** 2 / mask.sum(1, keepdims=True))
    )
    scores = scores.reshape(-1, 3*len(b)).max(1)
    return [
        (names[i * 3], round(float(scores[i]), 2)) for i in scores.argsort()[-2:][::-1]
    ]


def map_pixels(panel):
    if panel.shape == (512, 512, 3):
        return panel
    return cv2.resize(panel[:, :, :3], (512, 512), interpolation=cv2.INTER_AREA)


def observe(panel):
    m = map_pixels(panel)
    people = {}
    ambiguous = set()
    for x, y, side in icons(m):
        (name, s), (_, second) = match(m, x, y)
        # Overlapping rings and partial bars shift the estimated center.
        # Only rescue the original winner with a stronger independent margin.
        if 0.48 <= s < 0.65 and s - second >= 0.08:
            (wide, score), (_, runner) = match(m, x, y, radius=5)
            if wide == name and score >= 0.70 and score - runner >= 0.16:
                s, second = score, runner
        if s < 0.65 or s - second < 0.12:
            continue
        if name in people:
            old = people[name]
            if side != old["team"] or abs(old["x"] - x) > 6 or abs(old["y"] - y) > 6:
                ambiguous.add(name)
            continue
        people[name] = dict(hero=name, team=side, **position_at(m, x, y))
    return [v for n, v in people.items() if n not in ambiguous]


def alerts(panel):
    # A flash is a red halo around a visible friendly colored diamond.
    # Do not infer an attacker or remaining structure HP.
    m = map_pixels(panel)
    yy, xx = np.mgrid[-36:37, -36:37]
    annulus = (xx**2 + yy**2 >= 23**2) & (xx**2 + yy**2 <= 34**2)
    diamond = (abs(xx) + abs(yy) >= 10) & (abs(xx) + abs(yy) <= 18)
    answer = []
    anchors = {}
    for x, y in (
        (140, 359),
        (256, 329),
        (406, 363),
        (103, 294),
        (284, 290),
        (442, 296),
    ):
        b, g, r = cv2.split(m[y - 36 : y + 37, x - 36 : x + 37].astype(np.int16))
        red = (r > 90) & (r > g * 1.85) & (r > b * 1.75)
        pulse = red[annulus].mean() >= 0.48 and all(
            red[annulus & sector].mean() > 0.22
            for sector in (xx > 0, xx < 0, yy < 0, yy > 0)
        )
        masks = {
            "blue": (b > 145) & (g > 135) & (r < 115),
            "green": (g > 105) & (g > r + 25) & (g > b + 35),
            "yellow": (r > 180) & (g > 135) & (b < 120),
        }
        for lane, mask in masks.items():
            if mask[diamond].mean() > 0.32 and (lane == "blue") == (x in (256, 284)):
                anchors.setdefault(lane, []).append(x)
                if pulse:
                    answer.append(lane)
    return sorted(set(answer)), anchors


def upgrade_visible(scene):
    """Green HOLD [TAB] TO UPGRADE AN ABILITY banner in the 1280x720 view."""
    if scene.shape[0] != 720 or scene.shape[1] < 1280:
        return False
    b, g, r = cv2.split(scene[613:636, 520:760, :3].astype(np.int16))
    green = (g > 125) & (g - r > 55) & (g - b > 25)
    # Require both green wings, the neutral keycap, and dark text.
    return bool(
        green[:, :48].mean() > 0.68
        and green[:, 90:].mean() > 0.65
        and green[:, 52:80].mean() < 0.35
        and (g[:, 52:80] > 110).mean() > 0.55
        and 0.035 < (g[:, 90:] < 95).mean() < 0.28
    )
