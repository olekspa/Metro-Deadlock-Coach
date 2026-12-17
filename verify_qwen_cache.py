"""Validate the bundled Qwen cache without starting synthesis or a game."""
import hashlib
from pathlib import Path
import subprocess
import sys

import soundfile as sf

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / "private/fast/reactions-v2"
MANIFEST = ROOT / "qwen-cache.sha256"


def verify_references():
    rows = (ROOT / "voice-references.sha256").read_text(encoding="ascii").splitlines()
    if len(rows) != 21:
        raise RuntimeError("Incomplete voice reference manifest")
    for row in rows:
        digest, name = row.split("  ", 1)
        data = (ROOT / name).read_bytes()
        if name.endswith(".json"):
            data = data.replace(b"\r\n", b"\n")
        if hashlib.sha256(data).hexdigest() != digest:
            raise RuntimeError(f"Restore voice reference from Git: {name}")
    print("Verified 19 Qwen reference WAVs and 2 voice configurations", flush=True)


def verify(folder=CACHE, manifest=MANIFEST):
    rows = manifest.read_text(encoding="ascii").splitlines()
    if not rows:
        raise RuntimeError("Empty Qwen cache manifest")
    for row in rows:
        digest, name = row.split("  ", 1)
        path = folder / name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise RuntimeError(f"Missing or changed Qwen audio. Restore {path} from the same checkout.")
        meta = sf.info(path)
        if meta.samplerate != 24000 or meta.channels != 1 or not 8400 < meta.frames < 240000:
            raise RuntimeError(f"Bad reaction audio: {path}")
    print(f"Verified {len(rows)} bundled Qwen reactions", flush=True)


def write_index():
    # Only include staged WAVs. Never collect other local recordings.
    prefix = CACHE.relative_to(ROOT).as_posix()
    records = subprocess.check_output(
        ["git", "ls-files", "--stage", "--", prefix + "/*.wav"], cwd=ROOT, text=True
    ).splitlines()
    rows = []
    for record in records:
        fields, name = record.split("\t", 1)
        mode, oid, stage = fields.split()
        if mode != "100644" or stage != "0" or Path(name).parent != Path(prefix):
            raise ValueError(name)
        data = (ROOT / name).read_bytes()
        blob = b"blob %d\0" % len(data) + data
        if hashlib.new("sha1" if len(oid) == 40 else "sha256", blob).hexdigest() != oid:
            raise ValueError(f"Working copy differs from staged audio: {name}")
        rows.append(f"{hashlib.sha256(data).hexdigest()}  {Path(name).name}\n")
    if not rows:
        raise ValueError("No staged audio")
    MANIFEST.write_text("".join(rows), encoding="ascii")


if __name__ == "__main__":
    if sys.argv[1:] == ["--write-index"]:
        write_index()
    verify()
