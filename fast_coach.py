"""Half-duplex private practice coach. No microphone in benchmark mode."""

import argparse
import json
import os
import threading
from collections import deque
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from time import perf_counter as now

import numpy as np
import sounddevice as sd
import soundfile as sf
from faster_whisper import WhisperModel

from codex_coach import PRIVATE as COACH_PRIVATE
from fast_vocabulary import DEFAULT_STT, normalize_question, vocabulary

ROOT = Path(".venv-fast")
ZIP = ROOT / "sherpa-onnx-zipvoice-distill-int8-zh-en-emilia"


def voice(path):
    import sherpa_onnx as so

    samples, rate = sf.read(path, dtype="float32")
    if (
        samples.ndim != 1
        or not 2 <= len(samples) / rate <= 15
        or not np.isfinite(samples).all()
    ):
        raise ValueError("Use a clean mono WAV of 2 to 15 seconds.")
    cfg = so.GenerationConfig()
    cfg.reference_audio = samples
    cfg.reference_sample_rate = rate
    cfg.reference_text = path.with_suffix(".txt").read_text(encoding="utf-8").strip()
    if not cfg.reference_text:
        raise ValueError("Missing reference transcript")
    cfg.num_steps = 4
    cfg.speed = 0.82
    model = so.OfflineTtsZipvoiceModelConfig(
        tokens=str(ZIP / "tokens.txt"),
        encoder=str(ZIP / "encoder.int8.onnx"),
        decoder=str(ZIP / "decoder.int8.onnx"),
        vocoder=str(ROOT / "vocos.onnx"),
        lexicon=f"{ZIP}/lexicon.txt,{ROOT}/en.txt",
    )
    tts = so.OfflineTts(
        so.OfflineTtsConfig(
            model=so.OfflineTtsModelConfig(
                zipvoice=model, num_threads=4, provider="cpu"
            )
        )
    )
    return lambda line: tts.generate(line, cfg)


STOP_TALK = COACH_PRIVATE / "fast" / "stop-talk"


def listen(deadline, session=None, events=None, *, stop_path=STOP_TALK):
    from faster_whisper.vad import get_vad_model

    vad = get_vad_model()
    buf = np.zeros(16384, dtype=np.float32)
    speech = []
    quiet = 0
    with sd.InputStream(
        samplerate=16000, channels=1, dtype="float32", blocksize=2048
    ) as mic:
        first = True
        while now() < deadline and not stop_path.exists():
            if session is not None:
                from fast_scene import practice_state as read_state

                state = read_state()
                if (
                    state.get("session") != session
                    or not state.get("live")
                    or state.get("coach", {}).get("connected")
                ):
                    return None
            if events and not speech:
                cue = events.update(state, now())
                if cue:
                    return cue
            data, _overflow = mic.read(2048)
            if first:
                print(
                    "MIC LIVE",
                    mic.active,
                    sd.query_devices(mic.device)["name"],
                    flush=True,
                )
                first = False
            buf[:-2048] = buf[2048:]
            buf[-2048:] = data[:, 0]
            active = np.max(vad(buf)[-4:]) > 0.5
            if events and not active and not speech:
                event = events.update(read_state(), now())
                if event:
                    return event
            if active and not speech:
                speech.append(buf[-8192:].copy())
            elif speech:
                speech.append(data[:, 0].copy())
            if speech:
                quiet = 0 if active else quiet + 1
                if quiet >= 4 or len(speech) >= 145:
                    print("Mic closed for response", flush=True)
                    return np.concatenate(speech)
    return None


class TurnQueue:
    """Bounded FIFO for mono 16 kHz speech. Never split a captured utterance."""

    def __init__(self, decoder=None):
        self.decoder = decoder
        self.jobs = {}
        self.ahead = None
        self.plan = self.claimed_plan = None
        self.claimed = None
        self.pending = deque()
        self.lock = threading.RLock()
        self.samples = 0
        self.speaking = False
        self.quiet_until = 0
        self.active_samples = self.silent_samples = 0
        self.interrupt_at = float("-inf")
        self.turn_start = float("-inf")
        self.continuous = False

    def observe_voice(self, active, samples):
        # Count actual VAD-positive samples, never elapsed decoder/queue time.
        # Allow one 128 ms dropout between words, without counting it as speech.
        if active:
            self.silent_samples = 0
            self.active_samples += samples
            if self.active_samples >= 5 * 16000:
                self.interrupt_at = now()
        else:
            self.silent_samples += samples
            if self.silent_samples >= 4096:
                self.active_samples = 0

    def interrupted(self, since=None):
        return (self.active_samples >= 80000 or
                self.interrupt_at > (self.turn_start if since is None else since))

    def decode_turn(self, audio):
        from fast_student import voice_control
        job = self.decoder(audio)
        self.jobs[id(audio)] = job
        def control(done):
            if done.cancelled() or done.exception() is not None:
                return
            if voice_control(done.result() or ""):
                with self.lock:
                    if self.jobs.get(id(audio)) is done:
                        self.interrupt_at = now()
            else:
                with self.lock:
                    self.prepare_head()
        job.add_done_callback(control)

    def prepare_head(self):
        # Called under the mic lock. Only submit work, never wait on Luna here.
        if self.ahead is None or self.plan is not None or not self.pending:
            return
        _, audio, end = self.pending[0]
        job = self.jobs.get(id(audio))
        if job and job.done() and not job.cancelled() and not job.exception():
            self.plan = (audio, self.ahead.submit(job.result() or "", end))

    def forget(self, audio):
        if self.plan and self.plan[0] is audio:
            if self.plan[1] is not None:
                self.plan[1].cancel()
            self.plan = None
        job = self.jobs.pop(id(audio), None)
        if job is not None:
            job.cancel()

    def enqueue(self, audio, voice_end=None):
        with self.lock:
            stamp = now()
            self.pending.append((stamp, audio, stamp if voice_end is None else voice_end))
            self.samples += len(audio)
            while len(self.pending) > 32 or self.samples > 90 * 16000:
                old = self.pending.popleft()[1]
                self.samples -= len(old)
                self.forget(old)
                print("Mic backlog overflow: oldest fragment discarded", flush=True)
            self.speaking = False
            if self.decoder and (self.continuous or len(self.pending) == 1) and 4000 <= len(audio) <= 320000:
                if np.max(np.abs(audio)) >= .01:
                    self.decode_turn(audio)
            print("Mic turn queued", len(self.pending), flush=True)

    def discard_before(self, cutoff):
        """A new match must not inherit the previous game's queued speech."""
        with self.lock:
            while self.pending and self.pending[0][2] <= cutoff:
                _, audio, _ = self.pending.popleft()
                self.samples -= len(audio)
                self.forget(audio)

    def next_turn(self):
        with self.lock:
            if not self.pending:
                return None
            self.prepare_head()
            if self.plan and self.plan[1] is not None and not self.plan[1].done():
                return None
            first = self.pending[0][0]
            # Give a speaker who paused briefly time to finish, without
            # allowing continuous speech to starve completed questions.
            if now() - first < 2 and (self.speaking or now() - self.pending[-1][0] < (.15 if self.decoder else .32)):
                return None
            # Overlap decoding with turn debounce and previous playback.
            # Keep the audio queued while decoding. Only critical HP can cut in.
            job = self.jobs.get(id(self.pending[0][1]))
            if (self.continuous or len(self.pending) == 1) and job and not job.done():
                return None
            parts = []
            size = 0
            while self.pending:
                stamp, audio, voice_end = self.pending[0]
                # Join only near-simultaneous decoder fragments. Distinct
                # questions queued behind a reply must keep their own turn.
                if parts and (self.continuous or size + len(audio) > 320000 or stamp - last > (.5 if self.decoder else 6)):
                    break
                last = stamp
                self.voice_end = voice_end
                self.pending.popleft()
                self.samples -= len(audio)
                size += len(audio)
                parts.append(audio)
            print("Mic queue ms", round((now() - first) * 1000),
                  "merged", len(parts), "remaining", len(self.pending), flush=True)
            self.dequeued = now()
            audio = parts[0] if len(parts) == 1 else np.concatenate(parts)
            self.claimed_plan = self.plan[1] if self.plan and self.plan[0] is audio else None
            self.plan = None
            job = self.jobs.pop(id(audio), None)
            self.claimed = (audio, job) if job else None
            for part in parts:
                self.forget(part)
            if self.claimed_plan is not None:
                self.prepare_head()
            return audio

    def transcript(self, stt, audio):
        ready, self.claimed = self.claimed, None
        if ready and ready[0] is audio:
            return ready[1].result()
        # A merged turn must be decoded as one utterance.
        if self.decoder:
            return self.decoder(audio).result()
        return transcribe(stt, audio)


class MatchMic(TurnQueue):
    """Keep headset input independent of synthesis and speaker playback."""

    def __init__(self, session, deadline, stop_path, decoder=None):
        super().__init__(decoder)
        self.continuous = True
        self.stop = threading.Event()
        self.started = threading.Event()
        self.error = None
        self.thread = threading.Thread(
            target=self._capture, args=(session, deadline, stop_path), daemon=True
        )
        self.thread.start()

    def _capture(self, session, deadline, stop_path):
        try:
            self.capture(session, deadline, stop_path)
        except Exception as exc:
            self.error = exc
        finally:
            self.started.set()

    def check_ready(self):
        if not self.started.wait(15):
            raise SystemExit("Microphone startup timed out. Check the default Windows recording device.")
        self.check_health()
        if not getattr(self, "ready", False):
            raise SystemExit("Microphone stopped before receiving input. Check the device and match.")

    def check_health(self):
        if self.error is not None:
            raise SystemExit(f"Microphone failed: {self.error}. Check Windows microphone access and the default input.") from self.error

    def capture(self, session, deadline, stop_path):
        from codex_coach import read_state
        from faster_whisper.vad import get_vad_model

        vad = get_vad_model()
        buf = np.zeros(16384, dtype=np.float32)
        speech = []
        quiet = 0
        with sd.InputStream(samplerate=16000, channels=1, dtype="float32", blocksize=2048) as mic:
            while not self.stop.is_set() and now() < deadline and not stop_path.exists():
                data, overflow = mic.read(2048)
                state = read_state()
                if state.get("session") != session or state.get("mode") != "practice" or state.get("coach", {}).get("connected"):
                    return
                if not getattr(self, "ready", False):
                    if not mic.active or not len(data):
                        raise RuntimeError("No active input stream")
                    device_name = sd.query_devices(mic.device)["name"]
                    self.ready = True
                    print("MIC LIVE", mic.active, device_name, "continuous", flush=True)
                    self.started.set()
                if overflow:
                    print("Mic overflow", flush=True)
                buf[:-2048] = buf[2048:]
                buf[-2048:] = data[:, 0]
                active = np.max(vad(buf)[-4:]) > 0.5
                self.observe_voice(active, len(data))
                if active:
                    voice_end = now()
                if active and not speech:
                    self.speaking = True
                    speech.append(buf[-8192:].copy())
                elif speech:
                    speech.append(data[:, 0].copy())
                if speech:
                    quiet = 0 if active else quiet + 1
                    if quiet >= 4 or len(speech) >= 145:
                        self.enqueue(np.concatenate(speech), voice_end)
                        speech = []
                        quiet = 0

    def close(self):
        self.stop.set()
        self.thread.join(2)


def record():
    if input("Enter to record, q to exit > ").strip().lower() == "q":
        return None
    chunks = []
    with sd.InputStream(
        samplerate=16000,
        channels=1,
        dtype="float32",
        callback=lambda data, *_: chunks.append(data[:, 0].copy()),
    ):
        input("Recording locally. Press Enter to send transcript > ")
    return np.concatenate(chunks) if chunks else np.empty(0)


def transcribe(stt, audio, prompt=None):
    segments, _ = stt.transcribe(
        audio,
        language="en",
        initial_prompt=prompt or vocabulary(),
        beam_size=1,
        condition_on_previous_text=False,
        temperature=0,
    )
    return " ".join(s.text.strip() for s in segments).strip()


def warm_during_intro(voice, budget=0):
    # Cached greetings bypass CUDA entirely. Compile the streaming kernels
    # once while the greeting plays. Do not count this as slow live speech
    # or change the selected backend because a warm-up failed.
    if getattr(voice, "cpu", True) or hasattr(voice.engine, "server_ms"):
        return
    start = now()
    try:
        for level in (2, 1, 1):
            # The two normal references alternate. Avoid starting another
            # cold encode near the end of the cached introduction.
            if level == 1 and now() - start + .95 > budget:
                break
            for _ in voice.engine.stream({"level": level, "text": "Ready."}):
                pass
        print("Silent CUDA warm-up ms", round(1000 * (now() - start)), flush=True)
    except (SystemExit, OSError, RuntimeError, ValueError) as exc:
        print("CUDA warm-up unavailable", type(exc).__name__, flush=True)


def primed(seconds, elapsed, conversational):
    # Qwen normally sends 240, 320, 640 ms. Start after two packets only
    # when generation has demonstrated at least 2x playback throughput.
    if conversational and seconds >= .55 and elapsed <= seconds * .5:
        return True
    return seconds >= (.65 if conversational else 1.4)


def read_ahead(source, pool):
    """Drain one token-bounded speech response while PortAudio blocks."""
    from queue import SimpleQueue
    packets = SimpleQueue()
    end = object()

    def produce():
        try:
            for pcm in source:
                packets.put(pcm)
        finally:
            packets.put(end)

    future = pool.submit(produce)

    def consume():
        while True:
            piece = packets.get()
            if piece is end:
                future.result()
                return
            yield piece

    return consume()


def buffered(stream, rate, label):
    start = last = now()
    pieces = []
    samples = 0
    deficit = 0
    for piece in stream:
        stamp = now()
        if pieces:
            deficit = max(deficit, stamp - last - samples / rate)
        else:
            last = stamp
        if not piece.size or not np.isfinite(piece).all():
            raise RuntimeError("Invalid buffered audio")
        pieces.append(piece)
        samples += len(piece)
    if not samples:
        raise RuntimeError("Empty audio")
    print(
        "Audio buffered",
        label,
        "render_ms",
        round(1000 * (now() - start)),
        "duration_ms",
        round(1000 * samples / rate),
        "stream_shortfall_ms",
        round(1000 * deficit),
        flush=True,
    )
    return pieces


def write_audio(device, chunk, label, faults=None):
    if device.write(np.ascontiguousarray(chunk)):
        if faults is not None:
            faults.add("underflow")
        print("Playback underflow", label, flush=True)


def write_interruptible(device, chunk, events, faults=None, background_mic=None):
    for start in range(0, len(chunk), 2880):
        block = chunk[start : start + 2880]
        talking = background_mic is not None and background_mic.interrupted()
        if talking or events.critical(now()):
            n = min(len(block), 240)
            write_audio(
                device, block[:n] * np.linspace(1, 0, n, dtype=np.float32), "fade"
            )
            print("Speech yielded to microphone" if talking else "Yielding audio to critical event", flush=True)
            return False
        write_audio(device, block, "reply", faults)
    return True


def delivery_packet(raw, recent, tone):
    label, sep, text = raw.partition("|")
    level = (
        int(label.strip())
        if sep and label.strip() in ("1", "2", "3", "4", "5", "6")
        else 1
    )
    # Keep the roast in the words. Only an explicit major escalation
    # after nine ordinary replies can switch away from the normal voice.
    if level > 2 and (len(recent) < 9 or any(x > 2 for x in recent[-9:])):
        level = min(level, 2)
    level = min(level, {"calm": 1, "dry": 2}.get(tone, 6))
    recent.append(level)
    return {"level": level, "text": (text if sep else raw).strip() or "Say that again?"}


def stale_view(scene, current, timestamp, stage):
    age = timestamp - scene["stamp"]
    banner = current["observation"].get("respawn_banner")
    from fast_scene import same_life
    if 0 <= age <= 5 and banner is False and same_life(scene, current):
        return False
    print("Skipped outdated visual call", stage, "age_ms", round(age * 1000),
          "respawn_banner", banner, flush=True)
    return True


def banter_ready(state, last, t, busy):
    from fast_scene import eligible
    return (not busy and t - last >= 75 and eligible(state)
            and (state["observation"].get("hp") or 0) > 100)


def run(args, stack):
    def trace(kind, **fields):
        if os.environ.get("FASTCOACH_PLAYTEST") == "1":
            print(json.dumps({"at": time.time(), "kind": kind, **fields}), flush=True)

    codex_speech = getattr(args, "codex_speech", False)
    lightweight = getattr(args, "light_output", None)
    output = None
    stop_path = COACH_PRIVATE / "stop-luna-speech" if codex_speech else STOP_TALK
    started_ns = time.time_ns()
    session = None
    memory = None
    ahead = None

    def completed(kind, text, topic=None):
        if memory is None:
            return
        from codex_coach import read_state as current_state
        current = current_state()
        if current.get("session") == session and current.get("live"):
            memory.played(kind, text, (current.get("observation") or {}).get("clock"), topic)

    def finish_lead():
        status = sd.wait()
        if memory is not None and not getattr(status, "output_underflow", False):
            completed(event or "danger", spoken if event else warning)

    if args.mode == "practice":
        from fast_cues import CALL, urgent, warm
        from fast_scene import practice_state as read_state

        state = read_state()
        if not state.get("live") or state.get("coach", {}).get("connected"):
            raise SystemExit("Start a plain private practice observer first.")
        session = state["session"]
    if args.vision and not args.auto:
        from codex_coach import PRIVATE, atomic_text
        from fast_scene import practice_state as read_state
        from fast_scene import request_scene

        pool = stack.enter_context(ThreadPoolExecutor(max_workers=1))
        print(
            "Private practice: one current game image per question goes to Codex with your transcript. Uses plan allowance."
        )
    demo = args.mode == "bench"
    with subprocess.Popen(
        [
            ".venv/Scripts/python.exe",
            "fast_text.py",
            getattr(args, "reply_model", None) or args.model,
            "demo" if demo else args.mode,
            "codex-speech"
            if codex_speech
            else "adaptive"
            if args.adaptive
            else "fixed",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as worker:
        def load_decoder():
            options = dict(device="cpu", compute_type="int8", cpu_threads=4)
            if args.auto or codex_speech:
                # The installer already downloaded both model snapshots.
                # Avoid a remote revision lookup in the match startup path.
                try:
                    return WhisperModel(args.stt, local_files_only=True, **options)
                except (OSError, ValueError):
                    if codex_speech:
                        raise
            return WhisperModel(args.stt, **options)

        retry_model = None
        retry_unavailable = False

        def retry_transcription(audio):
            nonlocal retry_model, retry_unavailable
            if retry_unavailable or args.stt not in ("base.en", "tiny.en"):
                return ""
            if args.stt == "base.en":
                # Empty greedy decode. Reuse the warmed model once without
                # vocabulary bias. No extra model or raw audio persistence.
                try:
                    segments, _ = stt.transcribe(
                        audio, language="en", beam_size=3,
                        condition_on_previous_text=False, temperature=0,
                    )
                    return " ".join(s.text.strip() for s in segments).strip()
                except (OSError, ValueError, RuntimeError) as exc:
                    print("Base retry failed", type(exc).__name__, flush=True)
                    return ""
            try:
                if retry_model is None:
                    retry_model = WhisperModel("base.en", device="cpu", compute_type="int8",
                                               cpu_threads=4, local_files_only=True)
                return transcribe(retry_model, audio, vocabulary(memory))
            except (OSError, ValueError, RuntimeError) as exc:
                retry_unavailable = True
                print("Local transcription retry unavailable", type(exc).__name__, flush=True)
                return ""

        def prepare_decoder():
            model = load_decoder()
            transcribe(model, np.zeros(16000, dtype=np.float32))
            return model

        warming = None
        if args.auto and args.hands_free and not codex_speech:
            decode_pool = stack.enter_context(ThreadPoolExecutor(max_workers=1))
            warming = decode_pool.submit(prepare_decoder)
        else:
            stt = None if args.auto and not args.hands_free else load_decoder()
        version = None
        if lightweight:
            from fast_light import Output
            output = Output(lightweight, COACH_PRIVATE / "fast", stop_path)
            stack.callback(output.close)
        elif codex_speech:
            from codex_speech import RATE, SpeechClient

            rate = RATE
        elif args.version_d:
            from version_d import VersionD, LocalVoice

            version = VersionD(False) if args.version_d == "2080" else LocalVoice(args.version_d == "cpu")
            stack.callback(version.close)
            render = version.stream
            rate = 24000
        elif args.pocket:
            from pocket_tts import TTSModel

            engine = TTSModel.load_model()
            state = engine.get_state_for_audio_prompt(
                args.reference or args.voice or "marius"
            )
            rate = engine.sample_rate

            def render(line):
                for chunk in engine.generate_audio_stream(state, line):
                    yield chunk.numpy().reshape(-1)
        else:
            speak = voice(args.reference or ROOT / "reference.wav")
            rate = 24000

            def render(line):
                output = speak(line)
                if output.sample_rate != rate:
                    raise RuntimeError("Unexpected sample rate")
                yield np.asarray(output.samples, dtype=np.float32)

        try:
            if worker.stdout.readline().strip() != "ready":
                raise SystemExit("Coach unavailable.")
            if codex_speech:
                print(
                    "Local Whisper -> Luna -> AI-generated Codex speech. "
                    "Codex receives the transcript and enabled game context. Plan usage applies.",
                    flush=True,
                )
                speaker = SpeechClient()
                stack.callback(speaker.close)
                render = speaker.stream
                if stop_path.exists():
                    if stop_path.stat().st_mtime_ns >= started_ns:
                        return
                    stop_path.unlink(missing_ok=True)
            talk = args.mode == "talk" or args.hands_free
            deadline = now() + 1800
            if (talk or args.auto) and not codex_speech:
                stop_path.unlink(missing_ok=True)
            if warming is not None:
                stt = warming.result()
            elif talk:
                transcribe(stt, np.zeros(16000, dtype=np.float32))
            events = None
            if args.auto:
                from codex_coach import selected_tone
                from fast_auto import (
                    Events,
                    Replay,
                    cache,
                    review_message,
                )
                from fast_tactics import LINES, Watch, objective_line
                from fast_student import conversation_busy


                print(
                    "Reaction warmup. Codex receives up to 90 gameplay checks of up to three frames each, up to three historical frames per death, and question frames. Uses plan allowance. Mic:",
                    talk,
                    flush=True,
                )
                # Cache preparation includes cold CUDA kernels and reference
                # encoding. Only count consecutive slow renders during play.
                from fast_reactions import Deck, GREETING, Greeting, RoastPause, speech_text
                roast = RoastPause()
                reactions = Deck(COACH_PRIVATE / "fast") if lightweight else (
                    {"danger": np.concatenate(list(render(CALL)))}
                    if codex_speech
                    else cache(version.prime, COACH_PRIVATE / "fast")
                )
                if not codex_speech and not lightweight:
                    trace("reaction_cache", hits=reactions.hits)
                initial = read_state()
                if initial.get("session") != session or not initial.get("live"):
                    return
                events = Events(initial)
                if not codex_speech:
                    from fast_memory import MatchMemory
                    memory = MatchMemory(COACH_PRIVATE / "fast", initial)
                    stack.callback(memory.close)
                    events.memory = memory
                replay = Replay(session)
                stack.callback(replay.close)
                events.watch = Watch(
                    args.model, replay, args.player if not codex_speech else None, memory
                )
                stack.callback(events.watch.close)
                if args.adaptive and not codex_speech:
                    from fast_opening import Director
                    events.watch.director = Director(args.model)
                    stack.callback(events.watch.director.close)
                from fast_auto import AutoInbox

                events = AutoInbox(events)
                events.roast_only = lambda: not codex_speech and selected_tone() == "rage"
                events.cached = getattr(reactions, "cached", None)
                greeting = Greeting(COACH_PRIVATE / "fast")
                events.thread.start()
                stack.callback(events.close)
                lead_audio = None if lightweight else reactions["danger"]
                if not lightweight and args.adaptive and not stop_path.exists() and os.getenv("FASTCOACH_RESUME") != session:
                    # Warm silently. The cached greeting is separate from lane coaching.
                    warm_during_intro(version, 3.0)
            else:
                lead_audio = warm(version.render) if session and args.adaptive else None
            last_lead = -100
            headset = None
            audio_pool = (stack.enter_context(ThreadPoolExecutor(max_workers=1))
                          if args.auto and not codex_speech else None)
            if talk and args.auto and not codex_speech:
                def submit_speech(audio):
                    job = decode_pool.submit(transcribe, stt, audio, vocabulary(memory))
                    job.add_done_callback(lambda _: events.wake.set())
                    return job

                headset = MatchMic(session, deadline, stop_path, submit_speech)
                stack.callback(headset.close)
                headset.check_ready()
                from fast_parallel import Ahead
                ahead = Ahead(worker, read_state, memory, replay, events, stop_path, session)
                headset.ahead = ahead
                if lightweight:
                    output.headset = headset
            if args.auto:
                print("Automatic coaching ready", flush=True)
            recent = []
            last_banter = -100

            def expired_reply():
                nonlocal last_banter
                if lightweight or not args.auto or codex_speech or event or had_lead or stop_path.exists():
                    return
                from codex_coach import selected_tone
                state = read_state()
                busy = bool(events.pending or (headset and (headset.speaking or headset.pending)))
                if (state.get("session") != session or selected_tone() != "rage"
                        or not banter_ready(state, last_banter, now(), busy)):
                    return
                text, pcm = reactions.take("banter")
                last_banter = now()
                faults = set()
                with sd.OutputStream(samplerate=rate, channels=1, dtype="float32") as out:
                    if write_interruptible(out, pcm, events, faults, headset) and not faults:
                        trace("banter_played", text=text)
                        completed("banter", text)
                reactions.prime("banter")

            i = 0
            while not demo or i < args.runs:
                event = None
                followup = False
                if headset is not None:
                    headset.turn_start = now()
                intent = None
                if codex_speech and (stop_path.exists() or now() >= deadline):
                    break
                if codex_speech and session:
                    from fast_auto import running

                    if not running(read_state(), session):
                        break
                if (args.auto and memory is not None and not lightweight
                        and not stop_path.exists() and not events.critical(now())
                        and greeting.checked != memory.data.get("match_epoch")
                        and greeting.claim(memory, time.time())):
                    if reactions.cached(GREETING, 2):
                        pcm = reactions.synthesize(GREETING, 2)
                        with sd.OutputStream(samplerate=rate, channels=1, dtype="float32") as out:
                            if write_interruptible(out, pcm, events, background_mic=headset):
                                completed("intro", GREETING)
                                print("Cached greeting played", flush=True)
                if headset is not None:
                    headset.check_health()
                    if stop_path.exists() or now() >= deadline or not headset.thread.is_alive():
                        headset.check_health()
                        break
                    current = read_state()
                    if current.get("session") != session:
                        break
                    if not current.get("live"):
                        continue
                    from fast_student import next_input
                    headset.discard_before(events.reset_at)
                    audio = next_input(events, headset, current, now())
                    followup = roast.poll_mic(current, now(), audio, headset,
                                              output if lightweight else None)
                    if followup:
                        audio = "death"
                    if audio is None:
                        events.wait(.05 if headset.pending else .15)
                        continue
                elif args.auto and not talk:
                    if stop_path.exists() or now() >= deadline:
                        break
                    current = read_state()
                    audio = events.update(current, now())
                    followup = roast.poll(current, now(), audio is not None, output if lightweight else None)
                    if followup:
                        audio = "death"
                    if audio is None:
                        events.wait(.15)
                        continue
                elif demo:
                    audio = str(ROOT / "sample.wav")
                elif talk:
                    audio = events.update(read_state(), now()) if events else None
                    if audio is None:
                        audio = listen(deadline, session, events, stop_path=stop_path)
                else:
                    audio = record()
                if audio is None:
                    break
                if args.auto and isinstance(audio, str):
                    event = audio
                    if event == "stop" or stop_path.exists():
                        break
                    start = heard = now()
                    current = read_state()
                    from fast_auto import running

                    if not running(current, session):
                        break
                    if current["events"] != events.count:
                        continue
                    if event in ("analysis", "defense") or event in LINES:
                        from fast_scene import eligible

                        if (
                            (selected_tone() != "rage" and not str(events.issue).startswith("brief:{"))
                            or not eligible(current)
                            or (current["observation"].get("hp") or 0) <= 100
                        ):
                            continue
                        level, text = (
                            (2, events.line)
                            if event in ("analysis", "defense")
                            else (LINES[event][0], objective_line(event, COACH_PRIVATE / "fast"))
                        )
                        text = speech_text(text, proactive=True)
                        if not text:
                            continue
                        level = min(level, 2)
                        render_start = now()
                        previous_hits = getattr(reactions, "hits", 0)
                        print("Tactical cue", event, flush=True)
                        briefing = None
                        if str(events.issue).startswith("brief:{"):
                            from fast_opening import valid
                            briefing = json.loads(events.issue[6:])
                            if not valid(briefing, memory.context(current)):
                                continue
                            level = 1
                        if lightweight:
                            if current["gaps"] == events.gap and (
                                    events.defense_valid(current, now()) if event=="defense"
                                    else now() - events.stamp < 11):
                                output.show(text, current["observation"].get("clock"), events,
                                            priority="clip" if events.cached_turn else "generated")
                                completed(event, text, events.issue)
                            continue
                        if not codex_speech and str(events.issue).startswith(("matchup:", "objective:", "defense:", "lane:", "laning:", "radar:", "lane-threat:")):
                            pieces = [reactions.synthesize(text, level)]
                        else:
                            pieces = buffered(
                                render({"level": level, "text": text}), rate, event
                            )
                            if not codex_speech:
                                from fast_levels import levelled
                                pieces = [levelled(np.concatenate(pieces))]
                        check = read_state()
                        metrics = dict(event=event, issue=events.issue, session=session,
                                       clock=current["observation"].get("clock"),
                                       frame_ms=round((now()-events.stamp)*1000),
                                       cached=getattr(reactions, "hits", 0) > previous_hits,
                                       render_ms=round((now()-render_start)*1000))
                        if stop_path.exists() or not running(check, session):
                            return
                        issue = str(events.issue)
                        # A named contact can move while a reply is playing.
                        if issue.startswith("radar:"):
                            lifetime = 6
                        elif issue.startswith("objective:"):
                            lifetime = 17
                        elif event == "defense" or issue.startswith("lane:"):
                            lifetime = 8
                        else:
                            lifetime = 11 if event == "analysis" else 5
                        if (
                            not eligible(check)
                            or check["events"] != events.count
                            or (check["observation"].get("hp") or 0) <= 100
                            # A question can arrive while Qwen renders a routine
                            # observation. Yield before starting that sentence.
                            or (event != "defense" and conversation_busy(headset, now()))
                            or (not events.defense_valid(check, now()) if event == "defense"
                                else now() - events.stamp > lifetime)
                            or check["gaps"] != events.gap
                            or (briefing and not valid(briefing, memory.context(check)))
                            or (
                                event not in ("gank", "close_pressure")
                                and current["observation"]["hp"]
                                - check["observation"]["hp"]
                                >= 100
                            )
                        ):
                            print("Skipped before playback", event, flush=True)
                            trace("tactical_skipped", **metrics,
                                  eligible=eligible(check), life_ok=check["events"] == events.count,
                                  gap_ok=check["gaps"] == events.gap, hp=check["observation"].get("hp"))
                            continue
                        faults = set()
                        with sd.OutputStream(
                            samplerate=rate, channels=1, dtype="float32"
                        ) as output:
                            samples = np.concatenate(pieces)
                            metrics["first_write_ms"] = round(1000 * (now() - events.stamp))
                            print(
                                "Tactical first write",
                                event,
                                "frame_ms",
                                round(1000 * (now() - events.stamp)),
                                flush=True,
                            )
                            if not codex_speech and not write_interruptible(
                                output, samples, events, faults, headset
                            ):
                                trace("tactical_interrupted", **metrics)
                                continue
                            if codex_speech:
                                write_audio(output, samples, event)
                        print("Tactical played", event, flush=True)
                        if not faults:
                            trace("tactical_played", text=text, **metrics)
                            completed(event, text, events.issue)
                        else:
                            trace("tactical_audio_fault", **metrics)
                        continue
                    if event in ("death", "again") and not current.get(
                        "banner_confirmed"
                    ):
                        continue
                    hp = current["observation"].get("hp")
                    if event not in ("death", "again") and (
                        not hp
                        or current.get("banner_confirmed")
                        or (event == "danger" and hp > 100)
                        or (event == "recovered" and hp < 200)
                    ):
                        continue
                    if memory is not None and event in ("drop", "recovered"):
                        from fast_auto import crowded_reaction
                        if crowded_reaction(event, current["observation"].get("clock"), memory.playback()):
                            continue
                    lead = False
                    tail = 0
                    if followup:
                        tail = roast.remaining - 1
                        roast.remaining = 0
                        if not roast.poll_valid(current) or conversation_busy(headset, now()):
                            continue
                    if event in ("death", "again") and not (events.cached_turn or followup):
                        # Only non-roast modes request an automatic review.
                        message = review_message(current, replay.snapshot(), now())
                    else:
                        if selected_tone() != "rage":
                            continue
                        if event in ("death", "again") and not followup and not codex_speech:
                            deck = reactions if lightweight else reactions.deck
                            tail = len(deck.sequence(event)) - 1
                        if lightweight:
                            spoken = reactions.take(event)
                            output.show(spoken, current["observation"].get("clock"), events,
                                        priority="danger" if event == "danger" else "clip")
                            completed(event, spoken)
                            if tail:
                                roast.arm(tail, current, now(), spoken)
                            continue
                        if event == "danger":
                            if now() - last_lead <= 18:
                                continue
                            last_lead = now()
                        if codex_speech:
                            if event == "danger":
                                sd.play(reactions[event], rate)
                                sd.wait()
                            continue
                        spoken, pcm = reactions.take(event)
                        trace("reaction_queued", event=event, text=spoken)
                        print("Automatic reaction", event, flush=True)
                        faults = set()
                        with sd.OutputStream(samplerate=rate, channels=1, dtype="float32") as out:
                            if write_interruptible(out, pcm, events, faults, None if event == "danger" else headset) and not faults:
                                completed(event, spoken)
                                if tail:
                                    roast.arm(tail, current, now(), spoken)
                        reactions.prime(event)
                        continue
                else:
                    if not demo and (
                        len(audio) < 4000
                        or len(audio) > 16000 * 20
                        or np.max(np.abs(audio)) < 0.01
                    ):
                        print("Empty, quiet or too long. Try again.")
                        continue
                    start = now()
                    if args.vision and not args.auto:
                        scene = pool.submit(
                            request_scene, read_state(), PRIVATE, atomic_text
                        )
                    question = (headset.transcript(stt, audio) if headset is not None
                                else transcribe(stt, audio, vocabulary(memory)))
                    if headset is not None and not question:
                        question = retry_transcription(audio)
                        print("Mic retry", "recovered" if question else "empty", flush=True)
                    if args.auto and question:
                        question = normalize_question(question)
                    heard = now()
                    trace("speech_input", session=session, stt_ms=round((heard-start)*1000),
                          words=len(question.split()), audio_ms=round(len(audio)/16))
                    if not question:
                        if headset is not None:
                            print("Mic skipped: empty transcript", flush=True)
                        if demo:
                            raise RuntimeError("Empty benchmark transcript")
                        continue
                    if talk and (
                        stop_path.exists()
                        or headset is None and question.lower().strip(" .!?,")
                        in {
                            "stop",
                            "stop coach",
                            "stop coaching",
                            "end session",
                            "stop listening",
                            "enough",
                            "stop talking",
                        }
                    ):
                        break
                    if headset is not None:
                        from fast_student import route, expects_answer, ignored_reason
                        clock = (read_state().get("observation") or {}).get("clock")
                        intent = route(question, expects_answer(memory.playback(), clock))
                        print("Mic route", intent, "words", len(question.split()), flush=True)
                        if intent == "ignore":
                            print("Mic filtered", ignored_reason(question), "clock", clock,
                                  "audio_ms", round(len(audio)/16), flush=True)
                        trace("student_route", session=session, clock=clock, intent=intent)
                        if intent != "ignore":
                            # A real question or command takes the next turn.
                            roast.remaining = 0
                        if intent == "stop":
                            break
                        if intent in ("ignore", "silence"):
                            continue
                    lead = False
                    if lead_audio is not None and now() - last_lead >= 35:
                        from codex_coach import selected_tone

                        current = read_state()
                        if (
                            current.get("session") == session
                            and urgent(question, current)
                            and selected_tone() == "rage"
                        ):
                            warning = CALL
                            if args.auto and not codex_speech:
                                warning, lead_audio = reactions.take("danger")
                            sd.play(lead_audio, rate)
                            last_lead = now()
                            lead = True
                            print(
                                "Local warning queued",
                                round(1000 * (last_lead - start)),
                                "ms",
                                flush=True,
                            )
                    frames = []
                    if args.auto:
                        from fast_scene import fresh, visual_question

                        if visual_question(question) or (
                            codex_speech and speaker.needs_view(question)
                        ):
                            frames = replay.snapshot()
                            if frames and not fresh(frames[-1], read_state()):
                                frames = []
                    message = (
                        {
                            "question": question,
                            "scene": (frames[-1] if frames else None)
                            if args.auto
                            else (scene.result() if args.vision else None),
                            "lead": warning if lead else None,
                        }
                        if args.vision or lead
                        else question
                    )
                if codex_speech and stop_path.exists():
                    break
                sent_at = now()
                prepared = (ahead.reuse(headset.claimed_plan, question, intent)
                            if ahead and not event and not lead else None)
                if prepared:
                    message, line = prepared
                elif memory is not None and isinstance(message, dict):
                    from fast_parallel import attach_context
                    attach_context(message, memory, read_state(), intent)
                elif isinstance(message, dict):
                    from fast_scene import worker_frame
                    if message.get("scene"):
                        message["scene"] = worker_frame(message["scene"])
                    if message.get("history"):
                        message["history"] = [worker_frame(f) for f in message["history"]]
                if headset is not None and not event and headset.voice_end <= events.reset_at:
                    continue
                trace("luna_request", event=event)
                if not prepared and not ahead:
                    worker.stdin.write(json.dumps(message) + "\n")
                    worker.stdin.flush()
                if args.auto and not codex_speech and lead:
                    reactions.prime(event or "danger")
                elif session and args.adaptive and not args.auto and lead:
                    lead_audio = warm(version.render)
                if not prepared:
                    if ahead:
                        line = ahead.exchange(message)
                    else:
                        response = worker.stdout.readline()
                        if not response:
                            raise SystemExit("Text worker stopped.")
                        line = json.loads(response)
                if args.auto and events.reset_at >= sent_at:
                    if lead:
                        sd.wait()
                    continue
                if line and event in ("death", "again") and not codex_speech:
                    from fast_reactions import death_followup
                    line = death_followup(line, spoken if lead else "", memory.playback())
                trace("luna_response", event=event, skipped=line is None,
                      wait_ms=round(1000 * (now() - sent_at)))
                if line is None:
                    if headset is not None and not event:
                        print("Mic reply unavailable: text worker returned no answer", flush=True)
                    if lead:
                        finish_lead()
                    continue
                if codex_speech:
                    text = line.pop("answer")
                    speaker.record(
                        "luna_answer",
                        question=message["question"]
                        if isinstance(message, dict)
                        else message,
                        answer=text,
                        **line,
                    )
                    line = text
                if args.adaptive:
                    from codex_coach import selected_tone

                    line = delivery_packet(line, recent, selected_tone())
                    if args.auto:
                        line["text"] = speech_text(line["text"])
                        if not line["text"]:
                            if lead:
                                finish_lead()
                            continue
                    if event in ("death", "again"):
                        line["level"] = recent[-1] = min(2, line["level"])
                answered = now()
                if (talk or args.auto or codex_speech) and stop_path.exists():
                    break
                if codex_speech and session:
                    current = read_state()
                    if not running(current, session):
                        break
                    if not speaker.still_relevant(message, current, now()):
                        speaker.record("stale_before_speech")
                        print("Skipped stale answer before speech", flush=True)
                        continue
                from contextlib import nullcontext

                had_lead = lead
                expired = False
                if session and args.vision and not codex_speech and message.get("scene"):
                    from fast_auto import running
                    current = read_state()
                    if not running(current, session):
                        break
                    if stale_view(message["scene"], current, now(), "before_synthesis"):
                        if lead:
                            finish_lead()
                        expired_reply()
                        continue
                if lightweight:
                    from fast_auto import running
                    current = read_state()
                    if not running(current, session):
                        break
                    if event and (current["events"] != message["review"] or not current.get("banner_confirmed")):
                        continue
                    output.show(line["text"], current["observation"].get("clock"), events)
                    completed(event or "answer", line["text"])
                    continue
                chunks = []
                source = render(line)
                if codex_speech:
                    # Wait for the prebuffer before starting PortAudio. Keep
                    # streaming the rest while the first blocks are playing.
                    from itertools import chain

                    source = chain((next(source),), source)
                if args.auto and not codex_speech:
                    # Shorter prebuffer for live questions on the headset.
                    pending = []
                    count = 0
                    buffering_since = now()
                    for block in source:
                        pending.append(block)
                        count += len(block)
                        if primed(count / rate, now() - buffering_since,
                                  headset is not None and not event):
                            break
                    print("Primed ms", round(count * 1000 / rate), flush=True)
                    from fast_levels import stream as level_stream
                    source = read_ahead(level_stream(pending, source), audio_pool)
                    if lead:
                        finish_lead()
                        lead = False
                stream = (
                    nullcontext()
                    if demo
                    else sd.OutputStream(samplerate=rate, channels=1, dtype="float32")
                )

                skipped = False
                faults = set()
                with stream as device:
                    for chunk in source:
                        if codex_speech and stop_path.exists():
                            return
                        if not chunk.size or not np.isfinite(chunk).all():
                            raise RuntimeError("Invalid audio")
                        if not chunks:
                            ready = now()
                        chunks.append(chunk)
                        if device is not None:
                            if lead:
                                sd.wait()
                                lead = False
                            if session:
                                current = read_state()
                                if (
                                    not current.get("live")
                                    or current.get("session") != session
                                    or ((talk or args.auto) and stop_path.exists())
                                ):
                                    return
                                if (
                                    codex_speech
                                    and len(chunks) == 1
                                    and not speaker.still_relevant(
                                        message, current, now()
                                    )
                                ):
                                    speaker.record("stale_before_playback")
                                    skipped = True
                                    break
                                if (
                                    event
                                    and len(chunks) == 1
                                    and (
                                        current["events"] != message["review"]
                                        or not current.get("banner_confirmed")
                                    )
                                ):
                                    print("Skipped before playback", event, flush=True)
                                    skipped = True
                                    break
                                if len(chunks) == 1 and (
                                    args.vision
                                    and message["scene"]
                                    and stale_view(message["scene"], current, now(), "before_playback")
                                ):
                                    expired = True
                                    skipped = True
                                    break
                            if args.auto and not codex_speech:
                                if not event and headset is not None and len(chunks) == 1:
                                    # Include the endpoint delay and queued playback, even
                                    # when Whisper completed before the turn was claimed.
                                    write_at = now()
                                    print("Mic reply timing ms", json.dumps({
                                        "voice_end_to_queue_exit": round(1000 * (headset.dequeued - headset.voice_end)),
                                        "queue_exit_to_text": round(1000 * (heard - headset.dequeued)),
                                        "text_to_answer": round(1000 * (answered - heard)),
                                        "answer_to_first_write": round(1000 * (write_at - answered)),
                                        "voice_end_to_first_write": round(1000 * (write_at - headset.voice_end)),
                                    }), flush=True)
                                if not write_interruptible(device, chunk, events, faults, headset):
                                    skipped = True
                                    break
                            else:
                                write_audio(device, chunk, event or "reply", faults)
                if skipped:
                    if codex_speech:
                        # Drain this numbered utterance before the next request.
                        for _ in source:
                            if stop_path.exists():
                                return
                    elif args.auto:
                        for _ in source:
                            pass
                        if expired:
                            expired_reply()
                    continue
                pcm = np.concatenate(chunks) if chunks else None
                if pcm is None or np.max(abs(pcm)) < 0.001:
                    raise RuntimeError("No speech")
                if memory is not None and not faults:
                    completed(event or "answer", line["text"])
                    if headset is not None and not event:
                        headset.quiet_until = now() + 1.5
                i += 1
                if demo:
                    folder = Path("private/fast")
                    folder.mkdir(parents=True, exist_ok=True)
                    prefix = (
                        f"version-d-{args.version_d}-"
                        if version
                        else (
                            "codex-speech-"
                            if codex_speech
                            else "pocket-"
                            if args.pocket
                            else ""
                        )
                    )
                    sf.write(
                        folder / f"{prefix}{args.model}-{args.stt}-{i}.wav", pcm, rate
                    )
                if codex_speech:
                    speaker.metrics(start, heard, answered, ready)
                if talk or args.auto:
                    if args.adaptive and version:
                        trace("reply_played", event=event, text=line["text"],
                              level=line["level"], engine=version.gpu,
                              audio_ready_ms=round(1000 * (ready - start)),
                              voice_buffer_ms=round(1000 * (ready - answered)),
                              server_ms=version.server_ms)
                    print(
                        "Reply played",
                        line["level"] if args.adaptive else "fixed",
                        i,
                        round(1000 * (ready - start)),
                        "ms to audio",
                        flush=True,
                    )
                    continue
                print(
                    json.dumps(
                        {
                            "model": args.model,
                            **(
                                {
                                    "gpu": version.gpu,
                                    "server_ms": version.server_ms,
                                    "version_d": args.version_d,
                                }
                                if version
                                else {}
                            ),
                            "stt": args.stt,
                            "run": i,
                            "question": question,
                            "answer": line,
                            "stt_ms": round(1000 * (heard - start)),
                            "text_ms": round(1000 * (answered - heard)),
                            "tts_ms": round(1000 * (ready - answered)),
                            "total_ms": round(1000 * (ready - start)),
                            "duration_ms": round(1000 * len(pcm) / rate),
                        }
                    ),
                    flush=True,
                )

        finally:
            if ahead:
                with headset.lock:
                    headset.ahead = None
                ahead.close()
            worker.stdin.close()


def arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["bench", "practice", "talk"])
    parser.add_argument(
        "--model", choices=["gpt-6-luna", "gpt-5.6-luna"], default="gpt-6-luna"
    )
    parser.add_argument("--reply-model", choices=["gpt-6-luna", "gpt-5.6-luna", "gpt-6-sol"],
                        help="Override the question and death-review model only. Automatic vision keeps --model.")
    parser.add_argument("--stt", choices=["tiny.en", "base.en"], default=DEFAULT_STT)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument(
        "--reference",
        type=Path,
        help="Authorized WAV with matching .txt transcript",
    )
    parser.add_argument("--pocket", action="store_true")
    parser.add_argument("--voice", choices=["marius", "javert", "charles", "alba"])
    parser.add_argument("--version-d", choices=["2080", "local", "cpu"])
    parser.add_argument(
        "--codex-speech",
        action="store_true",
        help="Use built-in Codex scripted speech with local Whisper and Luna. Uses plan allowance.",
    )
    parser.add_argument("--light-output", choices=["openai","text"],
                        help="Skip all local voice synthesis and cached audio in automatic practice")
    parser.add_argument("--adaptive", action="store_true")
    parser.add_argument(
        "--vision",
        action="store_true",
        help="Send one current game window per private practice question",
    )
    mic_mode = parser.add_mutually_exclusive_group()
    mic_mode.add_argument(
        "--hands-free",
        action="store_true", default=None,
        help="Enable automatic microphone turns during private practice",
    )
    mic_mode.add_argument("--no-mic", action="store_true", help="Disable microphone for automatic private practice")
    parser.add_argument(
        "--player", help="Exact private bot player tag for kill and assist checks"
    )
    parser.add_argument(
        "--auto",
        action="store_true",
        help="Private practice coaching with microphone enabled by default. Use --no-mic to opt out.",
    )
    args = parser.parse_args(argv)
    if args.no_mic and not args.auto:
        parser.error("--no-mic requires automatic private practice")
    if args.hands_free is None:
        args.hands_free = args.auto and not args.no_mic
    if args.light_output and (not args.auto or args.codex_speech or args.version_d
                              or args.pocket or args.voice or args.reference):
        parser.error("--light-output requires --auto without local voice or --codex-speech flags")
    if not (args.codex_speech or args.version_d or args.pocket or args.voice or args.reference):
        args.adaptive = True
    if args.codex_speech and (
        args.version_d or args.pocket or args.voice or args.reference or args.adaptive
    ):
        parser.error(
            "Codex speech uses a built-in voice. Remove local voice and cloning options."
        )
    if args.auto:
        args.vision = True
        args.adaptive = not args.codex_speech
    if (args.vision or args.hands_free) and args.mode != "practice":
        parser.error(
            "Vision and hands-free practice require a private practice observer."
        )
    if args.version_d == "cpu":
        args.adaptive = True
    if args.adaptive and not args.light_output:
        if args.version_d == "2080":
            parser.error("Adaptive voices are local only")
        args.version_d = args.version_d or "local"
    if args.version_d and (args.voice or args.pocket or args.reference):
        parser.error("Version D has a fixed reference and engine.")
    if args.voice and args.reference:
        parser.error("Choose a stock voice or a reference WAV.")
    if args.voice:
        args.pocket = True
    return args


def main(args):
    from fast_light import LocalVoiceUnavailable
    try:
        with ExitStack() as stack:
            run(args, stack)
    except LocalVoiceUnavailable as exc:
        if not args.auto or args.version_d != "local" or STOP_TALK.exists():
            raise SystemExit(str(exc)) from exc
        # Release the entire audio/cache stack before switching. The observer
        # stays live and MatchMemory restores the same observer session.
        from fast_light import detect
        args.light_output = "text" if detect() == "text" else "openai"
        args.version_d = None
        print("Local voice unavailable:", exc, "Switching to", args.light_output, flush=True)
        with ExitStack() as stack:
            run(args, stack)


if __name__ == "__main__":
    main(arguments())
