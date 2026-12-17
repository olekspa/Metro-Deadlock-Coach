"""Private, match-scoped text diagnostics. No raw audio, frames, RPC envelopes or credentials."""

import json
import queue
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path


def _summary(path):
    """Read only the final record. An active or truncated log has no final receipt."""
    try:
        with path.open("rb") as handle:
            handle.seek(0, 2)
            handle.seek(max(0, handle.tell() - 65536))
            last = handle.read().splitlines()
        if last:
            event = json.loads(last[-1])
            if isinstance(event, dict) and event.get("event") == "session_end":
                return dict(
                    ended=True,
                    reason=event.get("reason"),
                    dropped_records=event.get("dropped_records"),
                    records=event.get("seq"),
                )
    except (OSError, ValueError):
        pass
    return dict(ended=False)


def session_files(private):
    parent = Path(private).absolute() / "sessions"
    if not parent.is_dir() or parent.resolve() != parent:
        return []
    result = []
    for p in sorted(parent.glob("match-*"), reverse=True):
        if not p.is_dir() or p.resolve() != p:
            continue
        timeline = p / "events.jsonl"
        transcript = p / "transcript.txt"
        if timeline.resolve() != timeline or transcript.resolve() != transcript:
            continue
        result.append(
            dict(
                directory=str(p),
                timeline=timeline.is_file(),
                transcript=transcript.is_file(),
                **_summary(timeline),
            )
        )
    return result


class Dialogue:
    """Group interleaved recognition deltas for reading. JSONL preserves exact order."""

    def __init__(self, stream):
        self.stream = stream
        self.groups = {}
        self.last_ms = -1
        self.turn = None
        self.length = 0

    def add(self, item):
        if (
            item["turn"] != self.turn
            or item["ms"] - self.last_ms > 2200
            or self.length >= 16384
        ):
            self.flush()
        self.turn = item["turn"]
        self.last_ms = item["ms"]
        self.length += len(item["text"])
        self.groups.setdefault(item["speaker"], (item, []))[1].append(item["text"])

    def flush(self):
        for speaker, (item, parts) in self.groups.items():
            clock = item["clock"]
            label = f"{clock // 60}:{clock % 60:02d}" if type(clock) is int else "--:--"
            words = " ".join("".join(parts).split())
            if words:
                self.stream.write(
                    f"[{label} | +{item['ms'] / 1000:.2f}s | turn {item['turn']}] {speaker}  {words}\n"
                )
        self.groups.clear()
        self.length = 0


class SessionLog:
    """Enqueue small immutable records only. All formatting and file IO run off the voice loop."""

    def __init__(self, private, enabled=True):
        self.directory = None
        self.error = None
        self.dropped = 0
        self.start = time.monotonic()
        self.clock = None
        self.sample = None
        self.observer_state = None
        self.closed = False
        self.worker = None
        self.pending = queue.Queue(maxsize=4096)
        if not enabled:
            return
        try:
            parent = Path(private).absolute() / "sessions"
            if parent.resolve() != parent:
                raise OSError("redirected session log folder")
            parent.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%SZ")
            root = Path(tempfile.mkdtemp(prefix=f"match-{stamp}-", dir=parent))
            self.directory = root
            self.worker = threading.Thread(
                target=self._write, name="coach-diagnostics", daemon=True
            )
            self.worker.start()
            self.event(
                "session_start", utc=datetime.now(timezone.utc).isoformat(), schema=1
            )
        except (OSError, RuntimeError) as exc:
            self.error = type(exc).__name__

    def status(self):
        return dict(
            folder=self.directory.name if self.directory else None,
            error=self.error,
            dropped=self.dropped,
            closed=self.closed,
        )

    def event(self, kind, **data):
        if not self.worker or self.error or self.closed:
            return
        try:
            self.pending.put_nowait(
                dict(
                    ms=round((time.monotonic() - self.start) * 1000),
                    clock=self.clock,
                    sample=self.sample,
                    event=kind,
                    **data,
                )
            )
        except queue.Full:
            self.dropped += 1

    def outbound(self, method, params, request_id):
        # Never serialize the full transport, device descriptors or image payload.
        if method in (
            "thread/realtime/appendSpeech",
            "thread/realtime/appendText",
            "thread/realtime/start",
        ):
            field = "prompt" if method.endswith("/start") else "text"
            self.event(
                "request", method=method, request_id=request_id, text=params.get(field)
            )
        elif method == "thread/inject_items":
            for item in params.get("items", []):
                for part in item.get("content", []):
                    if part.get("type") == "input_text":
                        self.event(
                            "request",
                            method=method,
                            request_id=request_id,
                            text=part.get("text"),
                        )

    def observation(self, info):
        state = (info.get("sample"), info.get("mode"), bool(info.get("live")))
        if self.observer_state == state:
            return
        self.observer_state = state
        self.sample = info.get("sample")
        row = info.get("observation") or {}
        self.clock = row.get("clock")
        self.event(
            "hud",
            live=bool(info.get("live")),
            mode=info.get("mode"),
            age_ms=info.get("age_ms"),
            hud={
                k: row.get(k)
                for k in (
                    "status",
                    "hp",
                    "souls",
                    "respawn_banner",
                    "allies_down",
                    "enemies_down",
                    "map_candidate",
                    "new_casualty",
                )
            },
            confirmed=info.get("banner_confirmed"),
            gaps=info.get("gaps"),
            rate=info.get("delivered_hz"),
            reader_ms=info.get("reader_ms"),
            callback_p95_ms=info.get("callback_p95_ms"),
            deaths=info.get("events"),
        )

    def _write(self):
        try:
            with (
                (self.directory / "events.jsonl").open(
                    "x", encoding="utf8", buffering=1
                ) as events,
                (self.directory / "transcript.txt").open(
                    "x", encoding="utf8", errors="replace", buffering=1
                ) as transcript,
            ):
                transcript.write(
                    "Private speech recognition and generated dialogue. May include misheard, interrupted or suppressed speech.\n"
                )
                dialogue = Dialogue(transcript)
                seq = 0
                while True:
                    item = self.pending.get()
                    if item is None:
                        dialogue.flush()
                        break
                    if item["ms"] - dialogue.last_ms > 2200 or (
                        item["event"] == "route"
                        and item.get("action") in ("danger", "greeting")
                    ):
                        dialogue.flush()
                    seq += 1
                    item["seq"] = seq
                    events.write(
                        json.dumps(item, ensure_ascii=True, separators=(",", ":"))
                        + "\n"
                    )
                    if item["event"] == "speech":
                        dialogue.add(item)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            self.error = type(exc).__name__
            print("Coach logging failed", self.error, flush=True)

    def close(self, **summary):
        if self.closed:
            return
        self.event("session_end", dropped_records=self.dropped, **summary)
        self.closed = True
        if self.worker and self.worker.is_alive():
            try:
                self.pending.put(None, timeout=2)
                self.worker.join(timeout=3)
                if self.worker.is_alive():
                    self.error = "flush_timeout"
            except queue.Full:
                self.error = "flush_timeout"
