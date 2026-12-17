"""Local preflight and a two-read acceptance check. Never start capture."""

from .display import supported
import importlib.metadata
import shutil
import subprocess
import sys
import time


def input_format():
    """Query supported format without starting a microphone stream."""
    import sounddevice as sd

    from .conversation import input_device

    device = input_device(sd)
    sd.check_input_settings(
        device=device["index"], channels=1, dtype="int16", samplerate=48000
    )
    return dict(
        device=device["name"],
        rate=48000,
        channels=1,
        host=sd.query_hostapis(device["hostapi"])["name"],
    )


def doctor(cli, check_input=False):
    from . import knowledge
    from .observer import exclusive
    from .tactics import BUILD

    checks = {}
    details = {}

    def check(name, fn):
        try:
            value = fn()
            checks[name] = bool(value)
            if value is not True:
                details[name] = value
        except (Exception, SystemExit) as exc:
            checks[name] = False
            details[name] = type(exc).__name__

    def dependencies():
        specs = (cli.ROOT / "requirements-coach.txt").read_text().splitlines()
        for spec in specs:
            if not spec.strip():
                continue
            name, version = spec.split("==")
            if importlib.metadata.version(name) != version:
                details["dependency_mismatch"] = name
                return False
        return True

    def profile():
        import numpy as np

        from .hud import AdaptiveReader

        reader = AdaptiveReader(cli.MODEL)
        return all(
            set(labels) == set("0123456789")
            and bank.shape == (len(labels), 36)
            and np.isfinite(bank).all()
            for labels, bank in reader.bank.values()
        )

    def available(name):
        with exclusive(cli.PRIVATE / (name + ".lock"), name):
            return True

    def audio():
        import sounddevice as sd

        from .voice import output_device

        d, channels = output_device(sd)
        rate = int(d["default_samplerate"])
        sd.check_output_settings(
            device=d["index"], channels=channels, dtype="int16", samplerate=rate
        )
        return dict(
            device=d["name"],
            rate=rate,
            channels=channels,
            host=sd.query_hostapis(d["hostapi"])["name"],
        )

    def login():
        cmd = shutil.which("codex")
        if not cmd:
            return False
        result = subprocess.run(
            [cmd, "login", "status"], capture_output=True, text=True, timeout=8
        )
        return (
            result.returncode == 0
            and "logged in using chatgpt" in (result.stdout + result.stderr).lower()
        )

    def source():
        db = knowledge.open_reader()
        try:
            status = knowledge.safe_status(db)
            details["catalog_status"] = status["status"]
            details["build"] = status.get("version")
            if not status["usable"]:
                return False
            details["history_periods"] = len(knowledge.revisions(db))
            return all(
                knowledge.lookup(db, name, key).get("facts")
                for name, key in (
                    ("Heroic Aura", "cost"),
                    ("Grey Talon", "slots"),
                    ("Riposte", "AbilityCooldown"),
                )
            )
        finally:
            if db is not None:
                db.close()

    check(
        "windows_python",
        lambda: (
            sys.platform == "win32"
            and sys.version_info[:2] == (3, 12)
            and sys.maxsize > 2**32
        ),
    )
    check("dependencies", dependencies)
    check("portable_digits", profile)
    check("capture_free", lambda: available("practice"))
    check("voice_free", lambda: available("voice"))
    check("output", audio)
    if check_input:
        check("input_format", input_format)
    check("chatgpt_login", login)
    check(
        "voice_style",
        lambda: bool(
            (cli.ROOT / "docs/voice-style.txt").read_text(encoding="utf8").strip()
        ),
    )
    check("catalog", source)
    check(
        "reviewed_timings", lambda: checks["catalog"] and details.get("build") == BUILD
    )
    return dict(
        passed=all(checks.values()),
        checks=checks,
        details=details,
        tone=cli.selected_tone(),
        mode=cli.read_state().get("mode"),
        scope="Local prerequisites only. No game capture, playback or realtime call.",
    )


def verify_live(read, delay=1.2):
    a = read()
    time.sleep(delay)
    b = read()
    same = bool(a.get("session") and b.get("session") == a["session"])
    samples = [s.get("sample", 0) for s in (a, b)]
    checks = dict(
        same_session=same,
        fresh=all(s.get("live", False) for s in (a, b)),
        advancing=samples[1] > samples[0],
        resolution=supported(b.get("size")) or bool((b.get("observation") or {}).get("source_size")),
        match_clock=all(
            (s.get("observation") or {}).get("clock") is not None for s in (a, b)
        ),
    )
    c = b.get("coach") or {}
    conversation = c.get("conversation") or {}
    if c:
        checks.update(
            connected=c.get("connected", False),
            returned_audio=c.get("audio_frames", 0) > 0,
            scene_sent=c.get("scenes_sent", 0) > 0,
            consistent_scene=c.get("scenes_verified", 0) > 0,
            vision_available=not c.get("vision_disabled"),
            audio_healthy=not c.get("audio_error"),
            no_speech_drops=c.get("dropped", 0) == 0,
            playback_continuous=c.get("underflows", 0) == 0
            and (c.get("audio_health") or {}).get("rebuffer_events", 0) == 0,
        )
        if not c.get("muted"):
            checks["output"] = c.get("output_frames", 0) > 0
        if c.get("talk_enabled"):
            checks["input_continuous"] = c.get("mic_overflows", 0) == 0
            checks["mic_stream"] = bool(
                c.get("mic_active") and c.get("mic_frames", 0) > 0
            )
        if "conversation" in c:
            checks["initial_brief"] = bool(conversation.get("initial_brief"))
            checks["voice_context"] = conversation.get("updates", 0) > 0
            checks["backing_context"] = bool(
                conversation.get("backing_updates", 0)
                and not conversation.get("backing_error")
            )
    timing = conversation.get("response_timing") or {}
    return dict(
        passed=all(checks.values()),
        checks=checks,
        samples=samples,
        conversation_observed=bool(
            c.get("talk_enabled")
            and conversation.get("input_segments")
            and timing.get("measured")
        ),
        review_silence=bool(timing.get("no_audio_10s")),
        mode=b.get("mode"),
        scope="integrated" if c else "observer",
        coach=c,
        visual_context_sent=bool(conversation.get("view_updates")),
        visual_status=(
            "observer_only"
            if not c
            else "voice_request_sent"
            if conversation.get("view_updates")
            else "verified_but_not_sent_to_voice"
            if c.get("scenes_verified")
            else "waiting_for_verified_scene"
        ),
        proactive_requests=(
            c.get("visual_cues", 0) + conversation.get("coaching_opportunities", 0)
        )
        if c
        else 0,
        stop_reason=b.get("stop_reason"),
    )
