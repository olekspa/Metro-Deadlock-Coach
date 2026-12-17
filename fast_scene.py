"""One requested game-window frame. The JPEG lives only in a short-lived Windows mapping."""

import base64
import json
import mmap
import secrets
import time
from contextlib import suppress

SIZE = 1024 * 1024


def eligible(state):
    row = state.get("observation") or {}
    return (
        state.get("mode") == "practice"
        and state.get("live") is True
        and not (state.get("coach") or {}).get("connected")
        and row.get("respawn_banner") is False
        and type(row.get("clock")) is int
    )


def mapping(nonce):
    return mmap.mmap(-1, SIZE, tagname="Local\\FastCoach-" + nonce)


def offer(frame, token, row, private, stamp, motion=None):
    request = private / "fast-scene.request"
    if (
        not request.exists()
        or row.get("respawn_banner") is not False
        or type(row.get("clock")) is not int
    ):
        return
    import cv2

    try:
        session, nonce, expiry = request.read_text().split()
        if (
            session != token
            or len(nonce) != 32
            or not nonce.isalnum()
            or not 0 < float(expiry) - time.monotonic() <= 1.4
            or frame.shape[:2] != (2160, 3840)
        ):
            return
        with mapping(nonce) as buf:
            if buf[:32] != nonce.encode():
                return
            small = cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA)
            # Same game frame and timestamp. Enlarge the existing map ROI
            # from native pixels, never from the downsampled scene.
            map_crop = frame[780:2060, 2520:3800]
            panel = cv2.resize(map_crop, (640, 640), interpolation=cv2.INTER_AREA)
            panel = cv2.copyMakeBorder(panel, 40, 40, 0, 0, cv2.BORDER_CONSTANT)
            combined = cv2.hconcat([small, panel])
            ok, jpeg = cv2.imencode(".jpg", combined, [cv2.IMWRITE_JPEG_QUALITY, 86])
            if not ok:
                return
            signal = motion.update(small, stamp, row["clock"]) if motion else None
            map_change = False
            if motion is not None:
                from fast_motion import MapMotion
                if not hasattr(motion, "map_motion"):
                    motion.map_motion = MapMotion()
                map_change = motion.map_motion.update(panel[40:680], stamp, row["clock"])
            from deadlockcoach.scenes import feed_visible

            feed = None
            if motion is not None:
                from fast_feed import FeedEdge

                if not hasattr(motion, "feed_edge"):
                    motion.feed_edge = FeedEdge()
                roi = frame[438:536, :800] if feed_visible(frame) else None
                if motion.feed_edge.ready(roi, stamp):
                    ok_feed, crop = cv2.imencode(
                        ".jpg", frame[400:780, :1000], [cv2.IMWRITE_JPEG_QUALITY, 96]
                    )
                    if ok_feed:
                        feed = crop
            ok_strip, strip = cv2.imencode(".jpg", frame[:236, 640:3200], [cv2.IMWRITE_JPEG_QUALITY, 88])
            roster = strip if ok_strip else None
            if len(jpeg) + (0 if feed is None else len(feed)) + (0 if roster is None else len(roster)) > SIZE - 2048:
                roster = None
            lane_crop = None
            if row["clock"] <= 480:
                ok_lane, detail = cv2.imencode(".jpg", frame[360:1340, 910:2930],
                                               [cv2.IMWRITE_JPEG_QUALITY, 87])
                if ok_lane and len(jpeg) + (0 if feed is None else len(feed)) + (0 if roster is None else len(roster)) + len(detail) < SIZE-2048:
                    lane_crop = detail
            from fast_locator import locate
            from fast_badges import personal_badge
            badge = personal_badge(frame)
            position = locate(panel[40:680])
            # Keep images binary until the consumer actually needs base64.
            # Publish the ready byte only after all writes have completed.
            images = (jpeg, feed, roster, lane_crop)
            sizes = [0 if image is None else image.nbytes for image in images]
            header = json.dumps([stamp, row["clock"], row.get("hp"), signal,
                                 map_change, position, badge, sizes]).encode() + b"\n"
            length = len(header) + sum(sizes)
            if length > SIZE - 36:
                return
            buf[36:36+len(header)] = header
            offset = 36 + len(header)
            for image, size in zip(images, sizes):
                if size:
                    buf[offset:offset+size] = image
                    offset += size
            buf[32:36] = length.to_bytes(4, "little")
            buf[0] = 0
    except (OSError, ValueError, cv2.error):
        return


def unpack_scene(buf, length, session):
    end = 36 + length
    if not 0 < length <= SIZE - 36:
        return None
    split = buf.find(b"\n", 36, end)
    if split < 0:
        return None
    stamp, clock, hp, motion, change, position, badge, sizes = json.loads(buf[36:split])
    offset = split + 1
    if (not isinstance(sizes, list) or len(sizes) != 4 or
            any(type(n) is not int or n < 0 for n in sizes) or
            not sizes[0] or offset + sum(sizes) != end):
        return None
    frame = dict(session=session, stamp=stamp, clock=clock, hp=hp, motion=motion,
                 map_change=bool(change), map_panel=True, position=position, personal_badge=badge)
    for key, n in zip(("jpeg", "feed", "roster_strip", "lane_crop"), sizes):
        frame[key] = base64.b64encode(buf[offset:offset+n]).decode("ascii") if n else None
        offset += n
    return frame


def worker_frame(frame, *, strip=False, lane=False):
    """Drop unused encoded images from a worker copy, preserving replay."""
    out = frame.copy()
    out.pop("feed", None)
    if not strip:
        out.pop("roster_strip", None)
    if not lane:
        out.pop("lane_crop", None)
    return out


def request_scene(state, private, atomic_text, timeout=1.3):
    if not eligible(state):
        return None
    nonce = secrets.token_hex(16)
    request = private / "fast-scene.request"
    deadline = time.monotonic() + timeout
    with mapping(nonce) as buf:
        buf[:32] = nonce.encode()
        try:
            atomic_text(request, f"{state['session']} {nonce} {deadline}")
            while time.monotonic() < deadline:
                if buf[0] == 0:
                    length = int.from_bytes(buf[32:36], "little")
                    return unpack_scene(buf, length, state["session"])
                time.sleep(0.01)
        except (ValueError, OSError, RuntimeError):
            return None
        finally:
            with suppress(OSError):
                if nonce in request.read_text():
                    request.unlink()
    return None


def same_life(scene, state):
    # Plain single-shot captures may lack replay metadata.
    return (scene.get("session") == state.get("session")
            and ("life" not in scene or scene["life"] == state.get("events"))
            and ("gap" not in scene or scene["gap"] == state.get("gaps")))


def fresh(scene, state):
    if not scene or not eligible(state):
        return False
    return (
        same_life(scene, state)
        and 0 <= time.monotonic() - scene["stamp"] < 1.5
        and abs(state["observation"]["clock"] - scene["clock"]) <= 1
    )


def identity_question(question):
    import re
    q = " ".join(re.findall(r"[a-z]+", question.lower()))
    return bool(re.fullmatch(
        r"(?:(?:hey|bro|coach|metro|okay|so|tell me|do you know|can you tell me) )*"
        r"(?:(?:what|which) (?:hero|character|champion) (?:am i|i am|i m|do i|i) (?:play|playing|using|on)"
        r"|who (?:am i|i am|i m) playing(?: as)?|who s my hero|what(?: s| is) my (?:hero|character))"
        r"(?: right now| now| bro| please)*", q))


def visual_question(question):
    import re

    if identity_question(question) or re.search(r"\b(team|friendly|ally|roster|hero|character|champion|playing as|abilities)\b", question, re.I):
        return True

    if re.search(r"\b(laning|leaning against|lanemates?|lane mates?|lane partners?|matchup|opponents?|rotations?|teammates?|allies|everyone|everybody|missing|minimap|flank|grouping|split|group up|positions?)\b", question, re.I):
        return True
    return bool(
        re.search(
            r"\b(see|screen|look|map|where|which way|side|left|right|lane|creeps?|wave|tower|guardian|walker|bridge|buff|push|rotate|fight|gank|safe|now|here|there|they|enemy|enemies|hp|health|souls|clock|doing|going on|what should|what do i|can i|should i|what.s happening)\b",
            question,
            re.IGNORECASE,
        )
    )


def practice_state():
    """Wait out a brief unreadable HUD. Never substitute a previous observation."""
    from codex_coach import read_state

    state = read_state()
    session = state.get("session")
    deadline = time.monotonic() + 8
    while (
        not state.get("live")
        and state.get("mode") in ("practice", "stale", "invalid")
        and time.monotonic() < deadline
    ):
        time.sleep(0.1)
        state = read_state()
        if (
            session
            and state.get("session") != session
            and state.get("mode") != "invalid"
        ):
            return {"mode": "stopped", "live": False}
    return state
