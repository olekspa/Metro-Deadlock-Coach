"""One question ahead, on the same ordered Luna conversation. No audio ownership."""

from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from time import monotonic, perf_counter

from fast_scene import fresh, identity_question, visual_question, worker_frame
from fast_student import route
from fast_vocabulary import normalize_question


def attach_context(message, memory, state, intent=None):
    from fast_lane_memory import answer as lane_answer
    from fast_roster import team_answer

    q = message["question"]
    if intent:
        message["student_intent"] = intent
    known = message["match_memory"] = memory.context(state, q)
    if intent and (
        (known.get("controlled_hero") and identity_question(q))
        or lane_answer(q, known)
        or team_answer(q, known.get("roster", {}))
    ):
        message["scene"] = None
    if message.get("scene"):
        message["scene"] = worker_frame(message["scene"])
    if message.get("history"):
        message["history"] = [worker_frame(f) for f in message["history"]]
    return message


class Ahead:
    def __init__(self, worker, read, memory, replay, events, stop_path, session):
        self.worker, self.read, self.memory = worker, read, memory
        self.replay, self.events, self.stop_path, self.session = (
            replay,
            events,
            stop_path,
            session,
        )
        self.pool = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="metro-question"
        )
        self.pipe = Lock()
        self.closed = False

    def exchange(self, message):
        import json

        with self.pipe:
            self.worker.stdin.write(json.dumps(message) + "\n")
            self.worker.stdin.flush()
            response = self.worker.stdout.readline()
            if not response:
                raise RuntimeError("Text worker stopped.")
            return json.loads(response)

    def submit(self, text, end):
        question = normalize_question(text)
        intent = route(question)
        if self.closed or intent not in ("direct", "correction"):
            return None
        job = self.pool.submit(self.prepare, question, intent, end)
        job.add_done_callback(lambda _: self.events.wake.set())
        return job

    def prepare(self, question, intent, end):
        from fast_auto import running
        from fast_cues import urgent

        state = self.read()
        if (
            self.closed
            or self.stop_path.exists()
            or end <= self.events.reset_at
            or not running(state, self.session)
            or urgent(question, state)
        ):
            return None
        frames = self.replay.snapshot() if visual_question(question) else []
        scene = frames[-1] if frames and fresh(frames[-1], state) else None
        message = attach_context(
            {"question": question, "scene": scene, "lead": None},
            self.memory,
            state,
            intent,
        )
        context = message["match_memory"]
        if not context or self.closed or end <= self.events.reset_at:
            return None
        sent = perf_counter()
        print(
            "Luna preparing queued question",
            len(question.split()),
            "words voice_end_to_start_ms",
            round(1000 * (sent - end)),
            flush=True,
        )
        line = self.exchange(message)
        return (
            sent,
            perf_counter(),
            state["events"],
            state["gaps"],
            (state.get("observation") or {}).get("hp"),
            message,
            line,
        )

    def reuse(self, job, question, intent):
        if job is None:
            return None
        try:
            answer = job.result()
        except Exception as exc:  # noqa: BLE001 - fall back on worker or capture failures
            print("Luna preparation failed", type(exc).__name__, flush=True)
            return None
        if not answer:
            return None
        sent, ready, life, gap, old_hp, msg, line = answer
        state = self.read()
        current = perf_counter()
        scene = msg.get("scene")
        latest = self.memory.context(state)
        prior = msg["match_memory"]
        hero_changed = latest.get("controlled_hero") != prior.get("controlled_hero")
        hp = (state.get("observation") or {}).get("hp")
        # Allow a little more time behind playback, without delaying dispatch.
        # Leave a second for synthesis before the final five-second visual check.
        age = current - sent
        frame_age = monotonic() - scene["stamp"] if scene else None
        if (
            not line
            or msg["question"] != question
            or msg["student_intent"] != intent
            or not state.get("live")
            or state.get("session") != self.session
            or state.get("events") != life
            or state.get("gaps") != gap
            or sent <= self.events.reset_at
            or age > 10
            or (frame_age is not None and not 0 <= frame_age <= 4)
            or not latest
            or hero_changed
            or (
                scene
                and isinstance(old_hp, int)
                and isinstance(hp, int)
                and old_hp - hp >= 100
            )
            or latest.get("match_epoch") != prior.get("match_epoch")
        ):
            reason = "context_changed"
            if frame_age is not None and not 0 <= frame_age <= 4:
                reason = "frame_age"
            elif age > 10:
                reason = "answer_age"
            elif not line:
                reason = "empty_answer"
            elif msg["question"] != question or msg["student_intent"] != intent:
                reason = "turn_changed"
            print(
                "Luna refreshing stale queued answer",
                reason,
                "age_ms",
                round(age * 1000),
                flush=True,
            )
            return None
        print(
            "Luna prepared answer reused, worker_ms",
            round(1000 * (ready - sent)),
            "ready_before_dispatch_ms",
            round(1000 * (current - ready)),
            flush=True,
        )
        return msg, line

    def close(self):
        self.closed = True
        self.pool.shutdown(wait=True, cancel_futures=True)
