"""Personal elimination indicators on the supported 4K practice HUD."""
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def references():
    import cv2
    root = Path(__file__).parent / "private/fast/portraits"
    return {name: cv2.imread(str(path), 0) for name in ("kill", "assist")
            if (path := root / (name + "-badge.png")).is_file()}


def personal_badge(frame):
    import cv2
    h,w = frame.shape[:2]
    if (w,h) not in ((3840,2160),(1536,864),(1280,720)):
        return None
    # The personal award above the crosshair is independent of the team feed.
    area = frame[round(195*h/864):round(247*h/864),round(825*w/1536):round(1006*w/1536),:3]
    area = cv2.resize(area,(181,52), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(area,cv2.COLOR_BGR2GRAY)
    hits = []
    for role,ref in references().items():
        if ref is None or ref.shape != (16,53):
            continue
        _,score,_,(x,y) = cv2.minMaxLoc(cv2.matchTemplate(gray,ref,cv2.TM_CCOEFF_NORMED))
        if score < (.74 if role=="assist" else .55):
            continue
        b,g,r = cv2.split(area[y:y+16,x:x+53])
        color = (r>145) & (b<115) & ((g>110) if role=="assist" else (g<112))
        if color.sum() >= 40:
            hits.append(role)
    return hits[0] if len(hits)==1 else None


class Awards:
    """Confirm across samples and suppress a lingering badge."""
    def __init__(self):
        self.last_stamp = -1
        self.last_seen = {}
        self.previous = None

    def check(self, frames, state, now):
        earned = None
        for f in frames:
            stamp = f["stamp"]
            if stamp <= self.last_stamp or not 0 <= now-stamp <= 4:
                continue
            self.last_stamp = stamp
            if (f["session"],f["gap"],f["life"]) != (state["session"],state["gaps"],state["events"]):
                continue
            role = f.get("personal_badge")
            if role not in ("kill","assist"):
                continue
            key = (role,f["session"],f["gap"],f["life"])
            if self.previous and self.previous[0]==key and .07 <= stamp-self.previous[1] <= .85:
                if stamp-self.last_seen.get(key,-100)>2.5:
                    earned = (role,f)
                self.last_seen[key] = stamp
            if not self.previous or self.previous[0]!=key or stamp-self.previous[1]>=.07:
                self.previous = key,stamp
        return earned
