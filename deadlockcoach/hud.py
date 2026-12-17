"""Local 4K HUD reader. All coordinates refer to the December 15 profile."""

from itertools import pairwise
from pathlib import Path

import cv2
import numpy as np

PROFILE = Path(__file__).resolve().parents[1] / "private" / "hud.npz"
BOX = dict(
    hp=(890, 1270, 1190, 1600), souls=(220, 1780, 500, 1850), clock=(1830, 30, 2010, 98)
)


def color_mask(roi, low, high):
    # Keep the native BGRA stride. Slicing to BGR forces a packed copy.
    if roi.shape[2] == 4:
        low, high = (*low, 0), (*high, 255)
    return cv2.inRange(roi, low, high)


def digit_mask(frame, field):
    x, y, u, v = BOX[field]
    roi = frame[y:v, x:u]

    def between(low, high):
        return color_mask(roi, low, high)

    if field == "hp":
        regular = between((0, 216, 216), (255, 255, 255))
        critical = between((59, 56, 216), (255, 139, 255))
        return cv2.bitwise_or(regular, critical), 43, 66
    if field == "clock":
        return between((211, 211, 211), (255, 255, 255)), 24, 31
    return between((161, 206, 0), (255, 255, 184)), 40, 49


def glyphs(frame, field, prepared=None):
    mask, lo, hi = digit_mask(frame, field) if prepared is None else prepared
    _, ids, stats, _ = cv2.connectedComponentsWithStats(mask)
    found = []
    for i in np.flatnonzero((stats[:, 3] >= lo) & (stats[:, 3] <= hi)):
        a, t, w, h, n = stats[i]
        if not i or not (lo <= h <= hi and 10 <= w <= 55):
            continue
        if field == "hp" and not (73 <= a <= 221 and 65 <= t <= 215 and w >= 25):
            continue
        crop = (ids[t : t + h, a : a + w] == i).astype("float32")
        found.append(
            (int(a), int(t), cv2.resize(crop, (24, 32), interpolation=cv2.INTER_AREA))
        )
    return sorted(found, key=lambda p: p[0])


def train(examples, path=PROFILE):
    data = {}
    for field, rows in examples.items():
        for idx, (image, label) in enumerate(rows):
            parts = glyphs(image, field)
            if len(parts) != len(label):
                raise ValueError(
                    f"Check {field} calibration row {idx}: {len(parts)} glyphs"
                )
            for j, (_, _, part) in enumerate(parts):
                data[f"{field}_{label[j]}_{idx}_{j}"] = part
    path.parent.mkdir(exist_ok=True)
    np.savez_compressed(path, **data)


def feature(part):
    # Low-frequency shape descriptor. No game pixels in the portable model.
    return cv2.dct(part)[:6, :6].reshape(-1)


class Reader:
    def __init__(self, path=PROFILE):
        self.bank = {}
        with np.load(path, allow_pickle=False) as data:
            for field in BOX:
                keys = [k for k in data if k.startswith(field + "_")]
                self.bank[field] = (
                    [k.split("_")[1] for k in keys],
                    np.stack([data[k] for k in keys]),
                )

    def number(self, frame, field, prepared=None, *, scaled_clock=False):
        parts = glyphs(frame, field, prepared)
        if field == "clock" and parts:
            # The banner can shift the whole clock down. Ignore stray text
            # outside the dominant baseline, reject tied alignments.
            lines = {
                tuple(i for i, p in enumerate(parts) if abs(p[1] - y) <= 2)
                for _, y, _ in parts
            }
            best = max(map(len, lines))
            choices = [indices for indices in lines if len(indices) == best]
            if len(choices) != 1:
                return None
            parts = [parts[i] for i in choices[0]]
        if not parts or len(parts) > 5:
            return None
        if field == "clock" and len(parts) not in (3, 4):
            return None
        if field == "clock":
            # A clipped tens-of-minutes glyph must not turn 10:44 into 0:44.
            if len(parts) == 3 and not 39 <= parts[0][0] <= 58:
                return None
            if any(not 15 <= b[0] - a[0] <= 48 for a, b in pairwise(parts)):
                return None
        if field == "souls":
            # The mint currency symbol shifts with the stock HUD. Reject
            # stray digits and partly segmented balances, including suffixes.
            symbol = color_mask(
                frame[1770:1860, 160:230], (161, 206, 0), (255, 255, 184)
            )
            stats = cv2.connectedComponentsWithStats(symbol)[2][1:]
            anchors = [
                int(x)
                for x, y, w, h, n in stats
                if 20 <= x <= 36
                and 10 <= y <= 16
                and 33 <= w <= 39
                and 68 <= h <= 74
                and 1000 <= n <= 1350
            ]
            if len(anchors) != 1 or abs(parts[0][0] + 13 - anchors[0]) > 5:
                return None
            if any(abs(y - 15) > 2 for x, y, _ in parts):
                return None
            if any(not 20 <= b[0] - a[0] <= 44 for a, b in pairwise(parts)):
                return None
            mask = prepared[0] if prepared is not None else digit_mask(frame, field)[0]
            if (
                np.count_nonzero(mask[10:63, parts[-1][0] + 35 : parts[-1][0] + 82])
                > 130
            ):
                return None
        if field == "hp" and (
            parts[0][0] > 102
            or len(parts) > 4
            or any(
                not 25 <= b[0] - a[0] <= 62 or not -23 <= b[1] - a[1] <= 6
                for a, b in pairwise(parts)
            )
        ):
            return None
        labels, bank = self.bank[field]
        result = ""
        for _, _, part in parts:
            if bank.ndim == 2:
                errors = np.linalg.norm(bank - feature(part), axis=1) / 28
            else:
                errors = np.abs(bank - part).mean(axis=(1, 2))
            best = errors.argmin()
            limit = 0.115 if bank.ndim == 2 else 0.105
            margin = 0.035
            if scaled_clock and field == "clock" and bank.ndim == 2:
                limit, margin = 0.23, 0.08
            if errors[best] > limit or any(
                e < errors[best] + margin and d != labels[best]
                for e, d in zip(errors, labels, strict=True)
            ):
                return None
            result += labels[best]
        if field in ("hp", "souls") and len(result) > 1 and result.startswith("0"):
            return None
        if field == "clock":
            seconds = int(result[-2:])
            return int(result[:-2]) * 60 + seconds if seconds < 60 else None
        return int(result)

    def read(self, frame, *, scaled=False):
        from .display import normalize
        if frame.shape[:2] != (2160, 3840):
            frame = normalize(frame)
            scaled = True
        empty = dict(hp=None, souls=None, clock=None, respawn_banner=None)
        if frame.shape[:2] != (2160, 3840):
            return dict(status="unsupported_size", **empty)
        # Clock and banner are calibrated only with match strips.
        left, right = (cv2.mean(frame[103:141, x : x + 50]) for x in (1720, 2050))
        # Either team can occupy the left side of the scoreboard.
        amber_left = left[2] - left[0] >= 60 and right[0] - right[2] >= 40
        blue_left = left[0] - left[2] >= 40 and right[2] - right[0] >= 60
        if not (amber_left or blue_left):
            hp = self.number(frame, "hp")
            if hp is None:
                return dict(status="unrecognized", **empty)
            return dict(
                status="partial",
                hp=hp,
                souls=self.number(frame, "souls"),
                clock=None,
                respawn_banner=None,
            )
        panel = frame[1596:1650, 1630:2000]
        banner = bool(
            (color_mask(panel, (45, 45, 205), (135, 135, 255)) > 0).mean() > 0.55
        )
        # Team strips also appear during the pre-match countdown.
        clock = self.number(frame, "clock")
        if clock is None and scaled:
            # Small white digits lose stroke weight under resampling.
            # Require a wide runner-up margin and two agreeing masks.
            x, y, u, v = BOX["clock"]
            gray = frame[y:v, x:u, :3].min(axis=2)
            candidates = [Reader.number(self, frame, "clock",
                          (cv2.inRange(gray, lo, 255), 24, 31), scaled_clock=True)
                          for lo in (145, 165, 190, 211, 225)]
            valid = [t for t in candidates if t is not None]
            if len(valid) >= 2 and len(set(valid)) == 1:
                clock = valid[0]
        hp = None if banner else self.number(frame, "hp")
        if hp is None and scaled and not banner:
            x,y,u,v = BOX["hp"]
            roi = frame[y:v, x:u]
            alternatives = []
            for lo in (185, 200, 225):
                mask = cv2.bitwise_or(color_mask(roi, (0, lo, lo), (255,255,255)),
                                      color_mask(roi, (59,56,lo), (255,139,255)))
                value = Reader.number(self, frame, "hp", (mask,43,66))
                if value is not None:
                    alternatives.append(value)
            if len(alternatives) >= 2 and len(set(alternatives)) == 1:
                hp = alternatives[0]
        souls = self.number(frame, "souls")
        if not banner and clock is None and hp is None and souls is None:
            return dict(status="unrecognized", **empty)
        return dict(
            status="experimental",
            clock=clock,
            hp=hp,
            souls=souls,
            respawn_banner=banner,
        )


class AdaptiveReader(Reader):
    """Cache only exact segmentation masks, never frame buffers or stale values."""

    max_age = {"hp": 3, "souls": 2, "clock": 1.0}

    def __init__(self, path=PROFILE):
        super().__init__(path)
        self.cache = {}
        self.skipped = dict.fromkeys(BOX, 0)
        self.decoded = dict.fromkeys(BOX, 0)

    def read(self, frame, stamp=None, *, scaled=False):
        import time

        self.now = time.monotonic() if stamp is None else stamp
        sample = super().read(frame, scaled=scaled)
        if sample["status"] not in ("experimental", "partial"):
            self.cache.clear()
        elif sample["respawn_banner"]:
            self.cache.pop("hp", None)
        return sample

    def number(self, frame, field, prepared=None):
        prepared = digit_mask(frame, field)
        anchor = (
            color_mask(frame[1770:1860, 160:230], (161, 206, 0), (255, 255, 184))
            if field == "souls"
            else None
        )
        saved = self.cache.get(field)
        if saved is not None:
            when, mask, value, old_anchor = saved
            if (
                0 <= self.now - when < self.max_age[field]
                and np.array_equal(mask, prepared[0])
                and (anchor is None or np.array_equal(anchor, old_anchor))
            ):
                self.skipped[field] += 1
                return value
        self.decoded[field] += 1
        value = super().number(frame, field, prepared)
        self.cache[field] = self.now, prepared[0], value, anchor
        return value
