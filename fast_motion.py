"""Local motion triage only. No recognition or speech decisions."""

import cv2
import numpy as np


class Motion:
    def __init__(self):
        self.previous = None
        self.anchor = None
        self.last = None

    def update(self, image, stamp, clock):
        # Exclude top scores, bottom abilities, side panels and minimap.
        cur = cv2.resize(
            image[108:588, 160:840, :3], (170, 120), interpolation=cv2.INTER_AREA
        )
        cur = cv2.cvtColor(cur, cv2.COLOR_BGR2GRAY)
        before, last = self.previous, self.last
        self.previous, self.last = cur, (stamp, clock)
        if (
            last is None
            or not 0 < stamp - last[0] < 1.1
            or not 0 <= clock - last[1] <= 2
        ):
            self.anchor = None
            return None
        # A movement must survive a second sample. One-frame effects disappear.
        anchor, self.anchor = self.anchor, None
        if anchor is not None:
            return "movement" if localized(anchor, cur) else None
        if localized(before, cur):
            self.anchor = before
        return None


def localized(a, b):
    delta = cv2.absdiff(a, b)
    mask = delta > 32
    count = np.count_nonzero(mask)
    if count < 28 or count > 0.42 * mask.size:
        return False
    if count > 0.035 * mask.size:
        # Subtract a coherent camera translation. Ignore cuts and turbulent views.
        (dx, dy), confidence = cv2.phaseCorrelate(
            a.astype(np.float32), b.astype(np.float32)
        )
        if confidence < 0.18 or abs(dx) > 50 or abs(dy) > 30:
            return False
        x, y = round(dx), round(dy)
        h, w = a.shape
        before = a[max(0, -y) : min(h, h - y), max(0, -x) : min(w, w - x)]
        after = b[max(0, y) : min(h, h + y), max(0, x) : min(w, w + x)]
        aligned = cv2.absdiff(before, after) > 36
        if np.count_nonzero(aligned) > 0.18 * aligned.size:
            return False
        mask = aligned
    # Scattered compression noise cannot trigger a coaching request.
    return bool(
        cv2.boxFilter(
            mask.astype(np.uint8), cv2.CV_16U, (10, 10), normalize=False
        ).max()
        >= 25
    )


class MapMotion:
    """Look for persistent local color changes, never infer hero identities."""

    def __init__(self):
        self.anchor = self.candidate = self.last = None

    def update(self, crop, stamp, clock):
        grid = cv2.resize(crop[:, :, :3], (96, 96), interpolation=cv2.INTER_AREA)
        last = self.last
        self.last = stamp, clock
        if (last is None or not 0 < stamp - last[0] < 1.1
                or not 0 <= clock - last[1] <= 2):
            self.anchor, self.candidate = grid, None
            return False
        delta = cv2.absdiff(grid, self.anchor)
        mask = (delta.max(axis=2) > 55).astype(np.uint8)
        if mask.sum() > 900 or stamp - last[0] > 1:
            self.anchor, self.candidate = grid, None
            return False
        clusters = cv2.boxFilter(mask, cv2.CV_16U, (6, 6), normalize=False) >= 9
        if self.candidate is not None and np.any(self.candidate & clusters):
            self.anchor, self.candidate = grid, None
            return True
        self.candidate = clusters
        return False
