"""Local matching of the 4K top strip. Run outside capture and speech threads."""

import base64
import json
from pathlib import Path
import sys
from functools import lru_cache

import cv2
import numpy as np

ROOT = Path(__file__).parent / "private/fast/portraits"
CENTERS = [44 + 70 * i for i in range(6)] + [630 + 70 * i for i in range(6)]


@lru_cache(maxsize=1)
def templates():
    out = []
    for index, item in enumerate(
        json.loads((ROOT / "index.json").read_text(encoding="utf-8-sig"))
    ):
        # Optional curated game HUD faces exclude team bars and slot position.
        for hud in ROOT.glob(f"{index}-hud*.png"):
            face = cv2.imread(str(hud))
            if face is not None and face.shape[:2] == (46, 34):
                out.append((item["name"], face))
        card = cv2.imread(str(ROOT / f"{index}-url.png"))
        if card is None:
            continue
        for w in (34, 36, 39, 40, 42):
            scaled = cv2.resize(
                card, (w, round(w * 5 / 3)), interpolation=cv2.INTER_AREA
            )
            out.append((item["name"], scaled[8:-6, 3:-3].copy()))
    return out


def highlight(strip):
    # A blue or amber vertical wash straddles the local portrait. Compare
    # both shoulders against nearby background to reject a colorful hat.
    scores = []
    for i, x in enumerate(CENTERS[:6]):
        sides = [
            strip[:11, x + a : x + b].mean((0, 1)) for a, b in ((-30, -23), (22, 29))
        ]
        outer = [
            strip[:11, x + a : x + b].mean((0, 1)) for a, b in ((-35, -31), (31, 35))
        ]
        diffs = [(s[0] - s[2]) - (o[0] - o[2]) for s, o in zip(sides, outer)]
        if diffs[0] * diffs[1] > 0:
            scores.append((min(abs(v) for v in diffs), i))
    scores.sort(reverse=True)
    if (
        scores
        and scores[0][0] >= 19
        and (len(scores) == 1 or scores[0][0] - scores[1][0] >= 12)
    ):
        return scores[0][1]


def _slot(job):
    index, roi, refs = job
    scores = {}
    for name, template in refs:
        score = cv2.minMaxLoc(cv2.matchTemplate(roi, template, cv2.TM_CCOEFF_NORMED))[1]
        scores[name] = max(score, scores.get(name, -1))
    best = sorted(scores, key=scores.get, reverse=True)
    if len(best) < 2:
        return index, "", None
    name = best[0]
    score = scores[name]
    margin = score - scores[best[1]]
    return (index, name if score >= .72 and margin >= .13 else "",
            [name, round(score, 4), round(margin, 4)])


def read(strip, locked=(), pool=None):
    a = cv2.resize(strip, (1024, 94), interpolation=cv2.INTER_AREA)
    slots = [""] * len(CENTERS)
    candidates = {}
    # Only examine unresolved slots. Never report a lock as fresh evidence.
    refs = templates()
    jobs = [(i, a[:84, x - 26:x + 26], refs) for i, x in enumerate(CENTERS)
            if len(locked) != len(CENTERS) or not locked[i]]
    run = pool.map if pool and len(jobs) > 1 else map
    for i, name, info in run(_slot, jobs):
        slots[i] = name
        if info:
            candidates[str(i)] = info
    slots = [n if slots.count(n) == 1 and n not in locked else "" for n in slots]
    return dict(slots=slots, highlight=highlight(a), candidates=candidates)


if __name__ == "__main__":
    from concurrent.futures import ThreadPoolExecutor
    cv2.setNumThreads(1)
    # Cap CPU contention with the game, including on high-core-count PCs.
    pool = ThreadPoolExecutor(max_workers=2)
    import fast_icons
    from fast_matchup import TipCatalog

    catalog = TipCatalog()
    for line in sys.stdin:
        try:
            packet = json.loads(line)

            def decode(key):
                return cv2.imdecode(
                    np.frombuffer(base64.b64decode(packet[key]), np.uint8),
                    cv2.IMREAD_COLOR,
                )

            result = read(decode("strip"), packet.get("locked", ()), pool) if packet.get("strip") else {}
            if packet.get("scene"):
                scene = decode("scene")
                if scene is not None and scene.shape[:2] == (720, 1920):
                    result["upgrade"] = fast_icons.upgrade_visible(scene)
                    panel = fast_icons.map_pixels(scene[40:680, 1280:])
                    result["alerts"], result["anchors"] = fast_icons.alerts(panel)
                    result["icons"] = fast_icons.observe(panel)
                    import fast_structure_cv
                    result["structures"] = fast_structure_cv.measure(panel, result["icons"])
                    fast_structure_cv.collect(panel, packet)
                    tips = catalog.get()
                    result["tips"] = {
                        i["hero"]: tips[i["hero"]]["tip"]
                        for i in result["icons"]
                        if i["hero"] in tips
                    }
            print(json.dumps(result), flush=True)
        except (cv2.error, OSError, ValueError, KeyError, TypeError):
            print("{}", flush=True)
