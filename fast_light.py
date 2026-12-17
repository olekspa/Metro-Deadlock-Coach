"""Resource selection and local captions with optional subscription speech."""
import os
import subprocess
import threading
import time
from pathlib import Path


class LocalVoiceUnavailable(Exception):
    """Signal the automatic practice runner to retire the local voice worker."""


def choose(vram, ram, cpus):
    # Free MiB at game startup, not advertised capacity. Conservative starting
    # thresholds for the WebRTC worker. Explicit launcher choices take priority.
    if (ram is not None and ram < 2048) or (cpus and cpus <= 2):
        return "text"
    if vram is None or vram < 3072 or (ram is not None and ram < 4096):
        return "openai"
    return "local"


def detect():
    import ctypes
    vram = ram = None
    try:
        out = subprocess.check_output(["nvidia-smi", "--query-gpu=memory.free",
                                       "--format=csv,noheader,nounits"],
                                      text=True, timeout=3, stderr=subprocess.DEVNULL)
        vram = int(out.strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    if os.name == "nt":
        class Memory(ctypes.Structure):
            _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32),
                        ("total", ctypes.c_uint64), ("available", ctypes.c_uint64),
                        ("rest", ctypes.c_uint64 * 5)]
        info = Memory()
        info.length = ctypes.sizeof(info)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(info)):
            ram = info.available // 1048576
    cpus = os.cpu_count()
    print("Free MiB: VRAM", vram, "RAM", ram, "logical CPUs", cpus, flush=True)
    selected = choose(vram, ram, cpus)
    if selected == "local" and not Path("private/fast/lab/cuda06/qwen.gguf").is_file():
        return "openai"
    return selected


class Output:
    """Immediate captions, then critical HP, generated speech and reactions in FIFO order."""
    def __init__(self, mode, folder, stop_path):
        self.path = Path(folder) / "live-coach.txt"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.stop_path = stop_path
        self.stop = threading.Event()
        self.condition = threading.Condition()
        self.queue = []
        self.worker = None
        self.headset = None
        self.finished_at = 0.0
        self.danger_epoch = 0
        if mode == "openai":
            self.worker = threading.Thread(target=self.run, daemon=True)
            self.worker.start()
        print("Coach output:", mode, " | Captions:", self.path, flush=True)

    def show(self, text, clock, events, priority="generated"):
        if self.stop.is_set() or self.stop_path.exists():
            return
        stamp = f"{clock//60}:{clock%60:02}" if isinstance(clock,int) else "--"
        line = f"[{stamp}] Coach Metro > {text}"
        print(line, flush=True)
        try:
            self.path.write_text(line + "\n", encoding="utf8")
        except OSError:
            pass
        if self.worker and self.worker.is_alive():
            with self.condition:
                rank = {"danger": 0, "generated": 1, "clip": 2}[priority]
                if rank == 0:
                    self.danger_epoch += 1
                    self.queue = [item for item in self.queue if item[0] != 0]
                self.queue.append((rank, time.perf_counter(), text, events,
                                   events.events.count, events.events.gaps))
                self.queue.sort(key=lambda item: item[0])
                del self.queue[32:]
                self.condition.notify()

    def last_finish(self):
        with self.condition:
            if self.worker and self.worker.is_alive():
                return None if self.queue else self.finished_at
            return 0.0

    def run(self):
        from contextlib import closing
        try:
            from codex_speech import SpeechClient, RATE
            import sounddevice as sd
            with closing(SpeechClient()) as client:
                print("OpenAI subscription speech connected", flush=True)
                while not self.stop.is_set():
                    with self.condition:
                        self.finished_at = time.perf_counter()
                        self.condition.wait_for(lambda: self.queue or self.stop.is_set())
                        if self.stop.is_set():
                            return
                        self.finished_at = None
                        rank, stamp, text, events, life, gap = self.queue.pop(0)
                        epoch = self.danger_epoch
                    def obsolete():
                        return (self.stop.is_set() or self.stop_path.exists()
                                or events.reset_at >= stamp or epoch != self.danger_epoch
                                or (rank != 0 and self.headset is not None and self.headset.interrupted(stamp))
                                or (rank != 0 and events.critical(time.perf_counter()))
                                or events.events.count != life or events.events.gaps != gap)
                    if obsolete() or time.perf_counter()-stamp > (3, 15, 30)[rank] or len(text)>320:
                        continue
                    with sd.OutputStream(samplerate=RATE, channels=1, dtype="float32") as device:
                        muted = False
                        for block in client.stream(text):
                            muted = muted or obsolete()
                            if not muted:
                                device.write(block)
        except (Exception, SystemExit) as exc:
            print("OpenAI speech unavailable. Continuing text only.", type(exc).__name__, flush=True)

    def close(self):
        with self.condition:
            self.stop.set()
            self.condition.notify()
        if self.worker:
            self.worker.join(4)
