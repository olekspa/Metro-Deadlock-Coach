"""One private loopback audio.cpp instance per CoachMetro session. Stdlib only."""

import base64
import hashlib
import json
import os
import random
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

MODEL_HASH = "92641a8022d521efd79a5db45e952589b3f2b781680f9abfcf26f075d37b86c6"
REF_HASH = "31f59e9de920b136b6c034e9896e03a355010516613e6a4492e2eeaa581dc128"


NORMAL = (
    "trim.wav",
    "On our boxes. Can you please kill her? She's one HP. Okay? Okay, Mirage?",
)
FRUSTRATED_D = (
    "aggressive/frustrated-d.wav",
    "I tried to push their base when you defended!",
)
VOICES = {
    1: NORMAL,
    2: NORMAL,
    3: ("aggressive/annoyed.wav", "Okay, like a fucking brain rot, bro!"),
    4: FRUSTRATED_D,
    5: FRUSTRATED_D,
    6: (
        "ref.wav",
        "That's really cool. No, that's... That should work that way! That should work that way!",
    ),
}


LOCAL_HASH = "c7d0e6c9485a25ae1f6a4c0796f0023230a0051c44cbd2bd05d73770f2cce637"


class Rotation:
    def __init__(self, groups, picks=None):
        if len(groups) != 6 or any(len(g) != 3 or len({r[0] for r in g}) != 3 for g in groups):
            raise ValueError("Expected three distinct takes per delivery")
        self.groups = []
        for level, group in enumerate(groups, 1):
            keep = (picks or {}).get(str(level), [])
            selected = [pair for pair in group if Path(pair[0]).stem in keep]
            self.groups.append(selected or group)
        self.bags = {}
        self.last = {}
        self.previous = None

    def pick(self, level, text):
        key = " ".join(text.lower().split())
        avoid = {self.previous, self.last.get(key)}
        bag = self.bags.setdefault(level, [])
        choices = [r for r in bag if r[0] not in avoid]
        if not choices:
            bag[:] = self.groups[level - 1]
            choices = [r for r in bag if r[0] not in avoid]
            if not choices:
                choices = [r for r in bag if r[0] != self.previous] or bag
        take = random.choice(choices)
        bag.remove(take)
        self.previous = self.last[key] = take[0]
        return take


def local_qwen_options(free_mib, requested):
    # Stateful streaming caches additional decoder graphs. Leave space for
    # game allocations above the ~3 GiB observed in the 1440p load test.
    options = {"qwen3_tts.voice_prompt_cache_slots": "8"}
    if requested in (None, "cuda_perf") and free_mib >= 5120:
        options["qwen3_tts.perf_mode"] = "cuda_perf"
    return options


def main():
    root = Path.cwd()
    local = os.name == "nt"
    engine = root / "cuda06" if local else root
    pocket = local and "--cpu" in sys.argv
    model = "pocket" if pocket else "qwen"
    rotation = None
    if local:
        groups = json.loads((engine / "voices.json").read_text())
        prefs = engine / "approved.json"
        picks = json.loads(prefs.read_text()).get(model, {}) if prefs.exists() else {}
        rotation = Rotation(groups, picks)
        for group in groups:
            for ref, words in group:
                if not (root / ref).is_file() or not words:
                    raise SystemExit("Missing voice reference: " + ref)
    checks = [(engine / "qwen.gguf", LOCAL_HASH if local else MODEL_HASH)]
    if pocket:
        checks = [(engine / "pocket.gguf", "3f71cf6a51f93c2f2e554e98970a3f49fb9a98d0c64bed5a815e65be3d2ff588")]
    if not local:
        checks.append((root / "ref.wav", REF_HASH))
    for name, expected in checks:
        with open(name, "rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                raise SystemExit("Version D hash mismatch: " + str(name))
    gpu = "Pocket TTS CPU"
    if not pocket:
        gpu = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.free", "--format=csv,noheader,nounits"],
            text=True,
        ).strip()
        if len(gpu.splitlines()) != 1 or (
            os.name != "nt" and "2080 SUPER" not in gpu.upper()
        ):
            raise SystemExit("Unexpected GPU: " + gpu)
        # Local 0.6B CUDA uses ~1.8 GiB in our measurements. Keep extra
        # headroom for working buffers and the larger remote checkpoint.
        if int(gpu.split(",")[-1]) < (3072 if local else 4200):
            raise SystemExit("Insufficient free VRAM for Qwen: " + gpu)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    cfg = {
        "host": "127.0.0.1",
        "port": port,
        "backend": "cpu" if pocket else "cuda" if local else "vulkan",
        "device": 0,
        "threads": 4,
        "lazy_load": False,
        "models": [
            {
                "id": model,
                "family": "pocket_tts" if pocket else "qwen3_tts",
                "path": str(engine / (model + ".gguf")),
                "task": "tts",
                "mode": "streaming" if os.name == "nt" else "offline",
            }
        ],
    }
    if local and not pocket:
        # The one-slot default re-encodes the reference on every take change.
        # Keep all eight distinct approved Qwen prompts in this worker.
        requested = "standard" if "--standard" in sys.argv else os.environ.get("FASTCOACH_QWEN_PROFILE")
        options = local_qwen_options(int(gpu.split(",")[-1]), requested)
        cfg["models"][0]["session_options"] = options
        profile = options.get("qwen3_tts.perf_mode", "standard")
        if profile == "standard" and requested in (None, "cuda_perf"):
            profile += " (less than 5 GiB free)"
        print("Qwen profile:", profile, file=sys.stderr, flush=True)
    runtime = root if pocket else engine
    exe = runtime / ("audiocpp_server.exe" if local else "audiocpp_server")
    http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with (
        tempfile.TemporaryDirectory(dir=root) as tmp,
        open("pocket-server.log" if pocket else "version-d-server.log", "wb") as log,
    ):
        config = Path(tmp) / "server.json"
        config.write_text(json.dumps(cfg))
        proc = subprocess.Popen(
            [str(exe), "--config", str(config)],
            cwd=runtime,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
        )
        try:
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError("See version-d-server.log")
                try:
                    with http.open(url + "/health", timeout=2) as resp:
                        if resp.status == 200:
                            if local and json.load(resp).get("backend") != cfg["backend"]:
                                raise RuntimeError("Wrong audio backend")
                            break
                except OSError:
                    time.sleep(0.2)
            else:
                raise TimeoutError("Version D startup timeout")
            print(json.dumps({"gpu": gpu, "profile": profile if local and not pocket else None}), flush=True)
            for line in sys.stdin:
                packet = json.loads(line)
                level, spoken = (
                    (packet["level"], packet["text"])
                    if isinstance(packet, dict)
                    else (6, packet)
                )
                ref, words = rotation.pick(level, spoken) if rotation else VOICES[level]
                data = {
                    "model": model,
                    "voice_ref": str(root / ref),
                    "reference_text": words,
                    "input": spoken,
                    "response_format": "wav",
                    "seed": 42,
                    "max_tokens": 180,
                }
                streaming = (
                    isinstance(packet, dict)
                    and packet.get("stream")
                    and os.name == "nt"
                )
                if streaming:
                    data.update(stream=True, stream_format="sse", response_format="pcm")
                request = urllib.request.Request(
                    url + "/v1/audio/speech",
                    data=json.dumps(data).encode(),
                    headers={"Content-Type": "application/json"},
                )
                start = time.monotonic()
                with http.open(request, timeout=60) as resp:
                    if streaming:
                        finished = False
                        for raw in resp:
                            if not raw.startswith(b"data:"):
                                continue
                            body = raw[5:].strip()
                            if body == b"[DONE]":
                                break
                            event = json.loads(body)
                            if event["type"] == "speech.audio.delta":
                                print(json.dumps({"pcm": event["audio"]}), flush=True)
                            elif event["type"] == "speech.audio.done":
                                finished = True
                            elif "error" in event["type"]:
                                raise RuntimeError("Qwen stream failed")
                        if not finished:
                            raise RuntimeError("Incomplete Qwen audio")
                        print(
                            json.dumps(
                                {"server_ms": round((time.monotonic() - start) * 1000),
                                 "take": Path(ref).stem}
                            ),
                            flush=True,
                        )
                        continue
                    wav = resp.read()
                ms = round((time.monotonic() - start) * 1000)
                print(
                    json.dumps(
                        {"server_ms": ms, "take": Path(ref).stem,
                         "wav": base64.b64encode(wav).decode()}
                    ),
                    flush=True,
                )
        finally:
            proc.terminate()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


if __name__ == "__main__":
    main()
