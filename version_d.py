"""Authenticated Version D transport. No public inference socket."""

import base64
import io
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

LAB = Path("private/fast/lab")
class VersionD:
    def __init__(self, local, cpu=False, standard=False):
        self.local = local
        if not local:
            raise SystemExit("This distribution only supports local Qwen synthesis.")
        command = [sys.executable, "-u", str(Path("version_d_worker.py").resolve())]
        if cpu:
            command.append("--cpu")
        elif local and standard:
            command.append("--standard")
        self.p = subprocess.Popen(
            command, cwd=LAB, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
        )
        try:
            ready = self.read()
            self.gpu = ready["gpu"]
            self.profile = ready.get("profile")
            print("CoachMetro voice:", self.gpu, file=sys.stderr)
        except BaseException:
            self.close()
            raise

    def read(self):
        line = self.p.stdout.readline()
        if not line:
            raise SystemExit(
                "Version D unavailable. Check the local Qwen installation and version-d-server.log."
            )
        return json.loads(line)

    def stream(self, line):
        if not self.local:
            yield from self.render(line)
            return
        # Audition the initial buffer before handing anything to the device.
        # Never restart a sentence once playback has started.
        for attempt in range(3):
            chunks = self._stream_local(line)
            try:
                first = next(chunks)
                if attempt < 2 and np.count_nonzero(abs(first) >= .999) > 4:
                    continue
                yield first
                yield from chunks
                return
            finally:
                chunks.close()

    def _stream_local(self, line):
        data = line if isinstance(line, dict) else {"level": 6, "text": line}
        self.p.stdin.write(json.dumps({**data, "stream": True}) + "\n")
        self.p.stdin.flush()
        pending = bytearray()
        started = False
        done = False
        try:
            while True:
                packet = self.read()
                if "server_ms" in packet:
                    self.server_ms = packet["server_ms"]
                    self.take = packet.get("take")
                    done = True
                    break
                pending.extend(base64.b64decode(packet["pcm"], validate=True))
                if started or len(pending) >= 11520:
                    started = True
                    yield (
                        np.frombuffer(bytes(pending), dtype="<i2").astype(np.float32)
                        / 32768
                    )
                    pending.clear()
            if pending:
                yield np.frombuffer(pending, dtype="<i2").astype(np.float32) / 32768
        finally:
            # Finish the packet even if a stale call was dropped before playback.
            if not done and self.p.poll() is None:
                while "server_ms" not in self.read():
                    pass

    def render(self, line):
        self.p.stdin.write(json.dumps(line) + "\n")
        self.p.stdin.flush()
        packet = self.read()
        self.server_ms = packet["server_ms"]
        self.take = packet.get("take")
        import soundfile as sf
        samples, rate = sf.read(
            io.BytesIO(base64.b64decode(packet["wav"], validate=True)), dtype="float32"
        )
        if rate != 24000 or samples.ndim != 1:
            raise ValueError("Unexpected Version D WAV format")
        yield samples

    def close(self):
        try:
            self.p.stdin.close()
        except BrokenPipeError:
            pass
        self.p.stdout.close()
        self.p.wait(timeout=75)


class LocalVoice:
    """Retry standard CUDA once. Pocket is explicit legacy mode only."""

    def __init__(self, cpu=False):
        self.cpu = cpu
        self.slow = 0
        try:
            self.engine = VersionD(True, cpu=cpu)
        except (SystemExit, OSError, RuntimeError):
            if cpu:
                raise
            self.engine = None
            self.fallback("CUDA startup failed")

    def fallback(self, reason):
        # A failed performance decoder need not cost the player the selected
        # voice. Retry once with the lower-memory decoder, never on one slow turn.
        retry_standard = (getattr(self.engine, "profile", None) == "cuda_perf"
                          and reason == "CUDA synthesis failed")
        if self.engine is not None:
            self.engine.close()
            self.engine = None
        self.slow = 0
        if retry_standard:
            print("CUDA synthesis failed, retrying standard Qwen", file=sys.stderr, flush=True)
            try:
                self.engine = VersionD(True, standard=True)
                return
            except (SystemExit, OSError, RuntimeError, ValueError):
                reason = "standard Qwen unavailable"
        from fast_light import LocalVoiceUnavailable
        raise LocalVoiceUnavailable(reason)

    @property
    def gpu(self):
        return self.engine.gpu

    def render(self, line):
        yield from self.stream(line, buffered=True)

    def prime(self, line):
        yield from self.stream(line, background=True)

    def stream(self, line, buffered=False, background=False):
        if not self.cpu and not background and self.slow >= 4:
            self.fallback("four consecutive severely delayed live renders")
        samples = 0
        try:
            fn = self.engine.render if self.cpu or buffered else self.engine.stream
            for block in fn(line):
                samples += len(block)
                yield block
            self.server_ms = self.engine.server_ms
        except (SystemExit, OSError, RuntimeError, ValueError):
            if self.cpu:
                raise
            self.fallback("CUDA synthesis failed")
            if not samples:
                yield from self.stream(line, buffered, background)
            else:
                self.server_ms = None
            return
        if not self.cpu and not background:
            slow = self.server_ms >= 2500 and self.server_ms >= samples / 24
            self.slow = self.slow + 1 if slow else 0

    def close(self):
        if self.engine is not None:
            self.engine.close()
