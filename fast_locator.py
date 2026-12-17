"""Local 3840x2160 minimap reader. Coordinates normalized to a 512 square."""

import cv2
import numpy as np


def locate(panel):
    m = cv2.resize(panel[:, :, :3], (512, 512), interpolation=cv2.INTER_AREA)
    b, g, r = cv2.split(m)
    ring = ((g > 145) & (cv2.subtract(g, r) > 50) & (cv2.subtract(g, b) > 28)).astype(
        np.uint8
    )
    # The black pupil is dashed with a bright green reflection. Locate the
    # annulus independently of touching health bars and map decorations.
    yy, xx = np.ogrid[-12:13, -12:13]
    d = xx * xx + yy * yy
    kernel = ((d >= 36) & (d <= 90)).astype(np.float32)
    # The enclosing square must contain at least as many green pixels
    # as the ring. Compute the expensive correlation only in that region.
    count = cv2.boxFilter(ring, cv2.CV_16U, (19, 19), normalize=False)
    x, y, w, h = cv2.boundingRect(cv2.compare(count, int(.81 * kernel.sum()), cv2.CMP_GT))
    if not w:
        return None
    u, v = max(0, x-12), max(0, y-12)
    roi = np.s_[v:y+h+12, u:x+w+12]
    score = cv2.filter2D(ring[roi], cv2.CV_32F, kernel / kernel.sum())
    # Exclude synthetic reflections at the artificial crop boundary.
    score[:y-v] = 0
    score[y-v+h:] = 0
    score[:, :x-u] = 0
    score[:, x-u+w:] = 0
    core = cv2.blur(cv2.max(cv2.max(b[roi], g[roi]), r[roi]), (5, 5))
    window = np.ones((9, 9), np.uint8)
    nearby = cv2.dilate(score, window)
    # A cropped FFT can round equally strong peaks differently. Use
    # the original full-frame tie break only for ambiguous positions.
    probable = (score > .81) & (core < 82) & (nearby-score < 1e-5)
    ys, xs = np.where(probable)
    if len(xs) > 1 or (len(xs) and score[ys[0], xs[0]] != nearby[ys[0], xs[0]]):
        full = cv2.filter2D(ring, cv2.CV_32F, kernel / kernel.sum())
        score = full[roi]
        ys, xs = np.where((score > .81) & (core < 82) &
                          (score == cv2.dilate(full, window)[roi]))
    candidates = []
    for x, y in zip((xs+u).tolist(), (ys+v).tolist()):
        if min(x, y, 511 - x, 511 - y) >= 13 and not any(
            abs(x - a) + abs(y - b) < 6 for a, b in candidates
        ):
            candidates.append((x, y))
    if len(candidates) != 1:
        return None
    return position_at(m, *candidates[0])


def position_at(m, x, y):
    zone = (
        ("top", "middle", "bottom")[y * 3 // 512]
        + "-"
        + ("left", "center", "right")[x * 3 // 512]
    )
    result = dict(x=x, y=y, zone=zone, lane=None)
    if y >= 425 and 182 <= x <= 328:
        result["zone"] = "home base"
        return result
    if y < 90 or y > 405:
        return result
    # Outside lanes swap sides between factions. Read the rail colors locally.
    routes = (
        ((256, 400), (256, 325), (292, 283), (313, 173), (313, 110)),
        ((205, 399), (140, 358), (103, 294), (85, 230), (157, 135)),
        ((307, 399), (406, 362), (442, 295), (467, 212), (424, 143)),
    )

    def separation(path):
        q = np.array(path, dtype=float)
        u = q[1:] - q[:-1]
        v = np.array([x, y]) - q[:-1]
        f = np.clip((u * v).sum(1) / (u * u).sum(1), 0, 1)
        return np.linalg.norm(v - u * f[:, None], axis=1).min()

    dist = [separation(path) for path in routes]
    side = int(np.argmin(dist))
    if dist[side] > 24 or sorted(dist)[1] - dist[side] < 12:
        return result
    if side == 0:
        result["lane"] = "blue"
    else:
        # Compare the two persistent outer Walker diamonds before counting
        # rail pixels. The player's green eye can overpower a thin yellow rail.
        def diamond(cx, cy):
            b, g, r = cv2.split(
                m[cy - 19 : cy + 20, cx - 19 : cx + 20].astype(np.int16)
            )
            yy, xx = np.mgrid[-19:20, -19:20]
            ring = (abs(xx) + abs(yy) >= 11) & (abs(xx) + abs(yy) <= 17)
            if ((r > 177) & (g > 135) & (b < 128))[ring].mean() > 0.45:
                return "yellow"
            if ((g > 105) & (g > r + 24) & (g > b + 35))[ring].mean() > 0.45:
                return "green"

        colors = (diamond(140, 359), diamond(406, 363))
        if set(colors) == {"yellow", "green"}:
            result["lane"] = colors[side - 1]
            return result
        a, bottom = (70, 180) if side == 1 else (370, 470)
        roi = m[280:384, a:bottom]
        yellow = cv2.countNonZero(cv2.inRange(roi, (0, 151, 196), (144, 255, 255)))
        green = cv2.countNonZero(cv2.inRange(roi, (0, 119, 48), (101, 238, 171)))
        if max(yellow, green) > 140 and max(yellow, green) > 2 * min(yellow, green):
            result["lane"] = "yellow" if yellow > green else "green"
    return result
