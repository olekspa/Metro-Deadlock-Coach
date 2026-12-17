import asyncio
import json
import queue
import re
import shutil
import subprocess
import threading
import time
from collections import deque

import aiortc
import av
import numpy as np

from .conversation import InputTrack, MatchContext, instructions, opening, voice_style
from .events import Events, MapCalls
from .observer import exclusive
from .tactics import BUILD, opportunity

# Twenty calls, four independent layers. The first eight also score the demo.
LAYERS = {
    "meltdown": {0, 1, 2, 4, 7, 8, 10, 11, 12, 14, 15, 17, 19},
    "irritated": {2, 3, 4, 8, 10, 13, 16, 19},
    "hysterical": {0, 1, 5, 7, 9, 11, 14, 16, 18},
    "sarcastic": {0, 2, 3, 6, 9, 12, 13, 15, 17},
}


def direction(line, tone, index=0):
    if tone == "dry":
        return "Understated, deadpan and concise. No yelling. "
    if tone != "rage":
        return "Give this concise coaching call calmly: "
    layers = {k for k, slots in LAYERS.items() if index % 20 in slots}
    cues = ["Full Tilt live call. Start HOT!"]
    if "Break sight" in line or "Get to cover" in line:
        cues.append("YELL the order before laughing.")
    if "actually got her" in line:
        cues.append("Celebrate the kill!")
    if "meltdown" in layers:
        cues.append("Full meltdown. YELL twice!")
    if "irritated" in layers:
        cues.append("Clipped, furious impatience.")
    if "hysterical" in layers:
        cues.append("Laugh out loud in hysterical disbelief.")
    if "sarcastic" in layers:
        cues.append("Mocking half-laugh on the punchline.")
    return " ".join(cues) + " Perform this exact line: "


def performance(line, tone, index):
    # Speech input is dialogue only. Use punctuation and emphasis for prosody.
    if tone != "rage":
        return line
    layers = {k for k, slots in LAYERS.items() if index % 20 in slots}
    if "meltdown" in layers:
        line = re.sub(
            r"^(Demo\. )?([^.!?]+)[.!]",
            lambda m: (m[1] or "") + m[2].upper() + "!",
            line,
            count=1,
        )
    if "irritated" in layers:
        line = line.replace(". ", "! ", 1)
    if "sarcastic" in layers:
        line = line.replace("?", "?!", 1).replace("?!!", "?!")
    if "hysterical" in layers and "?" in line:
        line = line.replace("?!", "?", 1).replace("?", "?!", 1)
    return line


class Usage:
    """Only counters. Never retain audio, images, prompts or transcript text."""

    def __init__(self):
        self.text_bytes = self.mirror_bytes = self.speech_bytes = 0
        self.image_calls = self.startup_bytes = 0
        self.totals = {}
        self.cached = {}
        self.images = set()
        self.outputs = {}

    def sent(self, method, params):
        def size(text):
            return len((text or "").encode("utf8"))

        if method == "thread/realtime/appendText":
            self.text_bytes += size(params.get("text"))
        elif method == "thread/inject_items":
            self.mirror_bytes += sum(
                size(c.get("text"))
                for item in params["items"]
                for c in item.get("content", [])
            )
        elif method == "thread/realtime/appendSpeech":
            self.speech_bytes += size(params.get("text"))
        elif method == "thread/realtime/start":
            self.startup_bytes += (
                size(params.get("prompt"))
                + size(params.get("realtimeStartInstructions"))
                + sum(size(i.get("text")) for i in params.get("initialItems", []))
            )
        elif method == "thread/start":
            self.startup_bytes += size(params.get("baseInstructions"))
        elif method == "turn/start":
            if params.get("threadId") and any(
                item.get("type") == "image" for item in params.get("input", [])
            ):
                self.images.add(params["threadId"])
            self.image_calls += int(
                any(item.get("type") == "image" for item in params.get("input", []))
            )

    def receipt(self, event):
        if event.get("method") != "thread/tokenUsage/updated":
            return
        p = event.get("params") or {}
        key = p.get("threadId")
        fields = (p.get("tokenUsage") or {}).get("total") or {}
        total = fields.get("totalTokens")
        if isinstance(key, str) and type(total) is int and total >= 0:
            if total >= self.totals.get(key, 0):
                for name, target in (
                    ("cachedInputTokens", self.cached),
                    ("outputTokens", self.outputs),
                ):
                    if type(fields.get(name)) is int:
                        target[key] = fields[name]
            self.totals[key] = max(self.totals.get(key, 0), total)

    def report(self):
        return dict(
            context_bytes=self.text_bytes,
            backing_bytes=self.mirror_bytes,
            speech_request_bytes=self.speech_bytes,
            instruction_bytes=self.startup_bytes,
            image_turns=self.image_calls,
            usage_threads=len(self.totals),
            reported_image_tokens=sum(
                v for k, v in self.totals.items() if k in self.images
            )
            if self.images.intersection(self.totals)
            else None,
            reported_cached_input=sum(self.cached.values()) if self.cached else None,
            reported_output=sum(self.outputs.values()) if self.outputs else None,
            reported_thread_tokens=sum(self.totals.values()) if self.totals else None,
        )


class Bridge:
    def __init__(self, stop=None):
        self.stop = stop
        if not shutil.which("codex"):
            raise SystemExit("Install Codex CLI and sign in with ChatGPT first.")
        self.p = subprocess.Popen(
            [shutil.which("codex"), "app-server", "--stdio"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        self.q = queue.Queue()

        def read():
            try:
                for line in self.p.stdout:
                    self.q.put(json.loads(line))
            finally:
                self.q.put(None)

        threading.Thread(target=read, daemon=True).start()
        self.id = 0
        self.vision = None
        self.answer = None
        self.mirror_id = None
        self.mirror_updates = 0
        self.mirror_error = None
        self.mirror_next = None
        self.usage = Usage()

    def send(self, method, params, notify=False):
        if method == "thread/start" and params.get("ephemeral"):
            # Game inputs are supplied directly. This child thread has no
            # workspace, connectors or need for the developer's personal memory.
            params = dict(
                params,
                environments=[],
                selectedCapabilityRoots=[],
                config={
                    "project_doc_max_bytes": 0,
                    "web_search": "disabled",
                    "features": {
                        "memories": False,
                        "apps": False,
                        "plugins": False,
                        "shell_tool": False,
                        "skip_host_skill_discovery": True,
                    },
                },
            )
        self.usage.sent(method, params)
        self.id += 1
        data = dict(method=method, params=params)
        if not notify:
            data["id"] = self.id
        self.p.stdin.write(json.dumps(data).encode() + b"\n")
        self.p.stdin.flush()
        if getattr(self, "trace", None):
            self.trace.outbound(method, params, self.id)

    def get(self, deadline):
        try:
            while True:
                if getattr(self, "stop", None) is not None and self.stop.is_set():
                    raise InterruptedError("Observer stopped")
                try:
                    x = self.q.get(
                        timeout=min(0.25, max(0.01, deadline - time.monotonic()))
                    )
                    break
                except queue.Empty:
                    if time.monotonic() >= deadline:
                        raise
        except queue.Empty as exc:
            raise TimeoutError("Codex app server did not respond in time") from exc
        if x is None:
            raise RuntimeError("Server closed")
        if (
            getattr(self, "trace", None)
            and "method" not in x
            and type(x.get("id")) is int
        ):
            self.trace.event("receipt", request_id=x["id"], accepted="error" not in x)
        if hasattr(self, "usage"):
            self.usage.receipt(x)
        if self.vision and self.vision.handle(x):
            return {}
        if (
            "method" not in x
            and x.get("id") is not None
            and x["id"] == getattr(self, "mirror_id", None)
        ):
            self.mirror_id = None
            if "error" in x:
                self.mirror_error = "context_rejected"
                print(
                    "Backing thread rejected match context. Direct voice remains active.",
                    flush=True,
                )
            else:
                self.mirror_updates += 1
            pending, self.mirror_next = self.mirror_next, None
            if pending and not self.mirror_error:
                self.mirror(pending)
            return {}
        if "error" in x:
            raise RuntimeError(str(x["error"])[:240])
        if "method" in x and "realtime" in x["method"]:
            if "error" in x["method"]:
                raise RuntimeError(x["params"]["message"][:180])
            if (x.get("params") or {}).get("sdp"):
                self.answer = x["params"]["sdp"]

        return x

    def rpc(self, method, **kw):
        self.send(method, kw)
        wanted = self.id
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            x = self.get(deadline)
            if x.get("id") == wanted:
                return x["result"]
        raise TimeoutError()

    def mirror(self, packet):
        # A realtime text item is not proof of a corresponding backing-thread
        # message. Keep at most one write in flight, coalescing to the latest.
        if self.mirror_error:
            return
        if self.mirror_id is not None:
            self.mirror_next = packet
            return
        self.send(
            "thread/inject_items",
            dict(
                threadId=self.t,
                items=[
                    dict(
                        type="message",
                        role="developer",
                        content=[dict(type="input_text", text=packet)],
                    )
                ],
            ),
        )
        self.mirror_id = self.id

    def context(self, packet):
        self.mirror(packet)
        self.voice_context(packet)

    def voice_context(self, packet):
        """Send one item to the speaker without replaying the same answer in the backing thread."""
        self.rpc(
            "thread/realtime/appendText", threadId=self.t, role="developer", text=packet
        )

    def emergency(self, hp):
        if type(hp) is not int or not 0 < hp <= 100:
            return
        self.readback(
            "Critical health warning delivered. No further commentary.",
            "Break off now! Get to cover.",
        )

    def readback(self, packet, text):
        self.mirror(packet)
        self.speak(text)

    def speak(self, text):
        self.rpc(
            "thread/realtime/appendSpeech",
            threadId=self.t,
            text=speech_request(text),
        )

    def start(self, sdp, tone, conversation=False, talk=False):
        style = voice_style(tone) if not conversation else ""

        self.rpc(
            "initialize",
            clientInfo=dict(
                name="deadlock_coach", title="Deadlock Coach", version="0.9.5"
            ),
            capabilities=dict(experimentalApi=True),
        )
        self.send("initialized", {}, True)
        coach_prompt = instructions(tone, talk) if conversation else None
        self.t = self.rpc(
            "thread/start",
            ephemeral=True,
            approvalPolicy="never",
            sandbox="read-only",
            **(
                dict(baseInstructions=coach_prompt, useSearchMcp=False)
                if conversation
                else {}
            ),
        )["thread"]["id"]

        self.rpc(
            "thread/realtime/start",
            threadId=self.t,
            outputModality="audio",
            version="v3",
            transport=dict(type="webrtc", sdp=sdp),
            includeStartupContext=False,
            **(
                dict(
                    clientManagedHandoffs=False,
                    delegationAckFiller=False,
                    realtimeStartInstructions=coach_prompt,
                    initialItems=[dict(role="developer", text=coach_prompt)],
                )
                if conversation
                else {}
            ),
            prompt=coach_prompt
            or (
                "You are an original competitive Deadlock coach. Speak only on game events. Never use tools. "
                "When you receive a quoted line, speak every word inside the quotes immediately, starting with the very first word. "
                "Speak ONLY the quoted text, including numbers and explicit words. Do not say the word Say or any prefix. "
                "Never add filler, respond to a question in a line, or speak delivery notes. "
                "When the script becomes plain and restrained, switch to a calm reading immediately. "
                + style
                + " "
                + (
                    "Full Tilt is a volatile, wildly expressive live sports performance. "
                    "Start every call already fired up. Sustain the heat between calls. Shout, crack up and snap straight back to the play. "
                    "Protect the exact tactical action and profanity. Never read delivery notes aloud. "
                    "Emergency delivery: "
                    + direction("Get to cover", tone, 1).split(" Perform")[0]
                    + " Other calls: "
                    + direction("", tone, 0).split(" Perform")[0]
                    if tone == "rage"
                    else direction("", tone)
                )
            ),
        )

    def close(self):
        try:
            self.p.stdin.close()
        except OSError:
            pass
        try:
            self.p.wait(3)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()
        self.p.stdout.close()


# Scripted follow-ups to the original two cues. Never used for live advice.
ENCORE = (
    (
        "McGinnis! Your wave's dying under the Guardian and you're doing a CAMP? Oh, fantastic. Leave the camp. Catch the wave!",
        ("wave", "camp"),
    ),
    (
        "Three thousand souls. Three THOUSAND. Is the shop closed? Are they on lunch? Buy your spike, then go back to yellow!",
        ("shop", "thousand", "yellow"),
    ),
    (
        "Get to cover! Mo's backing out. Why the hell are you walking IN? Wall off the chase and get him out!",
        ("cover", "wall", "chase"),
    ),
    (
        "Wait. You walled Silver off from her team? You actually got her?! Okay, that was filthy! Take the Guardian while the wave's there!",
        ("silver", "guardian", "wave"),
    ),
    (
        "Sinners in twenty. Shove first. And count the missing heroes, because last time you went for the jackpot, YOU were the jackpot!",
        ("jackpot", "sinners", "shove"),
    ),
    (
        "Oh my god, the Patron's exposed and you're chasing a guy down the street! What are we doing, a fucking marathon? TURN AROUND! Finish the game!",
        ("patron", "finish", "marathon"),
    ),
)


PLAIN_ENCORE = (
    (
        "Clear the wave under your Guardian before finishing that camp.",
        ("wave", "camp"),
    ),
    (
        "Three thousand souls. Check the shop before returning to yellow.",
        ("shop", "yellow"),
    ),
    ("Get to cover. Wall off the chase and help Mo retreat.", ("cover", "wall")),
    (
        "Good isolation on Silver. Take the Guardian with the wave.",
        ("guardian", "wave"),
    ),
    ("Sinners in twenty. Shove first and check missing heroes.", ("sinners", "shove")),
    ("The Patron is exposed. Turn around and finish the game.", ("patron", "finish")),
)


def speech_request(line):
    return 'Read aloud verbatim: "' + line + '"'


def output_device(sd):
    """Prefer shared WASAPI only when it resolves to the same default endpoint."""
    default = sd.query_devices(kind="output")
    devices = sd.query_devices()
    wasapi = [
        d
        for d in devices
        if d["max_output_channels"] >= 2
        and sd.query_hostapis(d["hostapi"])["name"] == "Windows WASAPI"
        and d["name"].casefold().startswith(default["name"].strip().casefold())
    ]
    if len(wasapi) == 1:
        candidate = wasapi[0]
        if (
            sd.query_hostapis(candidate["hostapi"])["default_output_device"]
            == candidate["index"]
        ):
            try:
                sd.check_output_settings(
                    device=candidate["index"],
                    channels=2,
                    samplerate=int(candidate["default_samplerate"]),
                    dtype="int16",
                )
                return candidate, 2
            except sd.PortAudioError:
                pass
    return default, 1


class AudioHealth:
    def __init__(self):
        self.last = None
        self.next_pts = None
        self.longest = 0
        self.holes = 0
        self.clipped = 0
        self.packets_lost = self.jitter_ms = None

    def observe(self, frame, now):
        if self.last is not None:
            self.longest = max(self.longest, now - self.last)
        self.last = now
        if frame.pts is not None and frame.time_base:
            pts = float(frame.pts * frame.time_base)
            if self.next_pts is not None and abs(pts - self.next_pts) > 0.001:
                self.holes += 1
            self.next_pts = pts + frame.samples / frame.sample_rate

    async def report(self, pc, output):
        for stat in (await pc.getStats()).values():
            if stat.type == "inbound-rtp" and stat.kind == "audio":
                self.packets_lost = stat.packetsLost
                self.jitter_ms = round(stat.jitter * 1000, 2)
        return dict(
            packets_lost=self.packets_lost,
            jitter_ms=self.jitter_ms,
            longest_arrival_ms=round(self.longest * 1000, 2),
            timestamp_gaps=self.holes,
            peak_limit_frames=self.clipped,
            rebuffer_events=output.starves if output else 0,
            buffer_ms=round(output.buffered * 1000 / output.byte_rate)
            if output
            else None,
            path=output.path if output else "muted",
        )


class ReplyTiming:
    """Local estimates from recognized turns and routed audio, without transcripts."""

    def __init__(self):
        self.turn = 0
        self.waiting = False
        self.end = -100
        self.samples = deque(maxlen=32)
        self.observed = self.slow = self.unanswered = self.superseded = 0

    def input(self, turn, now, last_voice):
        if turn != self.turn:
            self.superseded += int(self.waiting)
            self.turn = turn
            self.waiting = True
        if self.waiting:
            self.end = last_voice if 0 <= now - last_voice < 2 else now

    def tick(self, now, last_voice, audible=False, urgent=False):
        if not self.waiting:
            return
        if urgent:
            self.superseded += 1
            self.waiting = False
            return
        # Follow speech beyond the last partial transcript, but do not let
        # unrelated later mic activity reset an already long wait.
        if self.end < last_voice <= self.end + 1.1:
            self.end = last_voice
        elapsed = now - self.end
        if elapsed >= 10:
            self.unanswered += 1
            self.waiting = False
        elif audible and elapsed >= 0.35:
            self.waiting = False
            ms = round(elapsed * 1000)
            self.observed += 1
            self.slow += int(ms >= 3500)
            self.samples.append(ms)

    def report(self):
        times = sorted(self.samples)
        n = len(times)
        return dict(
            measured=self.observed,
            waiting=self.waiting,
            last_ms=self.samples[-1] if n else None,
            median_ms=round((times[n // 2] + times[(n - 1) // 2]) / 2) if n else None,
            max_ms=times[-1] if n else None,
            slow=self.slow,
            no_audio_10s=self.unanswered,
            superseded=self.superseded,
        )


class TurnAudio:
    """Queue a short false start, yield to confirmed interruptions, prioritize danger."""

    def __init__(self):
        self.pending = deque()
        self.holding = False
        self.last_sound = self.last_text = -100
        self.started = -100
        self.words = ""
        self.active = 0
        self.held = self.fillers = 0
        self.superseded = 0
        self.last_input = -100
        self.had_input = False
        self.last_played = self.began = -100
        self.cutting = False
        self.interruptions = self.expired = self.high_water = 0
        self.last_expired = self.last_retry = -100
        self.retries = 0
        self.ducks = 0
        self.duck_start = None
        self.duck_blocked = self.lower = False
        self.gain = 1.0

    def student_audio(self, now, stamps, urgent):
        # A short burst only lowers the outgoing volume. Cancellation still
        # requires transcript evidence. Bound attenuation under room noise.
        if urgent or self.cutting or now - self.last_played > 0.35:
            self.lower = self.duck_blocked = False
            self.duck_start = None
            self.gain = 1.0
            return
        if not stamps or now - stamps[-1] > 0.38:
            self.lower = self.duck_blocked = False
            self.duck_start = None
            return
        if (
            not self.duck_blocked
            and self.duck_start is None
            and len(stamps) >= 5
            and stamps[-5] >= max(self.began, now - 0.17)
        ):
            self.duck_start = now
            self.ducks += 1
            self.lower = True
        if self.duck_start is not None and now - self.duck_start > 1.6:
            self.lower = False
            self.duck_blocked = True

    def discard(self):
        self.pending.clear()
        self.active = 0
        self.holding = False
        self.last_played = -100
        self.last_expired = -100

    def retract_held(self, now):
        if self.holding:
            self.discard()
            self.cutting = now - self.last_sound < 0.34
            self.superseded += 1

    def retry_question(self, now, last_voice, question):
        """One bounded nudge for a question lost to a long overlap."""
        if (
            self.cutting
            or self.pending
            or self.retries >= 3
            or now - self.last_retry < 20
            or not 0 <= now - self.last_expired < 9
            or not 3 <= now - self.last_input < 5.5
            or now - last_voice < 2
            or not re.search(
                r"\b(?:what|why|how|when|who|where|which|can I|should|would|does|could|do I|am I|is it)\b",
                question,
                re.I,
            )
        ):
            return False
        self.last_expired = -100
        self.last_retry = now
        self.retries += 1
        return True

    def note_input(self, now, last_voice, urgent=False):
        """Require both new words and new microphone energy after output began."""
        if now - self.last_input > 2:
            self.last_expired = -100
        self.last_input = now
        if (
            urgent
            or self.cutting
            or now - self.last_played > 0.30
            or now - last_voice > 0.75
            or last_voice < self.began + 0.12
        ):
            return False
        self.interruptions += 1
        self.discard()
        self.cutting = True
        return True

    def played(self, data, audible, now):
        if audible:
            self.last_expired = -100
            if now - self.last_played > 0.35:
                self.began = now
            self.last_played = now
        goal = 0.05 if self.lower else 1.0
        if self.gain != 1.0 or goal != 1.0:
            # Ramp across a frame, avoiding an abrupt cut or click.
            samples = np.frombuffer(data, dtype="<i2")
            if self.gain == goal:
                scaled = samples * goal
            else:
                scaled = samples * np.linspace(
                    self.gain, goal, len(samples), dtype=np.float32
                )
            self.gain = goal
            data = scaled.astype("<i2").tobytes()
        return data, audible

    def listening(self, now, last_voice):
        # Short sentence breaks can be almost a second. Don't release an
        # already held interjection into that gap. A fresh answer on a quiet
        # mic still has the shorter gate, and urgent warnings bypass both.
        # If a long held answer is about to expire and the student has
        # already gone quiet, use the normal gap instead of losing its start.
        long_hold = self.holding and now - self.started < 3
        return now - last_voice < (1.10 if long_hold else 0.62)

    def transcript(self, text, now):
        if not isinstance(text, str):
            return
        if now - self.last_text > 0.65:
            self.words = ""
        self.words = (self.words + text)[-64:]
        self.last_text = now

    def route(self, data, audible, now, speaking, urgent):
        # Consume the abandoned utterance in real time. Don't accumulate a
        # backlog or resume at a random syllable when the student pauses.
        if self.cutting:
            # On expiry a short sentence break is often the middle of a
            # long answer. Keep its orphaned tail out of the next turn.
            gap = 1.0 if self.last_expired >= 0 else 0.34
            if urgent or now - self.last_sound > gap:
                self.cutting = False
                self.last_sound = -100
            else:
                if audible:
                    self.last_sound = now
                return bytes(len(data)), False
        # Only the beginning of a separate utterance can be held. Emit exactly
        # one frame per input frame to preserve PortAudio pacing and buffering.
        if audible:
            if (
                not self.pending
                and speaking
                and not urgent
                and now - self.last_sound > 0.55
            ):
                self.holding = True
                self.started = now
                self.had_input = False
                self.held += 1
            self.last_sound = now
        if not self.holding and not self.pending:
            return self.played(data, audible, now)
        self.pending.append((data, audible))
        self.high_water = max(self.high_water, len(self.pending))
        self.active += int(audible)
        if self.holding:
            confirmed = now - self.last_input < 1.2
            self.had_input |= confirmed
            # Only a single short interjection is eligible. A pause between
            # clauses is not proof that the first clause can be discarded.
            # Never discard a partially played reply, an urgent call or an
            # untranscribed answer on the strength of room noise.
            superseded = (
                not urgent
                and speaking
                and confirmed
                and self.last_input > self.last_sound
                and self.last_sound - self.started <= 0.55
                and re.fullmatch(r"[a-z]+[.!?,]*", self.words.strip(), re.I)
                and self.words.strip(" .!?,").lower()
                not in {
                    "no",
                    "yes",
                    "stop",
                    "unknown",
                    "back",
                    "cover",
                    "out",
                    "heal",
                    "left",
                    "right",
                    "wait",
                    "retreat",
                    "run",
                    "reset",
                    "leave",
                }
                and self.last_text >= self.started - 0.35
                and now - self.last_sound > 0.46
                and now - self.last_text > 0.24
            )
            if (
                not urgent
                and now - self.last_sound >= 0.20
                and now - self.started <= 0.95
                and self.last_text >= self.started - 0.35
                and re.fullmatch(
                    r"(?:mm+|hm+|uh[- ]?huh|m+[-. ]*h+m+|go on)[ .!?]*",
                    self.words.strip(),
                    re.I,
                )
            ) or superseded:
                # Count acknowledgments separately from replies superseded by
                # continued player speech. Neither is a playback underrun.
                self.fillers += int(not superseded)
                self.superseded += int(superseded)
                self.pending.clear()
                self.active = 0
                self.holding = False
                return data, False
            if (
                speaking
                and not urgent
                and confirmed
                and (now - self.started >= 3.2 or len(self.pending) >= 160)
            ):
                self.expired += 1
                self.discard()
                self.last_expired = now
                self.cutting = True
                return bytes(len(data)), False
            if (
                speaking
                and not urgent
                and now - self.started < (3.2 if self.had_input else 1)
                and len(self.pending) < (160 if self.had_input else 50)
            ):
                return bytes(len(data)), False
            self.holding = False
        chunk, active = self.pending.popleft()
        self.active -= int(active)
        if not self.active and not active and now - self.last_sound > 0.25:
            # Catch up in the gap between turns. Only silence remains here.
            self.pending.clear()
        return self.played(chunk, active, now)


class Playout:
    """One producer and one PortAudio callback. Pad network gaps with silence."""

    def __init__(self, rate, channels=1, prebuffer_ms=160):
        self.queue = deque()
        self.rate = rate
        self.channels = channels
        self.byte_rate = rate * channels * 2
        self.minimum = self.byte_rate * prebuffer_ms // 1000
        self.starves = 0
        self.path = None
        self.buffered = self.written = self.underflows = self.dropped = 0
        self.playing = False
        self.lock = threading.Lock()

    def push(self, data, audible):
        with self.lock:
            self.queue.append((data, audible))
            self.buffered += len(data)
            # Limit delayed advice to half a second, even on a stalled device.
            while self.buffered > self.byte_rate // 2:
                old, active = self.queue.popleft()
                self.dropped += int(active)
                self.buffered -= len(old)

    def yield_to_player(self):
        # Keep only a five millisecond fade and the original silence budget.
        # Keep timing continuous so intentional interruptions never count as
        # PortAudio starvation or a playback drop.
        with self.lock:
            if not self.buffered:
                return
            n = min(self.buffered // (2 * self.channels), self.rate // 200)
            head = b"".join(chunk for chunk, _ in self.queue)[: n * 2 * self.channels]
            self.queue.clear()
            if n:
                x = np.frombuffer(head, dtype="<i2").reshape(n, self.channels)
                head = (x * np.linspace(1, 0, n)[:, None]).astype("<i2").tobytes()
            self.queue.append((head + bytes(self.buffered - len(head)), False))

    def fill(self, out, frames, timing, status):
        if status.output_underflow:
            self.underflows += 1
        size = frames * 2 * self.channels
        pos = 0
        with self.lock:
            if self.buffered >= max(self.minimum, size):
                self.playing = True
            while self.playing and self.queue and pos < size:
                data, active = self.queue.popleft()
                n = min(size - pos, len(data))
                out[pos : pos + n] = data[:n]
                self.buffered -= n
                pos += n
                if n < len(data):
                    self.queue.appendleft((data[n:], active))
                else:
                    self.written += int(active)
            if pos < size:
                if self.playing:
                    self.starves += 1
                self.playing = False
                out[pos:size] = bytes(size - pos)


async def run(
    cli, demo=False, muted=False, extended=False, scenes=None, *, demo_tone=None
):
    with exclusive(cli.PRIVATE / "voice.lock", "coach voice"):
        from .session_log import SessionLog

        trace = SessionLog(
            cli.PRIVATE, enabled=bool(scenes and getattr(scenes, "log_enabled", True))
        )
        if trace.directory:
            print("Private coach log", trace.directory, flush=True)
        if trace.error:
            print("Coach logging unavailable", trace.error, flush=True)
        try:
            return await _session(
                cli, demo, muted, extended, scenes, demo_tone if demo else None, trace
            )
        except BaseException as exc:
            trace.event("error", exception_type=type(exc).__name__)
            raise
        finally:
            if scenes:
                await asyncio.to_thread(
                    trace.close,
                    reason=scenes.stop_reason or "startup_failed",
                    counters={
                        k: v
                        for k, v in scenes.conversation.items()
                        if k != "session_log"
                    },
                    audio_error=scenes.audio_error,
                )
                scenes.conversation = dict(
                    scenes.conversation, session_log=trace.status()
                )
                if trace.error or trace.dropped:
                    print("Incomplete coach log", trace.status(), flush=True)


async def _session(cli, demo, muted, extended, scenes, demo_tone, trace):
    from . import knowledge as k
    from .awareness import scene_lesson, tactical_packet, urgent_readback

    initial = {} if demo else cli.read_state()
    if not demo and not initial.get("live"):
        raise SystemExit("Start private practice and wait for a readable HUD first.")
    session = initial.get("session")
    pc = aiortc.RTCPeerConnection(aiortc.RTCConfiguration(iceServers=[]))
    analyst = MatchContext() if scenes else None
    mic = (
        InputTrack(
            lambda: (
                not scenes.stop.is_set()
                and cli.talk_enabled(session)
                and not cli.stopping(session)
            )
        )
        if scenes and scenes.talk
        else None
    )
    if mic:
        mic.on_close = lambda: trace.event("microphone", active=False)
    pc.addTrack(mic or aiortc.AudioStreamTrack())
    channel = pc.createDataChannel("oai-events")
    ready = asyncio.Event()
    heard = asyncio.Event()
    player = None
    db = None
    output = None
    health = AudioHealth()
    next_report = 0
    audio_error = None
    scores = []
    sound_tasks = set()
    bridge = None
    received = 0
    remote_voiced = 0
    turns = TurnAudio() if mic else None
    timing = ReplyTiming()
    urgent_until = -100
    last_audio = 0.0
    transcript = []
    previous_vision = None
    previous_gate = None
    trace.event(
        "configuration",
        session=session,
        simulated=bool(getattr(scenes, "simulated", False)),
        microphone_requested=bool(mic),
        muted=muted,
    )
    demo_index = 0
    call_index = 0

    @channel.on("message")
    def on_event(message):
        if demo or analyst:
            try:
                item = json.loads(message).get("item") or {}
            except (ValueError, TypeError, AttributeError):
                return
            if analyst and isinstance(item, dict):
                stamp = time.monotonic()
                if (
                    turns
                    and item.get("type") == "input_transcript"
                    and isinstance(item.get("text"), str)
                    and item["text"].strip()
                ):
                    if turns.note_input(stamp, mic.last_voice, stamp < urgent_until):
                        trace.event("barge_in", turn=analyst.inputs)
                        analyst.interrupted = True
                        if output:
                            output.yield_to_player()
                corrections = analyst.corrections
                analyst.heard(item, stamp)
                if item.get("type") in (
                    "input_transcript",
                    "output_transcript",
                ) and isinstance(item.get("text"), str):
                    trace.event(
                        "speech",
                        speaker="Student"
                        if item["type"] == "input_transcript"
                        else "Coach",
                        turn=analyst.inputs,
                        text=item["text"],
                    )
                if (
                    turns
                    and stamp >= urgent_until
                    and analyst.corrections != corrections
                ):
                    turns.retract_held(stamp)
                if (
                    turns
                    and mic.active
                    and item.get("type") == "input_transcript"
                    and analyst.last_in == stamp
                ):
                    timing.input(analyst.inputs, stamp, mic.last_voice)
                if turns and item.get("type") == "output_transcript":
                    turns.transcript(item.get("text"), time.monotonic())
            if demo and (
                isinstance(item, dict)
                and item.get("type") == "output_transcript"
                and isinstance(item.get("text"), str)
            ):
                transcript.append(item.get("text", ""))

    @channel.on("open")
    def opened():
        ready.set()

    @pc.on("track")
    async def sound(track):
        nonlocal received, remote_voiced, last_audio, audio_error
        sound_tasks.add(asyncio.current_task())
        converter = av.AudioResampler(
            format="s16", layout="stereo" if channels == 2 else "mono", rate=rate
        )
        try:
            while True:
                frame = await track.recv()
                health.observe(frame, time.monotonic())
                for part in converter.resample(frame):
                    data = part.to_ndarray()
                    hi, lo = int(data.max()), int(data.min())
                    health.clipped += int(hi == 32767 or lo == -32768)
                    audible = hi > 150 or lo < -150
                    remote_voiced += int(audible)
                    raw = data.tobytes()
                    if turns:
                        now = time.monotonic()
                        turns.student_audio(now, mic.voice_stamps, now < urgent_until)
                        raw, audible = turns.route(
                            raw,
                            audible,
                            now,
                            mic.active and turns.listening(now, mic.last_voice),
                            now < urgent_until,
                        )
                        if audible:
                            timing.tick(now, mic.last_voice, True, now < urgent_until)
                    if audible:
                        heard.set()
                        received += 1
                        if analyst and time.monotonic() - last_audio > 0.55:
                            trace.event(
                                "routed_speech_start",
                                turn=analyst.inputs,
                                received_frames=received,
                                output_frames=output.written if output else 0,
                            )
                        last_audio = time.monotonic()
                    if output is not None:
                        output.push(raw, audible)
        except aiortc.mediastreams.MediaStreamError:
            audio_error = "Audio track closed"
        except Exception as exc:
            audio_error = f"Audio output failed ({type(exc).__name__})"
        finally:
            sound_tasks.discard(asyncio.current_task())

    try:
        rate, channels = 48000, 2
        if not muted:
            import sounddevice as sd

            preferred, preferred_channels = output_device(sd)
            for device, channels in [
                (preferred, preferred_channels),
                (sd.query_devices(kind="output"), 1),
            ]:
                rate = int(device["default_samplerate"])
                output = Playout(rate, channels)
                host = sd.query_hostapis(device["hostapi"])["name"]
                output.path = f"{host} {rate} Hz {channels}ch"
                try:
                    player = sd.RawOutputStream(
                        device=device["index"],
                        samplerate=rate,
                        channels=channels,
                        dtype="int16",
                        callback=output.fill,
                        latency=0.06 if host == "Windows WASAPI" else "high",
                    )
                    player.start()
                    print("Audio output", output.path, flush=True)
                    break
                except sd.PortAudioError:
                    if player is not None:
                        player.close()
                    player = None
                    if channels == 1:
                        raise
        bridge = Bridge(scenes.stop if scenes else None)
        bridge.trace = trace
        await pc.setLocalDescription(await pc.createOffer())
        await asyncio.to_thread(
            bridge.start,
            pc.localDescription.sdp,
            demo_tone or cli.selected_tone(),
            bool(analyst),
            bool(mic),
        )
        deadline = time.monotonic() + 15
        while not bridge.answer:
            x = await asyncio.to_thread(bridge.get, deadline)
            if "sdp" in x.get("params", {}):
                bridge.answer = x["params"]["sdp"]
            if time.monotonic() > deadline:
                raise TimeoutError("No realtime audio answer")
        await pc.setRemoteDescription(
            aiortc.RTCSessionDescription(sdp=bridge.answer, type="answer")
        )
        await asyncio.wait_for(ready.wait(), 10)
        await asyncio.sleep(1)
        engine = MapCalls() if scenes else Events()
        if not demo:
            db = k.open_reader()
        print("Codex voice connected.", flush=True)
        start = time.monotonic()
        if scenes:
            from .scenes import Vision, game_names

            bridge.vision = Vision(bridge, scenes, game_names(db))
            deadline = time.monotonic() + 8
            while True:
                current = cli.read_state()
                if (
                    scenes.stop.is_set()
                    or session != scenes.token
                    or current.get("session") != session
                ):
                    raise InterruptedError("Practice session changed")
                if (
                    current.get("live")
                    and (current.get("observation") or {}).get("clock") is not None
                ):
                    break
                if time.monotonic() >= deadline:
                    raise RuntimeError("No fresh match HUD after connecting")
                await asyncio.sleep(0.2)
            tone = cli.selected_tone()
            trace.observation(current)
            trace.event("connected", tone=tone)
            analyst.observe(current)
            analyst.last_tone = tone
            analyst.was_live = True
            welcome = (
                "Private match connected. Wait for the student or a verified play."
            )
            bridge.mirror(welcome)
            latest = cli.read_state()
            if (
                scenes.stop.is_set()
                or latest.get("session") != session
                or not latest.get("live")
            ):
                raise InterruptedError("Observer stopped")
            if mic and mic.permit():
                mic.open()
                print(
                    "Two-way coaching. Microphone ON. Use Coach.cmd mute or stop.",
                    flush=True,
                )
            else:
                print("Microphone off.", flush=True)
            scenes.enabled = True
            stale_since = None
            # Announce mic status. Tactical analysis stays conversational.
            # Narrow factual readbacks use the current validated observation.
            trace.event("microphone", active=bool(mic and mic.active))
            trace.event("route", turn=0, action="greeting")
            greeting = opening(tone, bool(mic and mic.active))
            await asyncio.to_thread(
                bridge.rpc,
                "thread/realtime/appendSpeech",
                threadId=bridge.t,
                text=speech_request(greeting),
            )
            engine.last_call = time.monotonic()
            analyst.delivered(engine.last_call, None, False, welcome)
            scenes.speech_requests += 1
        while scenes is not None or time.monotonic() - start < 1800:
            if scenes and scenes.stop.is_set():
                break
            while not bridge.q.empty():
                bridge.get(time.monotonic() + 1)
            if channel.readyState != "open":
                raise RuntimeError("Voice connection lost")
            if player is not None and not player.active:
                audio_error = "Headset output stream stopped"
            if audio_error:
                if scenes:
                    scenes.audio_error = audio_error
                raise RuntimeError(audio_error)
            if demo:
                info = dict(
                    live=True,
                    sample=1,
                    observation=dict(clock=279, hp=740, respawn_banner=False),
                )
                engine.step(info, "rage", {}, 0)
                info.update(sample=2)
                info["observation"]["clock"] = 280
                if demo_index:
                    info.update(sample=3, recent_hp=dict(hp=785))
                    info["observation"].update(clock=281, hp=90)
                catalog = dict(usable=True, version=BUILD)
            else:
                info = cli.read_state()
                if analyst:
                    if info.get("mode") == "invalid":
                        trace.event("observer_unreadable")
                        # Do not invent a new session ID or use the previous HUD.
                        # An invalid observer read is a gap, never a match transition.
                        info = dict(mode="stale", session=session, live=False)
                    if info.get("session") != session or info.get("mode") in (
                        "idle",
                        "stopped",
                    ):
                        scenes.shutdown(
                            "observer_changed"
                            if info.get("session") != session
                            else "observer_stopped"
                        )
                        break
                    trace.observation(info)
                    analyst.observe(info)
                    if analyst.question and time.monotonic() - analyst.last_in < 3:
                        analyst.lookup_question(db)
                if mic:
                    timing.tick(time.monotonic(), mic.last_voice)
                    enabled = (
                        mic.permit()
                        and info.get("session") == session
                        and info.get("mode") == "practice"
                    )
                    if enabled and not mic.active:
                        mic.open()
                        trace.event("microphone", active=True)
                    if not enabled and mic.active:
                        mic.close_input()
                    if mic.stream is not None and not mic.stream.active:
                        raise RuntimeError("Microphone stream stopped")
                    scenes.mic_active = mic.active
                    scenes.mic_frames = mic.sent
                    scenes.mic_overflows = mic.overflows
                if scenes:
                    if info.get("mode") == "stale":
                        if stale_since is None:
                            stale_since = time.monotonic()
                        if time.monotonic() - stale_since > 8:
                            scenes.shutdown("capture_stale")
                            break
                    else:
                        stale_since = None
                elif info.get("mode") == "stale":
                    break
                if (
                    info.get("mode") in ("idle", "stopped")
                    or info.get("session") != session
                ):
                    break
                t = (info.get("observation") or {}).get("clock")
                catalog = (
                    k.safe_status(db)
                    if not scenes
                    and t is not None
                    and (opportunity(t) or 8 <= t <= 22)
                    and info.get("sample") != engine.last_sample
                    else {}
                )
            tone = demo_tone or cli.selected_tone()
            if analyst:
                tone = analyst.active_tone(tone)
            now = time.monotonic()
            talking = bool(
                analyst
                and (now - analyst.last_in < 3 or (mic and now - mic.last_voice < 0.7))
            )
            busy = talking or now - last_audio < 0.8
            if analyst and analyst.outcome:
                line = None
            elif scenes:
                line = "danger" if engine.critical(info, now) else None
            elif demo and demo_index >= 2:
                line = (ENCORE if tone == "rage" else PLAIN_ENCORE)[demo_index - 2][0]
            else:
                line = engine.step(
                    info,
                    tone,
                    catalog,
                    time.monotonic(),
                    busy=not demo and busy,
                )
            if scenes:
                now = time.monotonic()
                if (
                    mic
                    and mic.active
                    and not line
                    and not bridge.vision.shot
                    and now - last_audio > 0.6
                    and analyst.prefetch(scenes, info, now, mic.voice_stamps)
                ):
                    trace.event("speech_prefetch", turn=analyst.inputs + 1)
                analyst.refresh(
                    scenes,
                    info,
                    tone,
                    now,
                    bool(mic and mic.active and now - mic.last_voice < 0.7),
                )
                visual = bridge.vision.poll(
                    scenes,
                    info,
                    tone,
                    now,
                    not line
                    and not busy
                    and not analyst.outcome
                    and not analyst.view_status
                    and engine.can_suggest(now, analyst.last_in, last_audio),
                )
                analyst.accept_view(bridge.vision.view)
                scenes.sent = bridge.vision.sent
                scenes.verified = bridge.vision.completed
                scenes.vision_disabled = bridge.vision.disabled
                scenes.vision_error = bridge.vision.error
                scenes.rejected = bridge.vision.rejected
                scenes.skipped = bridge.vision.skipped
                scenes.expired = bridge.vision.expired
                scenes.last_scene_ms = bridge.vision.last_ms
                scenes.audio = received
                vision_counts = (
                    scenes.sent,
                    scenes.verified,
                    scenes.rejected,
                    scenes.skipped,
                    scenes.expired,
                    scenes.vision_disabled,
                    analyst.view_status,
                )
                if vision_counts != previous_vision or bridge.vision.view:
                    previous_vision = vision_counts
                    trace.event(
                        "vision",
                        turn=analyst.inputs,
                        sent=scenes.sent,
                        verified=scenes.verified,
                        rejected=scenes.rejected,
                        reasons=dict(bridge.vision.rejection_reasons),
                        skipped=scenes.skipped,
                        expired=scenes.expired,
                        disabled=scenes.vision_disabled,
                        latency_ms=scenes.last_scene_ms,
                        status=analyst.view_status,
                        view=bridge.vision.view[1] if bridge.vision.view else None,
                    )
                if now >= next_report:
                    scenes.audio_health = await health.report(pc, output)
                    trace.event(
                        "audio",
                        turn=analyst.inputs,
                        remote_voiced_frames=remote_voiced,
                        received_frames=received,
                        output_frames=output.written if output else 0,
                        underflows=output.underflows if output else 0,
                        dropped=output.dropped if output else 0,
                        mic_frames=scenes.mic_frames,
                        mic_overflows=scenes.mic_overflows,
                        health=scenes.audio_health,
                        timing=timing.report() if turns else None,
                        usage=bridge.usage.report(),
                    )
                    next_report = now + 2
                if output:
                    scenes.output_frames = output.written
                    scenes.underflows = output.underflows
                    scenes.dropped = output.dropped
                decision = line
                if visual and not analyst.matches_scene(
                    bridge.vision.selected_evidence
                ):
                    visual = None
                if visual:
                    engine.memory.remember(
                        info["observation"]["clock"], bridge.vision.selected
                    )
                    scenes.visual_calls += 1
                    print("Scene follow-up selected", flush=True)
                    decision = bridge.vision.selected
                lesson = None
                if not busy and not decision and now >= urgent_until:
                    lesson = engine.suggest(info, analyst, scenes, now, last_audio)
                    if lesson:
                        decision = lesson
                        if lesson != "death":
                            engine.memory.remember(info["observation"]["clock"], lesson)
                        trace.event("lesson", topic=lesson, turn=analyst.inputs)
                scenes.summary = tuple(engine.memory.history)
                if (
                    not decision
                    and not busy
                    and now >= urgent_until
                    and turns
                    and mic
                    and mic.active
                    and info.get("live")
                    and not analyst.outcome
                    and not analyst.view_status
                    and not analyst.view_answer
                    and not analyst.view_requested
                    and turns.retry_question(now, mic.last_voice, analyst.question)
                ):
                    decision = "resume_question"
                if decision:
                    analyst.last_review = now
                    engine.last_call = now
                    if decision == "danger":
                        timing.tick(now, -100, urgent=True)
                        if turns:
                            turns.discard()
                            if output:
                                output.yield_to_player()
                        urgent_until = now + 4
                # The remote speaker can already be saying "checking".
                # Feed it the answer as soon as the human has finished, without
                # waiting for that acknowledgement to age out the image.
                answer = bool(
                    analyst.view_answer
                    and not decision
                    and now - analyst.last_in > 0.65
                    and (not mic or now - mic.last_voice > 0.45)
                )
                # A pending answer must not leak through a silent update first.
                # Some voice sessions speak on that update and repeat on VIEW.
                if talking and decision != "danger":
                    decision = None
                native, background = (
                    analyst.native_followups,
                    analyst.background_updates,
                )
                send = analyst.should_send(
                    now,
                    mic.last_voice if mic and mic.active else None,
                    decision,
                    answer,
                )
                if (
                    native != analyst.native_followups
                    or background != analyst.background_updates
                ):
                    trace.event(
                        "route",
                        turn=analyst.inputs,
                        action="native"
                        if native != analyst.native_followups
                        else "deferred_background",
                    )
                if send:
                    if scenes.stop.is_set():
                        break
                    # A question has priority. Refresh live observations only once
                    # per speech turn or on a substantive shift in the game.
                    status = k.safe_status(db)
                    extra = (
                        analyst.catalog_fact
                        if status.get("usable") and now - analyst.last_in < 4
                        else None
                    )
                    turn = analyst.inputs
                    hud_reply = (
                        analyst.spoken_hud(info)
                        if not decision and not answer
                        else None
                    )
                    packet = (
                        analyst.scene_call(info, tone, decision)
                        if visual
                        else analyst.packet(
                            info,
                            tone,
                            status,
                            scenes.summary,
                            decision,
                            extra,
                            answer=answer,
                            realtime=True,
                        )
                    )
                    if lesson:
                        scene = (
                            analyst.last_scene
                            if lesson == scene_lesson(analyst.last_scene)
                            else None
                        )
                        packet = tactical_packet(
                            info, tone, lesson, scene=scene, age=analyst.scene_age
                        )
                    trace.event(
                        "route",
                        turn=turn,
                        action=decision
                        or (
                            "view_answer"
                            if answer
                            else "hud_readback"
                            if hud_reply
                            else "context"
                        ),
                        tone=tone,
                        reading=analyst.reading,
                    )
                    analyst.need_context = False
                    analyst.lost_reading = False
                    # Snapshot before yielding. A new transcript fragment can
                    # request a different field while the RPC is in flight.
                    if not decision and not answer:
                        analyst.reading_sent = analyst.reading
                    if decision == "danger":
                        await asyncio.to_thread(
                            bridge.emergency, info["observation"].get("hp")
                        )
                    elif hud_reply:
                        await asyncio.to_thread(
                            bridge.readback,
                            "HUD question handled locally. Do not repeat it.",
                            hud_reply,
                        )
                    elif answer and (
                        facts := urgent_readback(info, analyst.question)
                        if analyst.view_status == "local"
                        else analyst.visual_readback()
                    ):
                        await asyncio.to_thread(bridge.speak, facts)
                    elif answer or lesson or visual:
                        await asyncio.to_thread(bridge.voice_context, packet)
                    else:
                        await asyncio.to_thread(bridge.context, packet)
                    if answer:
                        engine.answered(info, now)
                    analyst.delivered(now, decision, answer, packet, turn=turn)
                    scenes.speech_requests += int(bool(decision or answer or hud_reply))
                if turns:
                    gate = (
                        turns.held,
                        turns.fillers,
                        turns.superseded,
                        turns.interruptions,
                        turns.ducks,
                        turns.expired,
                        turns.retries,
                    )
                    if gate != previous_gate:
                        previous_gate = gate
                        trace.event(
                            "playback_gate",
                            turn=analyst.inputs,
                            held=turns.held,
                            filtered=turns.fillers,
                            superseded=turns.superseded,
                            interruptions=turns.interruptions,
                            ducks=turns.ducks,
                            expired=turns.expired,
                            retries=turns.retries,
                        )
                scenes.conversation = dict(
                    **analyst.counters(),
                    session_log=trace.status(),
                    proactive_mode="map_first",
                    speech_vision=scenes.speech_vision,
                    critical_warnings=engine.emergencies,
                    coaching_opportunities=engine.lesson_count,
                    scene_rejection_reasons=dict(bridge.vision.rejection_reasons),
                    suppressed_kill_claims=bridge.vision.blocked_kills,
                    initial_brief=True,
                    held_replies=turns.held if turns else 0,
                    filtered_acknowledgments=turns.fillers if turns else 0,
                    superseded_fragments=turns.superseded if turns else 0,
                    student_interruptions=turns.interruptions if turns else 0,
                    volume_yields=turns.ducks if turns else 0,
                    expired_replies=turns.expired if turns else 0,
                    question_retries=turns.retries if turns else 0,
                    peak_held_frames=turns.high_water if turns else 0,
                    response_timing=timing.report() if turns else None,
                    context_age_ms=round(
                        1000 * max(0, time.monotonic() - analyst.last_sent)
                    ),
                    backing_updates=bridge.mirror_updates,
                    backing_error=bridge.mirror_error,
                    usage=bridge.usage.report(),
                )
                line = None
            if demo and not line:
                raise RuntimeError("Demo event did not fire")
            if line:
                if demo:
                    line = "Demo. " + line.replace("20 seconds", "twenty seconds")
                spoken = performance(line, tone, call_index)
                call_index += 1
                before = received
                sent_before = output.written if output else 0
                transcript.clear()
                print(line, flush=True)
                heard.clear()
                await asyncio.to_thread(
                    bridge.rpc,
                    "thread/realtime/appendSpeech",
                    threadId=bridge.t,
                    text=speech_request(spoken),
                )
                if scenes:
                    scenes.speech_requests += 1
                if demo:
                    try:
                        await asyncio.wait_for(heard.wait(), 12)
                    except asyncio.TimeoutError:
                        if not extended or channel.readyState != "open":
                            raise RuntimeError(
                                audio_error or "Voice returned no audio"
                            ) from None
                        print("Silent cue, retrying once", flush=True)
                        await asyncio.to_thread(
                            bridge.rpc,
                            "thread/realtime/appendSpeech",
                            threadId=bridge.t,
                            text=speech_request(spoken),
                        )
                        await asyncio.wait_for(heard.wait(), 12)
                    # Leave space for longer performances to finish before the next demo.
                    deadline = time.monotonic() + 22
                    await asyncio.sleep(2)
                    while (
                        time.monotonic() - last_audio < 1.8 or not transcript
                    ) and time.monotonic() < deadline:
                        await asyncio.sleep(0.25)
                    print(
                        "Returned speech:",
                        "".join(transcript),
                        "frames",
                        received,
                        flush=True,
                    )
                    expected = (
                        ("bridge",)
                        if not demo_index
                        else ("cover", "sight", "ninety", "90", "peek")
                    )
                    if demo_index >= 2:
                        expected = (ENCORE if tone == "rage" else PLAIN_ENCORE)[
                            demo_index - 2
                        ][1]
                    actual = "".join(transcript).lower()
                    leaked = bool(
                        re.search(
                            r"\bsay(?: this)?[,:]|say this to|live coaching callout|perform this exact|read aloud|verbatim",
                            actual,
                        )
                    )
                    verified = received - before >= 50 and any(
                        k in actual for k in expected
                    )
                    explicit = set(
                        re.findall(r"\b(?:damn|hell|fuck\w*)\b", line.lower())
                    )
                    played = output.written - sent_before if output else 0
                    verified = verified and not leaked and (muted or played >= 50)
                    scores.append(
                        dict(
                            cue=demo_index + 1,
                            verified=verified,
                            directions_leaked=leaked,
                            audio_frames=received - before,
                            output_frames=played,
                            missing_explicit=sorted(
                                word for word in explicit if word not in actual
                            ),
                        )
                    )
                    if not verified:
                        print("Unverified cue", demo_index + 1, flush=True)
                    if demo_index < (1 + len(ENCORE) if extended else 1):
                        demo_index += 1
                        continue
                    break
            await asyncio.sleep(0.25)
        return dict(
            audio_frames=received,
            audio_health=await health.report(pc, output),
            output_frames=output.written if output else 0,
            underflows=output.underflows if output else 0,
            dropped=output.dropped if output else 0,
            muted=muted,
            checks=scores,
            passed=(
                len(scores) == (8 if extended else 2)
                and all(s["verified"] for s in scores)
                and not audio_error
                and (
                    muted
                    or (
                        output.dropped == 0
                        and output.starves == 0
                        and output.underflows == 0
                    )
                )
            )
            if demo
            else None,
            simulated=demo,
            scenes_sent=bridge.vision.sent if scenes else 0,
            scenes_verified=bridge.vision.completed if scenes else 0,
        )
    except InterruptedError:
        if not scenes or not scenes.stop.is_set():
            raise
        return dict(simulated=False, audio_frames=received, stopped=True)
    except Exception as exc:
        if scenes:
            scenes.audio_error = audio_error or type(exc).__name__
            scenes.shutdown("voice_error")
        raise
    finally:
        if mic:
            mic.close_input()
        if scenes:
            scenes.mic_active = False
            scenes.enabled = False
            scenes.shutdown("voice_ended")
            trace.event(
                "playback_end",
                remote_voiced_frames=remote_voiced,
                received_frames=received,
                output_frames=output.written if output else 0,
                underflows=output.underflows if output else 0,
                dropped=output.dropped if output else 0,
                mic_frames=scenes.mic_frames,
                mic_overflows=scenes.mic_overflows,
            )
        if db is not None:
            db.close()
        try:
            await pc.close()
            if sound_tasks:
                await asyncio.gather(*tuple(sound_tasks), return_exceptions=True)
        finally:
            try:
                if player is not None:
                    player.close()
            finally:
                if bridge:
                    await asyncio.to_thread(bridge.close)
