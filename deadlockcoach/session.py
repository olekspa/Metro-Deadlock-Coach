"""Session brief works without a connector. No files or account identifiers are sent."""

import json
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .knowledge import DB, safe_status
from .personality import TONES, commentary

INSTRUCTIONS = (
    Path(__file__).resolve().parents[1] / "docs/coach-instructions.md"
).read_text(encoding="utf8")


def packet(report, tone="rage", connected=False):
    if tone not in TONES:
        raise ValueError("Unknown tone")
    build = dict(status="empty", usable=False)
    if DB.exists():
        try:
            from contextlib import closing

            with closing(
                sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True, timeout=0.3)
            ) as db:
                build = safe_status(db)
        except sqlite3.Error:
            build = dict(status="unavailable", usable=False)
    fight = report["last_respawn"]
    evidence = {k: v for k, v in report.items() if k != "frames"}
    result = dict(
        mode="connected offline review" if connected else "pasted offline review",
        generated_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        tone=tone,
        frame_build="unknown",
        catalog=build,
        review=evidence,
        example=commentary(fight, tone),
    )
    if connected:
        result["connection_code"] = secrets.token_hex(3)
    return result


def brief(report, tone):
    return (
        INSTRUCTIONS
        + "\n\nBegin this offline session in "
        + tone
        + " mode. Use the attached observations. Ask just one opening question.\n"
        + json.dumps(packet(report, tone), ensure_ascii=False, separators=(",", ":"))
    )
