"""Scripted OpenAI output for CoachMetro. Private pipes only, never a microphone.

The parent runs in .venv-fast. Only the speech worker needs .venv's WebRTC stack.
"""

import asyncio
import base64
import json
import queue
import re
import secrets
import subprocess
import sys
import threading
import time
from contextlib import closing, redirect_stdout
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
RATE = 24000
BLOCK = RATE // 10
MAX_SECONDS = 20


def script(value):
    if isinstance(value, dict):
        value = value["text"]
    if not isinstance(value, str):
        raise ValueError("Expected a speech line")
    text = " ".join(value.split()).replace('"', "'")
    if not text or len(text) > 320:
        raise ValueError("Empty or overlong speech line")
    return text


def words(text):
    return re.findall(r"\w+", text.casefold().replace("’", "").replace("'", ""))


class SpeechClient:
    """One bounded request at a time. Never send a transcript, image or PCM upstream."""

    def __init__(self):
        self.log = (
            ROOT
            / "private"
            / "luna-speech"
            / (time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(4) + ".jsonl")
        )
        self.log.parent.mkdir(parents=True, exist_ok=True)
        print("Private text and timing log", self.log, flush=True)
        self.process = subprocess.Popen(
            [
                str(ROOT / ".venv/Scripts/python.exe"),
                "-u",
                str(Path(__file__).resolve()),
                "--worker",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            cwd=ROOT,
        )
        self.messages = queue.Queue(maxsize=256)
        self.closed = threading.Event()
        self.number = 0
        self.reader = threading.Thread(target=self._receive, daemon=True)
        self.reader.start()
        try:
            if self._next(time.monotonic() + 65) != {"ready": RATE}:
                raise RuntimeError("Codex speech failed to start")
        except BaseException:
            self.close()
            raise

    def record(self, event, **fields):
        with self.log.open("a", encoding="utf8") as f:
            print(json.dumps(dict(event=event, at=time.time(), **fields)), file=f)

    @staticmethod
    def needs_view(question):
        return bool(
            re.search(
                r"\b(?:who[m]? (?:am i|are we) playing|hero|character|snap ?shot|screen ?shot|what happened|what did i just do)\b",
                question,
                re.I,
            )
        )

    @staticmethod
    def still_relevant(message, state, now):
        if not isinstance(message, dict):
            return True
        if "review" in message:
            return bool(
                state.get("banner_confirmed")
                and state.get("events") == message["review"]
            )
        scene = message.get("scene")
        if not scene:
            return True
        hud = state.get("observation") or {}
        return (
            scene["session"] == state.get("session")
            and 0 <= now - scene["stamp"] <= 5
            and type(hud.get("clock")) is int
            and 0 <= hud["clock"] - scene["clock"] <= 5
            and hud.get("respawn_banner") is False
            and scene.get("life", state.get("events")) == state.get("events")
            and scene.get("gap", state.get("gaps")) == state.get("gaps")
        )

    def metrics(self, start, heard, answered, ready):
        timings = dict(
            stt_ms=round((heard - start) * 1000),
            luna_and_context_ms=round((answered - heard) * 1000),
            speech_ms=round((ready - answered) * 1000),
            total_ms=round((ready - start) * 1000),
        )
        self.record("turn", line=self.number, **timings)
        print("Luna timing", json.dumps(timings), flush=True)

    def _receive(self):
        try:
            for line in self.process.stdout:
                self.messages.put(json.loads(line), timeout=2)
        except (OSError, ValueError, queue.Full):
            pass
        finally:
            self.closed.set()

    def _next(self, deadline):
        while (left := deadline - time.monotonic()) > 0:
            try:
                return self.messages.get(timeout=min(0.2, left))
            except queue.Empty:
                if self.closed.is_set() and self.messages.empty():
                    raise RuntimeError("Codex speech worker disconnected") from None
        raise TimeoutError("Codex speech timed out")

    def stream(self, value):
        text = script(value)
        self.number += 1
        number = self.number
        self.record("speech_request", line=number, text=text)
        line = json.dumps({"id": number, "text": text})
        self.process.stdin.write(line.encode("ascii") + b"\n")
        self.process.stdin.flush()
        start = time.monotonic()
        samples = 0
        first_ms = None
        while True:
            packet = self._next(start + 35)
            if packet.get("id") != number:
                raise RuntimeError("Mismatched speech response")
            if "done" in packet:
                if not samples or packet["done"] != samples:
                    raise RuntimeError("Incomplete speech stream")
                info = dict(
                    line=number,
                    first_block_ms=first_ms,
                    duration_ms=round(samples * 1000 / RATE),
                    transcript_match=packet["match"],
                )
                self.record("speech_result", transcript=packet["transcript"], **info)
                print("Codex speech", json.dumps(info), flush=True)
                return
            raw = base64.b64decode(packet["pcm"], validate=True)
            if not raw or len(raw) % 2 or len(raw) > BLOCK * 2:
                raise ValueError("Invalid speech block")
            if not samples:
                first_ms = round((time.monotonic() - start) * 1000)
            samples += len(raw) // 2
            if samples > MAX_SECONDS * RATE:
                raise ValueError("Speech too long")
            yield np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768

    def close(self):
        p = self.process
        try:
            p.stdin.close()
        except OSError:
            pass
        try:
            p.wait(6)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        self.reader.join(1)
        p.stdout.close()


class Utterance:
    """Gate leading silence, retain short pauses and buffer the first 240 ms."""

    def __init__(self, text):
        self.expected = words(text)
        self.parts = []
        self.pending = bytearray()
        self.started = self.last_voice = None
        self.samples = 0
        self.turn_finished = False

    def receive(self, pcm, voiced, now):
        if voiced:
            self.last_voice = now
            if self.started is None:
                self.started = now
        if self.started is None:
            self.pending.extend(pcm)
            del self.pending[: -int(RATE * 2 * 0.06)]
            return
        if now - self.last_voice <= 0.30:
            self.pending.extend(pcm)
        if self.samples + len(self.pending) // 2 > RATE * MAX_SECONDS:
            raise ValueError("Overlong speech")

    def finished(self, now):
        if self.last_voice is None:
            return False
        # Control events may precede the last RTP packet by several seconds.
        # Never truncate on turn.done by itself.
        quiet = now - self.last_voice
        return quiet >= 1.2 or (
            quiet >= 0.45 and self.turn_finished and self.match() is True
        )

    def match(self):
        if not self.parts:
            return None
        return self.expected == words("".join(self.parts))

    def blocks(self, final=False):
        if not final and not self.samples and len(self.pending) < RATE * 2 * 0.24:
            return
        while len(self.pending) >= BLOCK * 2 or (final and self.pending):
            part = self.pending[: BLOCK * 2]
            del self.pending[: BLOCK * 2]
            self.samples += len(part) // 2
            yield base64.b64encode(part).decode("ascii")


async def serve(bridge, emit):
    import aiortc
    import av

    from codex_coach import selected_tone

    pc = aiortc.RTCPeerConnection(aiortc.RTCConfiguration(iceServers=[]))
    # aiortc's base audio track emits silence. No device, input audio or game feed.
    pc.addTrack(aiortc.AudioStreamTrack())
    channel = pc.createDataChannel("oai-events")
    ready = asyncio.Event()
    broken = asyncio.Event()
    current = None

    @channel.on("open")
    def opened():
        ready.set()

    @channel.on("close")
    def closed():
        broken.set()

    @channel.on("message")
    def receive(raw):
        try:
            event = json.loads(raw)
        except (ValueError, TypeError):
            return
        if not isinstance(event, dict):
            return
        if event.get("type") == "error":
            broken.set()
        if current is None:
            return
        item = event.get("item") or {}
        if isinstance(item, dict) and item.get("type") == "output_transcript":
            current.parts.append(item.get("text") or "")
        if event.get("type") in {"turn.done", "response.done"}:
            current.turn_finished = True

    @pc.on("track")
    async def audio(track):
        converter = av.AudioResampler(format="s16", layout="mono", rate=RATE)
        try:
            while True:
                frame = await track.recv()
                for chunk in converter.resample(frame):
                    if current is not None:
                        pcm = chunk.to_ndarray()
                        voiced = int(pcm.max()) > 150 or int(pcm.min()) < -150
                        current.receive(pcm.tobytes(), voiced, time.monotonic())
        except (aiortc.mediastreams.MediaStreamError, ValueError):
            pass
        finally:
            broken.set()

    try:
        await pc.setLocalDescription(await pc.createOffer())
        await asyncio.to_thread(bridge.start, pc.localDescription.sdp, selected_tone())
        deadline = time.monotonic() + 15
        while not bridge.answer:
            if time.monotonic() >= deadline:
                raise TimeoutError("No voice answer")
            await asyncio.to_thread(bridge.get, deadline)
        await pc.setRemoteDescription(
            aiortc.RTCSessionDescription(sdp=bridge.answer, type="answer")
        )
        await asyncio.wait_for(ready.wait(), 10)
        emit(ready=RATE)
        while line := await asyncio.to_thread(sys.stdin.buffer.readline):
            request = json.loads(line)
            number, text = request["id"], script(request["text"])
            if broken.is_set():
                raise RuntimeError("Speech connection closed")
            current = Utterance(text)
            start = time.monotonic()
            await asyncio.to_thread(bridge.speak, text)
            while True:
                now = time.monotonic()
                if broken.is_set():
                    raise RuntimeError("Speech connection failed")
                if (current.started is None and now - start > 12) or now - start > 32:
                    raise TimeoutError("Speech response timed out")
                final = current.finished(now)
                for block in current.blocks(final):
                    emit(id=number, pcm=block)
                if final:
                    emit(
                        id=number,
                        done=current.samples,
                        match=current.match(),
                        transcript="".join(current.parts)[:600],
                    )
                    current = None
                    break
                await asyncio.sleep(0.02)
    finally:
        await pc.close()


def main():
    from codex_coach import PRIVATE
    from deadlockcoach.observer import exclusive
    from deadlockcoach.voice import Bridge

    protocol = sys.stdout

    def emit(**packet):
        print(json.dumps(packet), file=protocol, flush=True)

    with (
        redirect_stdout(sys.stderr),
        exclusive(PRIVATE / "voice.lock", "coach voice"),
        closing(Bridge()) as bridge,
    ):
        asyncio.run(serve(bridge, emit))


if __name__ == "__main__" and sys.argv[1:] == ["--worker"]:
    main()
