"""Pinned local Windows speech assets. Run from the checkout with Python 3.12."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / "private/setup"
LAB = ROOT / "private/fast/lab"
ENGINE = LAB / "cuda06"
HF = "https://huggingface.co/audio-cpp/audio.cpp-gguf/resolve/6cfb9fb92f11caa4c99665eff95f9ed44daad818/"
TAG = "v0.9.8-mr3-acemusic"
GH = f"https://github.com/0xShug0/audio.cpp/releases/download/{TAG}/audio-{TAG}-"


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fetch(url, target, expected):
    if target.exists() and digest(target) == expected:
        return
    target.parent.mkdir(exist_ok=True, parents=True)
    part = target.with_suffix(target.suffix + ".part")
    print("Downloading", target.name, flush=True)
    for resume in (True, False):
        result = subprocess.run(["curl.exe", "-fsSL", "--retry", "3", "--connect-timeout", "25",
                                 "--speed-limit", "1024", "--speed-time", "90",
                                 *(["-C", "-"] if resume and part.exists() else []),
                                 "-o", str(part), url])
        if not result.returncode and digest(part) == expected:
            part.replace(target)
            return
    raise RuntimeError(f"Download or SHA256 check failed for {target.name}")


def runtime(suffix, target, sha):
    marker = CACHE / (sha + ".json")
    if marker.exists():
        files = json.loads(marker.read_text())
        if files and all((target / f).is_file() and digest(target / f) == h for f,h in files.items()):
            return
    archive = CACHE / suffix
    fetch(GH + suffix, archive, sha)
    target.mkdir(exist_ok=True, parents=True)
    files = {}
    with ZipFile(archive) as z:
        for info in z.infolist():
            name = Path(info.filename).name
            if not (name.lower().endswith(".dll") or name.lower() == "audiocpp_server.exe"):
                continue
            out = target / name
            temp = out.with_suffix(out.suffix + ".partial")
            with z.open(info) as src, temp.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            temp.replace(out)
            files[name] = digest(out)
    if not files or (suffix.startswith("bin-") and "audiocpp_server.exe" not in files):
        raise RuntimeError("Incomplete runtime archive")
    marker.write_text(json.dumps(files))
    archive.unlink()


def main():
    runtime("bin-windows-x64-cuda13.3.zip", ENGINE, "4483603b89947f53c26b85a94a23dd4281ded7e20a105741b98bdef5760920e9")
    runtime("cudart-windows-x64-cuda13.3.zip", ENGINE, "995d2dc2525d7672cb3b763efa6448939a5a0ad9bd23b8ddf977f03a0a993472")
    fetch(HF + "Qwen3-TTS-12Hz-0.6B-Base-GGUF/qwen3-tts-12hz-0.6b-base-q8_0.gguf", ENGINE/"qwen.gguf",
          "c7d0e6c9485a25ae1f6a4c0796f0023230a0051c44cbd2bd05d73770f2cce637")


if __name__ == "__main__":
    main()
