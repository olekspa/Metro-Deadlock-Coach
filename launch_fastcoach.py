"""Interactive private-match launcher. Only stop the session started here."""
import subprocess
import sys
import time

from codex_coach import read_state, atomic_text, STOP


def wait_ready(observer, previous, timeout=300):
    deadline = time.monotonic() + timeout
    session = last = None
    while time.monotonic() < deadline:
        if observer.poll() is not None:
            raise SystemExit("The observer exited. Check the game window and messages above.")
        state = read_state()
        if observer.pid in (state.get("observer_pid"), state.get("observer_parent_pid")) and state.get("session") != previous and state.get("mode") in ("waiting", "practice"):
            session = state.get("session")
            if session and state.get("live") and (state.get("observation") or {}).get("clock") is not None:
                if last and last[0] == session and state["sample"] > last[1]:
                    return state
                last = session, state["sample"]
            else:
                last = None
        time.sleep(.35)
    raise SystemExit("No advancing match clock detected. Check the default HUD and 16:9 game window.")


def microphone_flags(choice):
    choice = choice.strip().lower()
    if choice in ("", "m"):
        return ["--hands-free"]
    if choice == "s":
        return ["--no-mic"]
    return None


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", choices=["auto", "openai", "text", "local"], default="auto")
    parser.add_argument("--collect-maps", action="store_true", help="Save private minimap crops for calibration")
    args = parser.parse_args()
    output = args.output
    if args.collect_maps:
        import os
        os.environ["COACHMETRO_COLLECT_MAPS"]="1"
    print("Private Deadlock bot matches only. Open your game first.")
    print("Luna receives game-window frames and questions through your ChatGPT plan.")
    if output != "text":
        print("On low resources, built-in OpenAI voice may read coaching text using your plan. Text-only uses no speech.")
    print("Microphone ON by default. Nearby speech is transcribed locally.")
    flags = microphone_flags(input("Private match: Enter/M = mic ON, S = mic OFF, Q = cancel: "))
    if flags is None:
        return
    old = read_state()
    if old.get("receiving") or old.get("live"):
        raise SystemExit("An observer is already running. Close that session first.")
    observer = subprocess.Popen([".venv/Scripts/python.exe", "codex_coach.py", "practice",
                                 "--borderless", "--hz", "5", "--seconds", "1800"])
    try:
        print("Waiting for the match HUD. Ctrl+C stops coaching.", flush=True)
        state = wait_ready(observer, old.get("session"))
        print("Game window:", state.get("size"), "Starting CoachMetro...", flush=True)
        from fast_light import detect
        if output == "auto":
            output = detect()
        print("Selected output:", output, flush=True)
        if output in ("openai", "text"):
            flags.extend(["--light-output", output])
        raise SystemExit(subprocess.call([sys.executable, "fast_coach.py", "practice", "--auto", *flags]))
    finally:
        if observer.poll() is None:
            state = read_state()
            token = state.get("session")
            if observer.pid in (state.get("observer_pid"), state.get("observer_parent_pid")) and token and token != old.get("session") and state.get("mode") in ("waiting", "practice"):
                atomic_text(STOP, token)
            try:
                observer.wait(timeout=5)
            except subprocess.TimeoutExpired:
                observer.terminate()
                observer.wait(timeout=5)


if __name__ == "__main__":
    main()
