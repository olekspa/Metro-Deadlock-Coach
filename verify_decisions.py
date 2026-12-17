"""Synthetic HUD fixture for offline tests."""
import base64, time
import cv2
import numpy as np

def frame(step, kind, *, constant_hp=False):
    a = np.full((720, 1280, 3), 38, np.uint8)

    def label(text, x, y, color=(245, 245, 245)):
        cv2.putText(a, text, (x, y), 0, 1.1, color, 3)

    label(f"05:{20 + step * 2}", 570, 58)
    hp = 800 if constant_hp or kind == "quiet" else 800 - step * 170
    label(f"HP {hp}", 92, 660)
    if kind != "quiet":
        cv2.rectangle(a, (470, 170), (545, 500), (120, 110, 110), -1)
        label("COVER", 430, 145)
        label("ALLY", 90, 360, (50, 235, 50))
        for y in (250, 380, 510):
            label("ENEMY", 1040, y, (45, 45, 255))
    x = (
        230
        if kind in ("quiet", "hud")
        else (230 + step * 320 if kind == "advance" else 870 - step * 320)
    )
    label("YOU", x, 355)
    cv2.circle(a, (x + 30, 380), 17, (255, 210, 80), -1)
    return {
        "clock": 320 + step * 2,
        "hp": hp,
        "jpeg": base64.b64encode(cv2.imencode(".jpg", a)[1]).decode(),
    }
