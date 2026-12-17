"""Read-only setup diagnostics. No capture, device streams or user profile changes."""
import ctypes
from ctypes import wintypes as win

from deadlockcoach.display import supported


def recommendation(w, h):
    if supported((w, h)):
        return f"{w}x{h} native 16:9" + (" (experimental low resolution)" if h < 1080 else "")
    for x, y in ((3840, 2160), (2560, 1440), (1920, 1080), (1600, 900), (1280, 720)):
        if x <= w and y <= h:
            return f"use a {x}x{y} 16:9 game window on this display" + (
                " (experimental low resolution)" if y < 1080 else "")
    return "no supported 16:9 window fits. Try another display."


def monitors():
    user = ctypes.WinDLL("user32", use_last_error=True)
    change = user.SetThreadDpiAwarenessContext
    change.argtypes = [ctypes.c_void_p]
    change.restype = ctypes.c_void_p
    callback = ctypes.WINFUNCTYPE(win.BOOL, win.HANDLE, win.HDC, ctypes.POINTER(win.RECT), win.LPARAM)
    found = []

    @callback
    def collect(handle, dc, rect, data):
        r = rect.contents
        found.append((r.left, r.top, r.right - r.left, r.bottom - r.top))
        return True

    old = change(-4)  # Physical pixels for this diagnostic thread only.
    if not old:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not user.EnumDisplayMonitors(None, None, collect, 0):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        change(old)
    return found


def main():
    print("Display guidance only. CoachMetro scales the actual game window at runtime.")
    try:
        screens = monitors()
        if not screens:
            print("No displays reported. Check from the interactive gaming desktop.")
        for left, top, w, h in screens:
            print(f"Display at ({left},{top}) {w}x{h} -> {recommendation(w, h)}")
    except (AttributeError, OSError) as exc:
        print("Display detection unavailable. Check the 16:9 game window manually.", exc)
    try:
        import sounddevice as sd
        for kind in ("input", "output"):
            try:
                print("Default", kind, sd.query_devices(kind=kind)["name"])
            except (ValueError, sd.PortAudioError) as exc:
                print("No default", kind, exc)
    except (ImportError, OSError) as exc:
        print("Audio device inventory unavailable.", exc)


if __name__ == "__main__":
    main()
