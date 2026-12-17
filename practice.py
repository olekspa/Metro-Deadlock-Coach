"""Explicit, bounded Windows Graphics Capture diagnostic for private practice."""

import argparse
import json
import math
import subprocess
import sys
import time
from itertools import pairwise
from threading import Lock

from windows_capture import WindowsCapture

from deadlockcoach.hud import AdaptiveReader, Reader
from deadlockcoach.observer import exclusive
from deadlockcoach.retention import PRIVATE


def game_window():
    script = r"""Get-Process -Name deadlock -ErrorAction SilentlyContinue |
        Where-Object { $_.MainWindowHandle -ne 0 -and $_.Path -like '*\game\bin\win64\deadlock.exe' } |
        Select-Object -ExpandProperty MainWindowHandle"""
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        timeout=8,
    )
    handles = result.stdout.split()
    if len(handles) != 1 or not handles[0].isdigit() or int(handles[0]) == 0:
        raise SystemExit("No unique Deadlock game window. Capture skipped.")
    return int(handles[0])


def run(seconds, hz, full=False):
    from pathlib import Path

    reader = (Reader if full else AdaptiveReader)(
        Path(__file__).with_name("digits.npz")
    )
    capture = WindowsCapture(
        window_hwnd=game_window(),
        cursor_capture=False,
        draw_border=False,
        minimum_update_interval=math.ceil(1000 / hz),
    )
    lock = Lock()
    latest = None
    samples = []

    @capture.event
    def on_frame_arrived(frame, control):
        nonlocal latest
        stamp = time.monotonic()
        sample = reader.read(frame.frame_buffer)
        with lock:
            samples.append((stamp, (time.monotonic() - stamp) * 1000))
            latest = stamp, sample

    @capture.event
    def on_closed():
        nonlocal latest
        with lock:
            latest = None

    session = capture.start_free_threaded()
    start = time.monotonic()
    deadline = start + seconds
    previous = None
    try:
        while not session.is_finished() and time.monotonic() < deadline:
            with lock:
                current = latest
            output = (
                current[1]
                if current and time.monotonic() - current[0] < max(0.75, 1.5 / hz)
                else dict(status="waiting_or_stale")
            )
            if output != previous:
                print(json.dumps(output), flush=True)
                previous = output
            time.sleep(1 / hz)
    finally:
        if not session.is_finished():
            session.stop()
        elapsed = time.monotonic() - start
        costs = sorted(c for _, c in samples)
        gaps = sorted((b[0] - a[0]) * 1000 for a, b in pairwise(samples))

        def p95(values):
            return (
                round(values[math.ceil(0.95 * len(values)) - 1], 3) if values else None
            )

        print(
            json.dumps(
                dict(
                    target_hz=hz,
                    frames=len(samples),
                    skipped=getattr(reader, "skipped", {}),
                    observed_hz=round(len(samples) / elapsed, 2),
                    reader_p95_ms=p95(costs),
                    arrival_gap_p95_ms=p95(gaps),
                )
            ),
            file=sys.stderr,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--private-practice", action="store_true", required=True)
    parser.add_argument(
        "--seconds", type=int, choices=range(1, 301), metavar="1-300", default=30
    )
    parser.add_argument("--hz", type=int, choices=[1, 5, 10, 15], default=1)
    parser.add_argument(
        "--full", action="store_true", help="Disable mask reuse for comparison"
    )
    args = parser.parse_args()
    with exclusive(PRIVATE / "practice.lock", "practice"):
        run(args.seconds, args.hz, args.full)
