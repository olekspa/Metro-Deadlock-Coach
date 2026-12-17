"""Local Deadlock minimap landmarks, normalized to 512 square. No model calls."""

import cv2
import numpy as np

# Left, middle, right from the student's perspective. Outer rail colors can swap.
POSITIONS = {
    "our_walker": ((140, 359), (256, 329), (406, 363)),
    "enemy_walker": ((157, 136), (313, 172), (425, 144)),
    "our_guardian": ((103, 294), (284, 290), (442, 296)),
    "enemy_guardian": ((127, 205), (285, 211), (469, 209)),
}
Y, X = np.mgrid[-36:37, -36:37]
D = abs(X) + abs(Y)
R = X * X + Y * Y
RING = (R >= 23**2) & (R <= 34**2)
SECTORS = [RING & sector for sector in (X > 0, X < 0, Y > 0, Y < 0)]


def colors(m):
    b, g, r = cv2.split(m.astype(np.int16))
    return {
        "green": (g > 103) & (g > r + 23) & (g > b + 28),
        "blue": (b > 145) & (g > 135) & (r < 115),
        "yellow": (r > 178) & (g > 134) & (b < 125),
        "enemy": (r > 147) & (r > g * 1.65) & (r > b * 1.65),
    }


def dots(mask):
    stats = cv2.connectedComponentsWithStats(mask.astype("uint8"))[2][1:]
    return [
        (int(x + w // 2), int(y + h // 2))
        for x, y, w, h, a in stats
        if 4 <= w <= 10 and 4 <= h <= 10 and 15 <= a <= 78
    ]


def measure(panel, icons=()):
    if panel.shape[:2] != (512, 512):
        panel = cv2.resize(panel, (512, 512), interpolation=cv2.INTER_AREA)
    masks = colors(panel)
    b, g, r = cv2.split(panel.astype(np.int16))
    halo = (r > 90) & (r > g * 1.85) & (r > b * 1.75)
    troops = {
        "our": dots(masks["enemy"]),
        "enemy": dots((r > 195) & (g > 178) & (b > 132) & (r > b + 18)),
    }
    result = {}
    for group, points in POSITIONS.items():
        side, kind = group.split("_")
        walker = kind == "walker"
        band = (D >= 12) & (D <= 17) if walker else D <= 10
        border = (D >= 23) & (D <= 27) if walker else (D >= 16) & (D <= 19)
        for idx, (x, y) in enumerate(points):
            patch = np.s_[y - 36 : y + 37, x - 36 : x + 37]
            possible = (
                ("enemy",)
                if side == "enemy"
                else (("blue",) if idx == 1 else ("green", "yellow"))
            )
            color = max(possible, key=lambda c: masks[c][patch][band].mean())
            m = masks[color][patch]
            strength = m[band].mean()
            # A damaged diamond loses fill from above. Require the distinctive
            # lower wedges, not just a health bar or enemy portrait in the ROI.
            lower = band & (Y >= 3)
            shape = strength > 0.65 or (m[lower].mean() > 0.73 and strength > 0.27)
            clean = m[border].mean() < 0.19
            if walker:
                shape = shape and m[D <= 6].mean() < 0.3
            near = any((h["x"] - x) ** 2 + (h["y"] - y) ** 2 < 29**2 for h in icons)
            red = halo[patch]
            pulse = (
                side == "our"
                and red[RING].mean() > 0.48
                and all(red[s].mean() > 0.22 for s in SECTORS)
            )
            # The pulsing overlay and JPEG chroma bleed can mask the top
            # of the diamond. Only relax this for a strong all-around flash.
            if walker and pulse and red[RING].mean() > 0.8:
                shape = shape or (
                    strength > 0.44
                    and m[lower].mean() > 0.66
                    and m[D <= 6].mean() < 0.2
                )
            if not shape or not clean:
                continue
            wave = (
                sum(
                    18**2 <= (u - x) ** 2 + (v - y) ** 2 <= 45**2
                    for u, v in troops[side]
                )
                >= 2
            )
            if near and not pulse and strength < 0.75:
                continue
            result[group + "_" + str(idx)] = {
                "color": color,
                "signal": "attacked" if pulse else "wave" if wave else "standing",
            }
    return result


def collect(panel, packet):
    """Opt-in game-window minimap crops only. At most one every 3 game seconds."""
    import os
    import re
    from pathlib import Path

    if os.getenv("COACHMETRO_COLLECT_MAPS") != "1":
        return
    session = packet.get("session", "")
    t = packet.get("clock")
    if (
        not re.fullmatch("[a-zA-Z0-9_-]{1,80}", session)
        or type(t) is not int
        or not 0 <= t < 5400
    ):
        return
    try:
        directory = Path("private/fast") / ("maps-" + session)
        directory.mkdir(parents=True, exist_ok=True)
        if not any((directory / f"{i}-map.jpg").exists() for i in range(t - 2, t + 1)):
            cv2.imwrite(
                str(directory / f"{t}-map.jpg"), panel, [cv2.IMWRITE_JPEG_QUALITY, 92]
            )
    except (OSError, cv2.error):
        pass
