"""Fetch and verify only public portrait assets. No HUD screenshots."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "private/fast/portraits"


def fetch(job):
    name, url, digest = job
    path = OUT / name
    if path.is_file() and sha256(path.read_bytes()).hexdigest() == digest:
        return
    if not url.startswith("https://assets-bucket.deadlock-api.com/assets-api-res/images/heroes/"):
        raise ValueError(url)
    data = subprocess.check_output([
        "curl.exe", "--proto", "=https", "-fsSL", "--retry", "2",
        "--max-time", "30", "--max-filesize", "4000000", url,
    ])
    if sha256(data).hexdigest() != digest:
        raise ValueError(f"Unexpected portrait content for {name} from {url}")
    path.write_bytes(data)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    items = json.loads((ROOT / "portraits.json").read_text())
    jobs = [(f"{i}-{field}.png", row[field], row[field + "_sha256"])
            for i, row in enumerate(items) for field in ("url", "small")]
    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(fetch, jobs))
    (OUT / "index.json").write_text(json.dumps(items), encoding="utf8")
    print("Verified portrait assets:", len(jobs))
