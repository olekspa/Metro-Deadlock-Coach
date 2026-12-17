"""Map one game-window frame to the common HUD coordinates, before all consumers."""
TARGET = (3840, 2160)


def supported(size):
    if not isinstance(size, (list, tuple)) or len(size) != 2:
        return False
    w, h = size
    return (type(w) is int and type(h) is int and 720 <= h <= 4320
            and abs(w - h * 16 / 9) <= 2)


def normalize(frame):
    import cv2
    import numpy as np
    h, w = frame.shape[:2]
    if (w, h) == TARGET:
        return frame
    if not supported((w, h)):
        # Accept a centered 16:9 game only when both outside strips are
        # genuinely black. A stretched HUD could silently swap identities.
        cw, ch = min(w, round(h * 16 / 9)), min(h, round(w * 9 / 16))
        dx, dy = (w - cw) // 2, (h - ch) // 2
        if not supported((cw, ch)) or max(dx, dy) < 4:
            return frame
        bars = ((frame[:, :dx-1, :3], frame[:, dx+cw+1:, :3]) if dx else
                (frame[:dy-1, :, :3], frame[dy+ch+1:, :, :3]))
        if any(np.max(bar) > 8 for bar in bars):
            return frame
        frame = frame[dy:dy+ch, dx:dx+cw]
    return cv2.resize(frame, TARGET, interpolation=cv2.INTER_CUBIC if h < 2160 else cv2.INTER_AREA)
