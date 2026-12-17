"""Codex local commands. Practice captures the game. Coach adds opt-in scene analysis and Codex audio."""

import argparse
import json
import math
import os
import secrets
import sys
import threading
import time
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PRIVATE = ROOT / "private"
STATE = PRIVATE / "practice.json"
STOP = PRIVATE / "stop.txt"
MODEL = ROOT / "digits.npz"
PREFS = PRIVATE / "tone.txt"


def selected_tone():
    try:
        value = PREFS.read_text().strip()
    except (OSError, UnicodeError):
        return "rage"
    return value if value in ("rage", "dry", "calm") else "rage"


def atomic_text(path, text):
    temp = path.with_name(f"{path.name}.{secrets.token_hex(6)}.tmp")
    try:
        temp.write_text(text, encoding="utf8")
        for _ in range(8):
            try:
                temp.replace(path)
                return
            except PermissionError:
                time.sleep(0.01)
        raise RuntimeError(f"Cannot update {path.name}")
    finally:
        temp.unlink(missing_ok=True)


def stopping(token):
    try:
        return STOP.read_text(encoding="utf8").strip() == token
    except (OSError, UnicodeError):
        return False


def talk_enabled(token):
    try:
        return (PRIVATE / "talk.txt").read_text(encoding="utf8").strip() == token
    except (OSError, UnicodeError):
        return False


def publish(state, token, scenes=None, reason=None):
    snapshot = state.snapshot()
    snapshot["stop_reason"] = reason
    if scenes is not None:
        snapshot["coach"] = dict(
            talk_enabled=scenes.talk,
            mic_active=scenes.mic_active and snapshot["mode"] == "practice",
            mic_frames=scenes.mic_frames,
            mic_overflows=scenes.mic_overflows,
            conversation=scenes.conversation,
            connected=scenes.enabled and snapshot["mode"] == "practice",
            audio_frames=scenes.audio,
            recent_events=list(scenes.summary),
            scenes_captured=scenes.count,
            automatic_scenes=scenes.automatic,
            scenes_remaining=max(0, scenes.MAX_FRAMES - scenes.count),
            scenes_sent=scenes.sent,
            scenes_verified=scenes.verified,
            visual_cues=scenes.visual_calls,
            vision_disabled=scenes.vision_disabled,
            vision_error=scenes.vision_error,
            scenes_rejected=scenes.rejected,
            scenes_skipped=scenes.skipped,
            scenes_expired_or_suppressed=scenes.expired,
            last_scene_ms=scenes.last_scene_ms,
            muted=scenes.muted,
            speech_requests=scenes.speech_requests,
            output_frames=scenes.output_frames,
            underflows=scenes.underflows,
            dropped=scenes.dropped,
            audio_error=scenes.audio_error,
            audio_health=scenes.audio_health,
            kill_checks=bool(scenes.player),
        )
    snapshot.update(observer_pid=os.getpid(), observer_parent_pid=os.getppid(), session=token, published=time.time(), tick=time.monotonic())
    atomic_text(STATE, json.dumps(snapshot))


def read_state():
    # A Windows sharing violation during atomic publication can be transient.
    for attempt in range(3):
        info = _read_snapshot()
        if info.get("mode") != "invalid" or attempt == 2:
            return info
        time.sleep(0.012)


def _read_snapshot():
    try:
        info = json.loads(STATE.read_text(encoding="utf8"))
        if not isinstance(info, dict) or not isinstance(info.get("session"), str):
            raise ValueError
        if info["mode"] not in ("practice", "waiting", "stopped"):
            raise ValueError
        age = info["age_ms"]
        elapsed = time.monotonic() - info.pop("tick")
        wall = time.time() - info["published"]
        ttl = info.get("ttl_ms", 750)
        if not 0 < ttl <= 1500 or not all(math.isfinite(v) for v in (elapsed, wall)):
            raise ValueError
        if age is not None:
            if type(age) is not int or age < 0:
                raise ValueError
            info["age_ms"] = age + round(max(0, elapsed, wall) * 1000)
        if type(info.get("live")) is not bool or type(info.get("sample")) is not int:
            raise ValueError
        if info["live"]:
            row = info["observation"]
            if not isinstance(row, dict) or row.get("status") not in (
                "experimental",
                "partial",
            ):
                raise ValueError
            if any(
                v is not None and (type(v) is not int or v < 0)
                for v in (row.get("clock"), row.get("hp"), row.get("souls"))
            ):
                raise ValueError
            if (
                row.get("respawn_banner") is not None
                and type(row["respawn_banner"]) is not bool
            ):
                raise ValueError
        if "coach" in info and not isinstance(info["coach"], dict):
            raise ValueError
    except FileNotFoundError:
        return dict(live=False, mode="idle")
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return dict(live=False, mode="invalid", error="Practice state unreadable")
    if not (
        info["mode"] == "practice"
        and min(elapsed, wall) >= 0
        and age is not None
        and info["age_ms"] < ttl
    ):
        info.update(
            live=False,
            receiving=False,
            recent_hp=None,
            observation=None,
            delivered_hz=0,
            banner_confirmed=False,
        )
        if "coach" in info:
            info["coach"]["connected"] = False
            info["coach"]["mic_active"] = False
        if info["mode"] == "practice" and (
            age is not None or max(elapsed, wall) >= ttl / 1000
        ):
            info["mode"] = "stale"
    return info


def handle_map(frame, token, row, kind="map"):
    # Only encode a crop when explicitly requested by a local command.
    request = PRIVATE / f"{kind}.request"
    if (
        not request.exists()
        or row.get("clock") is None
        or row.get("respawn_banner") is not False
    ):
        return
    import cv2

    try:
        session, nonce, expiry = request.read_text().split()
        if (
            session != token
            or not nonce.isalnum()
            or not 0 <= float(expiry) - time.monotonic() <= 3.1
        ):
            return
        if kind == "lane":
            crop = cv2.resize(frame, (1536, 864), interpolation=cv2.INTER_LINEAR)
        else:
            crop = cv2.resize(
                frame[780:2060, 2520:3800], (512, 512), interpolation=cv2.INTER_AREA
            )
        ok, data = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 88])
        if ok:
            tmp = PRIVATE / f"{kind}.tmp"
            tmp.write_bytes(data.tobytes())
            tmp.replace(PRIVATE / f"{kind}.jpg")
            request.unlink(missing_ok=True)
            atomic_text(PRIVATE / f"{kind}.receipt", f"{nonce} {row['clock']}")
    except (ValueError, OSError):
        return


def request_map(info, kind="map"):
    if not info.get("live") or info["observation"].get("clock") is None:
        return f"No fresh match clock. Skip {kind}."
    if info["observation"].get("respawn_banner") is not False:
        return f"No confirmed active HUD. Skip {kind}."
    nonce = secrets.token_hex(8)
    deadline = time.monotonic() + 3
    request = PRIVATE / f"{kind}.request"
    atomic_text(request, f"{info['session']} {nonce} {deadline}")
    while time.monotonic() < deadline:
        time.sleep(0.08)
        try:
            key, t = (PRIVATE / f"{kind}.receipt").read_text().split()
            if key == nonce:
                current = read_state()
                row = current.get("observation") or {}
                if (
                    not current.get("live")
                    or current.get("session") != info["session"]
                    or row.get("respawn_banner") is not False
                    or row.get("clock") is None
                    or not 0 <= row["clock"] - int(t) <= 2
                    or not (PRIVATE / f"{kind}.jpg").is_file()
                ):
                    continue
                return dict(path=str(PRIVATE / f"{kind}.jpg"), match_seconds=int(t))
        except (OSError, ValueError):
            continue
    return f"{kind.title()} unavailable. Ignore older crops."


def practice(seconds, hz, borderless=True, scenes=None):
    import cv2

    from deadlockcoach.hud import AdaptiveReader
    from deadlockcoach.match import Match
    from deadlockcoach.observer import Session, attach, exclusive
    from deadlockcoach.retention import recover
    from practice import game_window

    with exclusive(PRIVATE / "practice.lock", "practice"):
        token = secrets.token_hex(6)
        state = Session(hz)
        state.reset("waiting")
        if scenes is not None:
            scenes.token = token
            if scenes.talk:
                atomic_text(PRIVATE / "talk.txt", token)
        closed = threading.Event()
        fresh = threading.Event()
        errors = []
        control = None
        reason = "startup_failed"
        published = False

        def cleanup():
            for kind in ("map", "lane"):
                for ext in ("jpg", "receipt", "request", "tmp"):
                    try:
                        (PRIVATE / f"{kind}.{ext}").unlink(missing_ok=True)
                    except OSError:
                        print(
                            f"Could not remove temporary {kind}.{ext}", file=sys.stderr
                        )

        def cancelled():
            return stopping(token) or (scenes is not None and scenes.stop.is_set())

        try:
            recover()
            cleanup()
            cv2.setNumThreads(1)
            reader = AdaptiveReader(MODEL)
            match = Match()
            wait = bool(scenes and scenes.wait)
            if wait:
                publish(state, token, scenes)
                published = True
                print("Waiting up to five minutes for Deadlock.", flush=True)
            limit = time.monotonic() + 300
            hwnd = None
            while not cancelled():
                try:
                    hwnd = game_window()
                    break
                except SystemExit:
                    if not wait:
                        raise
                    if time.monotonic() >= limit:
                        break
                    scenes.stop.wait(0.75)
            if cancelled() or not hwnd:
                reason = "requested" if cancelled() else "window_timeout"
            else:
                state.reset("practice")

                from fast_motion import Motion
                motion = Motion()

                def receive(frame):
                    if closed.is_set():
                        return
                    stamp = time.monotonic()
                    try:
                        from deadlockcoach.display import normalize
                        source_size = list(frame.shape[1::-1])
                        frame = normalize(frame)
                        if source_size == list(frame.shape[1::-1]):
                            row = reader.read(frame, stamp)
                        else:
                            row = reader.read(frame, stamp, scaled=True)
                            row["source_size"] = source_size
                        if scenes is not None:
                            match.scan(frame, row, stamp)
                        read_ms = (time.monotonic() - stamp) * 1000
                        if scenes is not None:
                            scenes.observe(frame, row, stamp)
                        handle_map(frame, token, row)
                        handle_map(frame, token, row, "lane")
                        if scenes is None:
                            from fast_scene import offer

                            offer(frame, token, row, PRIVATE, stamp, motion)
                        with state.lock:
                            state.size = source_size
                            state.push(row, stamp, read_ms)
                            state.callbacks.append((time.monotonic() - stamp) * 1000)
                        fresh.set()
                    except Exception as exc:
                        errors.append(type(exc).__name__)
                        closed.set()

                cap, control = attach(
                    hwnd, hz, receive, closed.set, borderless=borderless
                )
                threading.Thread(
                    target=maintain_catalog, args=(closed,), daemon=True
                ).start()
                deadline = time.monotonic() + seconds
                publish(state, token, scenes)
                published = True
                print("Practice observer started", token, flush=True)
                reason = "window_closed"
                while not closed.is_set() and not control.is_finished():
                    if cancelled():
                        reason = (scenes.stop_reason if scenes else "") or "requested"
                        break
                    if time.monotonic() >= deadline:
                        reason = "duration"
                        break
                    if fresh.wait(0.15):
                        fresh.clear()
                        publish(state, token, scenes)
                if errors:
                    reason = "callback_failed"
                    raise SystemExit("Capture callback failed: " + errors[0])
        finally:
            closed.set()
            if scenes is not None:
                scenes.shutdown(reason)
            try:
                if control is not None and not control.is_finished():
                    control.stop()
            except Exception:
                reason = "stop_failed"
                raise
            finally:
                cleanup()
                state.mode = "stopped" if reason != "stop_failed" else "practice"
                if reason == "stop_failed":
                    state.last = None
                if published or control is not None:
                    publish(state, token, scenes, reason)
        return read_state()


def maintain_catalog(closed):
    from deadlockcoach import knowledge as k

    try:
        db = k.connect()
        if db is None:
            return
        with closing(db):
            from fast_codex import export
            from fast_stats import maintain
            import threading
            stats = threading.Thread(target=maintain, args=(closed,), daemon=True)
            first = True
            while not closed.is_set():
                try:
                    check = k.status(db)
                    if check.get("age_seconds", 9999) >= 600 or not check["usable"]:
                        k.refresh(db, depth=3)
                        export(db)
                    elif first:
                        export(db)
                    if first:
                        stats.start()
                    first = False
                except Exception as exc:
                    print("Catalog refresh failed", type(exc).__name__, file=sys.stderr)
                closed.wait(120)
    except Exception as exc:
        print("Catalog unavailable", type(exc).__name__, file=sys.stderr)


def replay(folder=None):
    from deadlockcoach.observer import DEMO, Session

    state = Session()
    if not folder:
        state.reset("demo")
        for t, hp in DEMO:
            state.push(
                dict(
                    status="simulated",
                    hp=hp,
                    clock=t,
                    souls=600,
                    respawn_banner=hp is None,
                ),
                time.monotonic(),
            )
    else:
        import cv2

        from deadlockcoach.hud import AdaptiveReader

        reader = AdaptiveReader(MODEL)
        paths = sorted(
            p
            for p in folder.iterdir()
            if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg")
        )
        if not 1 <= len(paths) <= 300:
            raise SystemExit("Select 1 to 300 screenshots in one folder.")
        state.reset("screenshots")
        for p in paths:
            image = cv2.imread(str(p))
            if image is None:
                raise SystemExit("Unreadable screenshot")
            state.push(reader.read(image), time.monotonic())
    return state.snapshot()


def coach(args):
    import asyncio
    from concurrent.futures import ThreadPoolExecutor

    from deadlockcoach.scenes import Scenes
    from deadlockcoach.voice import run

    sys.stdout.reconfigure(encoding="utf-8")
    scenes = Scenes(args.player)
    scenes.log_enabled = not getattr(args, "no_log", False)
    if scenes.log_enabled:
        print(
            "Saving private dialogue and diagnostics under private/sessions. Use --no-log to disable.",
            flush=True,
        )
    scenes.speech_vision = getattr(args, "speech_vision", False)
    if scenes.speech_vision:
        print(
            "Speech vision ON. Sustained mic activity can send a full game-window image to Codex before recognition, including on background speech.",
            flush=True,
        )
    scenes.wait = args.wait
    scenes.muted = args.muted
    scenes.talk = getattr(args, "talk", False)
    with ThreadPoolExecutor(max_workers=1) as pool:
        worker = pool.submit(practice, args.seconds, 1, args.borderless, scenes)
        last = None
        phase = None
        try:
            while not worker.done():
                info = read_state()
                if (
                    info.get("session") == scenes.token
                    and scenes.token
                    and info["mode"] in ("practice", "stale")
                ):
                    row = info.get("observation") or {}
                    status = (
                        "match"
                        if row.get("clock") is not None
                        else row.get("status", info["mode"])
                    )
                    if phase != status:
                        phase = status
                        print(
                            "Observer",
                            status,
                            info.get("size"),
                            "Checking for two fresh match readings.",
                            flush=True,
                        )
                if (
                    info.get("session") == scenes.token
                    and info.get("live")
                    and info["observation"].get("clock") is not None
                ):
                    if (
                        last is not None
                        and info["sample"] == last[0] + 1
                        and 0 <= info["observation"]["clock"] - last[1] <= 3
                    ):
                        print(
                            "Match HUD confirmed. Connecting to Codex voice.",
                            flush=True,
                        )
                        return asyncio.run(
                            run(sys.modules[__name__], muted=args.muted, scenes=scenes)
                        )
                    last = info["sample"], info["observation"]["clock"]
                else:
                    last = None
                time.sleep(0.25)
            return worker.result()
        finally:
            scenes.shutdown("voice_ended")
            worker.result()


def command(args):
    if args.action == "logs":
        from deadlockcoach.session_log import session_files

        return dict(sessions=session_files(PRIVATE))
    if args.action in ("doctor", "check"):
        from deadlockcoach.diagnostics import doctor, verify_live

        if args.action == "doctor" and args.refresh:
            from deadlockcoach import knowledge as k

            try:
                with closing(k.connect()) as db:
                    if not k.safe_status(db)["usable"]:
                        k.refresh(db, 3)
            except Exception as exc:
                print("Catalog refresh failed", type(exc).__name__, file=sys.stderr)
        return (
            doctor(sys.modules[__name__], getattr(args, "check_input", False))
            if args.action == "doctor"
            else verify_live(read_state)
        )
    if args.action == "coach":
        return coach(args)
    if args.action in ("mute", "unmute"):
        info = read_state()
        if info.get("mode") not in ("practice", "waiting", "stale") or not info.get(
            "coach", {}
        ).get("talk_enabled"):
            raise SystemExit(
                "No active two-way session. Start coach with --talk first."
            )
        enabled = args.action == "unmute"
        if enabled and not info.get("live"):
            raise SystemExit("Wait for a live HUD before unmuting.")
        atomic_text(PRIVATE / "talk.txt", info["session"] if enabled else "muted")
        for _ in range(40):
            time.sleep(0.1)
            new = read_state()
            if new.get("session") != info["session"]:
                break
            if (
                new.get("published", 0) > info["published"]
                and new.get("coach", {}).get("mic_active") is enabled
            ):
                return dict(mic_active=enabled, confirmed=True)
        raise SystemExit("Microphone state unconfirmed. Use Coach.cmd stop if needed.")
    if args.action in ("proactive", "voice-test"):
        import asyncio

        from deadlockcoach.voice import run

        sys.stdout.reconfigure(encoding="utf-8")
        return asyncio.run(
            run(
                sys.modules[__name__],
                args.action == "voice-test",
                args.muted,
                args.extended,
                demo_tone=args.tone,
            )
        )
    if args.action == "practice":
        return practice(args.seconds, args.hz, args.borderless)
    if args.action == "stop":
        info = read_state()
        if info["mode"] in ("practice", "stale", "waiting"):
            atomic_text(STOP, info["session"])
            for _ in range(60):
                time.sleep(0.1)
                current = read_state()
                if (
                    current.get("session") == info["session"]
                    and current["mode"] == "stopped"
                ):
                    if "coach" in current:
                        from deadlockcoach.observer import exclusive

                        try:
                            with exclusive(PRIVATE / "voice.lock", "voice"):
                                pass
                        except SystemExit:
                            continue
                    return dict(mode="stopped", live=False)
            return dict(mode="stop_unconfirmed", live=False)
        if info["mode"] == "invalid":
            return dict(mode="stop_unconfirmed", live=False)
        return dict(mode=info["mode"], live=False)
    if args.action == "tone":
        if args.name not in ("rage", "calm", "dry"):
            raise SystemExit("Expected rage, dry or calm")
        PRIVATE.mkdir(exist_ok=True)
        atomic_text(PREFS, args.name)
        return dict(tone=selected_tone())
    if args.action in ("map", "lane"):
        return request_map(read_state(), args.action)
    if args.action == "soundcheck":
        from deadlockcoach.tactics import BUILD, brief

        scenarios = [(280, 740, 740), (320, 90, 785), (480, 900, 900)]
        t, hp, old = scenarios[args.take]
        info = dict(
            live=True,
            recent_hp=dict(hp=old),
            observation=dict(clock=t, hp=hp, respawn_banner=False),
        )
        return "Demo. " + brief(
            info, args.tone or selected_tone(), dict(usable=True, version=BUILD)
        )
    if args.action == "cue":
        from deadlockcoach import knowledge as k
        from deadlockcoach.tactics import brief

        info = read_state()
        db = k.open_reader()
        try:
            return brief(info, args.tone or selected_tone(), k.safe_status(db))
        finally:
            if db is not None:
                db.close()
    if args.action == "state":
        from deadlockcoach.personality import live_line

        info = read_state()
        tone = args.tone or selected_tone()
        return dict(**info, tone=tone, line=live_line(info, tone))
    if args.action in ("fight", "demo", "review"):
        from deadlockcoach.personality import commentary

        if args.action == "review" and not args.folder:
            raise SystemExit("Provide --folder with one local screenshot sequence")
        info = (
            read_state()
            if args.action == "fight"
            else replay(args.folder if args.action == "review" else None)
        )
        info["tone"] = args.tone or selected_tone()
        info["line"] = commentary(info.get("last_respawn", {}), info["tone"], args.take)
        info["review_is_historical"] = True
        return info
    from deadlockcoach import knowledge as k

    with closing(k.connect()) as db:
        if args.action == "sync":
            k.refresh(db, args.depth, force=True)
            from fast_codex import export
            export(db)
        if args.action == "fact":
            return k.lookup(db, args.name, args.field)
        if args.action == "history":
            return k.history(db, args.name, args.field)
        if args.action == "notes":
            return k.notes(db, args.name, 4)
        return dict(
            catalog=k.status(db),
            state=read_state(),
            profile=MODEL.exists(),
            platform=sys.platform,
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument(
        "action",
        choices=["doctor", "check", "logs", "coach", "mute", "unmute", "voice-test", "proactive", "soundcheck", "cue", "map", "lane", "tone", "status", "sync", "demo", "practice", "state", "fight", "stop", "review", "fact", "history", "notes"],
    )
    p.add_argument("name", nargs="?", default="")
    p.add_argument("field", nargs="?", default="")
    p.add_argument(
        "--wait", action="store_true", help="Coach only: wait for the game window"
    )
    p.add_argument(
        "--refresh",
        action="store_true",
        help="Doctor only: sync a missing or unusable catalog",
    )
    p.add_argument(
        "--player",
        default="",
        help="Exact in-game tag to enable experimental kill-feed checks",
    )
    p.add_argument(
        "--extended", action="store_true", help="Add six scripted voice-test scenarios"
    )
    p.add_argument("--muted", action="store_true")
    p.add_argument(
        "--check-input",
        action="store_true",
        help="Doctor only. Check microphone format without recording.",
    )
    p.add_argument(
        "--talk",
        action="store_true",
        help="Opt in to hands-free microphone audio sent to Codex during this private match",
    )
    p.add_argument(
        "--borderless",
        action="store_true",
        default=True,
        help="Request borderless capture if Windows permits it",
    )
    p.add_argument("--border", dest="borderless", action="store_false")
    p.add_argument("--folder", type=Path)
    p.add_argument(
        "--seconds", type=int, choices=range(1, 3601), metavar="1-3600", default=1800
    )
    p.add_argument("--hz", type=int, choices=(1, 5, 10, 15), default=1)
    p.add_argument("--take", type=int, choices=(0, 1, 2), default=1)
    p.add_argument("--tone", choices=["rage", "calm", "dry"])
    p.add_argument("--depth", type=int, choices=range(1, 21), metavar="1-20", default=3)
    p.add_argument(
        "--no-log",
        action="store_true",
        help="Disable local integrated coach session logging",
    )
    p.add_argument(
        "--speech-vision",
        action="store_true",
        help="Experimental full game-window analysis during speech. Requires coach --talk.",
    )
    args = p.parse_args()
    if args.speech_vision and (args.action != "coach" or not args.talk):
        p.error("--speech-vision requires coach --talk")
    if args.no_log and args.action != "coach":
        p.error("--no-log requires coach")
    if args.check_input and args.action != "doctor":
        p.error("--check-input requires doctor")
    if args.talk and (args.action != "coach" or args.muted):
        p.error("--talk requires audible integrated coaching")
    if args.action in ("coach", "proactive") and args.tone:
        p.error("Use Coach.cmd tone followed by rage, dry or calm before connecting")
    if args.extended and args.action != "voice-test":
        p.error("--extended requires voice-test")
    if args.refresh and args.action != "doctor":
        p.error("--refresh requires doctor")
    if args.wait and args.action != "coach":
        p.error("--wait requires coach")
    if args.player and (
        args.action != "coach"
        or not args.player.strip()
        or not args.player.isprintable()
    ):
        p.error("--player requires a visible in-game tag and the coach command")
    args.player = args.player.strip()
    if args.action == "coach" and args.hz != 1:
        p.error("Integrated coaching runs at 1 Hz")
    if args.action == "review" and (not args.folder or not args.folder.is_dir()):
        p.error("Choose an existing screenshot folder with --folder")
    if args.action in ("fact", "history") and not args.name.strip():
        p.error("Supply an exact catalog name")
    if args.action == "history" and not args.field.strip():
        p.error("Supply a history field")
    value = command(args)
    if args.action in ("soundcheck", "cue"):
        sys.stdout.reconfigure(encoding="utf-8")
        print(value)
    else:
        print(json.dumps(value, ensure_ascii=True))
        if isinstance(value, dict) and (
            value.get("passed") is False or value.get("mode") == "stop_unconfirmed"
        ):
            sys.exit(1)
