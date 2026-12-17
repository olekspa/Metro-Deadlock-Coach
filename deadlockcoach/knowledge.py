"""Version-pinned local Deadlock knowledge. Network I/O belongs to the writer only."""

import hashlib
import html
import json
import os
import re
import sqlite3
import sys
import time
import winreg
from pathlib import Path

import httpx

DB = (
    Path(os.environ["LOCALAPPDATA"]) / "DeadlockCoach" / "knowledge.sqlite3"
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parents[1] / "private" / "knowledge.sqlite3"
)
API = "https://api.deadlock-api.com/v1/assets/"
NEWS = "https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"
TTL = 1800


def installed():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            steam = Path(winreg.QueryValueEx(key, "SteamPath")[0])
        roots = [steam]
        vdf = steam / "steamapps/libraryfolders.vdf"
        if vdf.exists():
            roots.extend(
                Path(s.replace(chr(92) * 2, chr(92)))
                for s in re.findall(
                    r'"path"\s+"([^"]+)"', vdf.read_text(encoding="utf8")
                )
            )
        candidates = {
            root / "steamapps/common/Deadlock/game/citadel/steam.inf" for root in roots
        }
        found = [p for p in candidates if p.is_file()]
        if len(found) != 1:
            return None
        path = found[0]
        fields = dict(
            line.split("=", 1) for line in path.read_text().splitlines() if "=" in line
        )
        if fields["appID"] == "1422450":
            return int(fields["ClientVersion"]), int(fields["SourceRevision"])
    except (OSError, ValueError, KeyError):
        pass
    return None


def connect(path=DB):
    path.parent.mkdir(exist_ok=True)
    db = sqlite3.connect(path, timeout=5)
    db.row_factory = sqlite3.Row
    db.executescript("""
    PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY, payload TEXT);
    CREATE TABLE IF NOT EXISTS builds (version INTEGER PRIMARY KEY, revision INTEGER, stamp TEXT);
    CREATE TABLE IF NOT EXISTS facts (version INTEGER, kind TEXT, key TEXT, name TEXT,
      payload TEXT, PRIMARY KEY(version,kind,key));
    CREATE INDEX IF NOT EXISTS names ON facts(version,name COLLATE NOCASE);
    CREATE TABLE IF NOT EXISTS fingerprints (version INTEGER PRIMARY KEY, digest TEXT);
    CREATE TABLE IF NOT EXISTS news (gid TEXT PRIMARY KEY, stamp INTEGER,title TEXT,body TEXT,url TEXT);
    """)
    return db


def open_reader(path=DB):
    """A missing or busy cache must never prevent local HUD coaching."""
    try:
        db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.1)
        db.row_factory = sqlite3.Row
        return db
    except sqlite3.Error:
        return None


def safe_status(db):
    try:
        if db is not None:
            return status(db)
    except (sqlite3.Error, ValueError, TypeError, KeyError):
        pass
    return dict(status="unavailable", usable=False)


def fetch(client, url, **params):
    res = client.get(url, params=params)
    res.raise_for_status()
    return res.json()


def clean(text):
    text = re.sub(
        r"\[(img|previewyoutube)[^]]*\].*?\[/\1\]", "", text, flags=re.I | re.S
    )
    text = re.sub(r"\[/?(?:p|h[1-6]|list|\*)\]", "\n", text, flags=re.I)
    text = re.sub(r"\[/?[a-z]+(?:=[^]]*)?\]", "", text, flags=re.I)
    return "\n".join(s.strip() for s in html.unescape(text).splitlines() if s.strip())


def catalog(client, version):
    heroes = fetch(client, API + "heroes", client_version=version, only_active="true")
    items = fetch(client, API + "items", client_version=version)
    by_key = {i["class_name"]: i for i in items}
    rows = []

    def add(kind, obj, data):
        rows.append((version, kind, obj["class_name"], obj["name"], json.dumps(data)))

    for hero in heroes:
        slots = {
            k: by_key[v]["name"]
            for k, v in hero["items"].items()
            if k.startswith("signature")
        }
        if len(slots) < 4:
            raise ValueError("Incomplete hero kit")
        add(
            "hero",
            hero,
            dict(
                slots=slots,
                starting_stats=hero.get("starting_stats"),
                scaling_stats=hero.get("scaling_stats"),
            ),
        )
    for item in items:
        kind = item["type"]
        if kind == "upgrade" and item.get("shopable"):
            if type(item.get("cost")) is not int or item["cost"] <= 0:
                raise ValueError("Missing shop price")
            kind = "item"
        elif kind not in ("ability", "weapon"):
            continue
        data = {
            k: item[k]
            for k in (
                "cost",
                "item_tier",
                "item_slot_type",
                "heroes",
                "description",
                "upgrades",
                "weapon_info",
                "properties",
            )
            if k in item
        }
        add(kind, item, data)
    if len(heroes) < 35 or sum(r[1] == "item" for r in rows) < 120:
        raise ValueError("Incomplete catalog")
    return rows


def state(db):
    row = db.execute("SELECT payload FROM state WHERE id=1").fetchone()
    return json.loads(row[0]) if row else {}


def refresh(db, depth=1, force=False):
    with httpx.Client(timeout=25, follow_redirects=True) as client:
        info = fetch(client, API + "steam-info")
        version = info["client_version"]
        previous = state(db)
        if previous and (info["client_version"], info["source_revision"]) != (
            previous["version"],
            previous["revision"],
        ):
            # A newer upstream build must invalidate old quotes even if its download fails.
            with db:
                db.execute(
                    "UPDATE state SET payload=json_set(payload,'$.pending',1) WHERE id=1"
                )
        builds = fetch(client, API + "steam-info/all")
        builds = sorted(
            [b for b in builds if b["app_id"] == 1422450],
            key=lambda b: b["client_version"],
            reverse=True,
        )
        if not builds or info != builds[0] or version < state(db).get("version", 0):
            raise ValueError("Version feeds disagree or regressed")
        news = fetch(
            client,
            NEWS,
            appid=1422450,
            count=200,
            feeds="steam_community_announcements",
        )["appnews"]
        if news["appid"] != 1422450 or not news["newsitems"]:
            raise ValueError("Steam feed unavailable")
        articles = [
            (a["gid"], a["date"], a["title"].strip(), clean(a["contents"]), a["url"])
            for a in news["newsitems"]
        ]
        requested = builds[:depth]
        records = []
        for b in requested:
            v = b["client_version"]
            exists = db.execute(
                """SELECT 1 FROM builds JOIN fingerprints USING(version)
                WHERE version=? AND revision=? AND EXISTS(SELECT 1 FROM facts WHERE version=?)""",
                (v, b["source_revision"], v),
            ).fetchone()
            if not exists or (force and v == version):
                pin = fetch(client, API + "steam-info", client_version=v)
                if pin != b:
                    raise ValueError("Inconsistent version pin")
                records.extend(catalog(client, v))
        if fetch(client, API + "steam-info") != info:
            with db:
                db.execute(
                    "UPDATE state SET payload=json_set(payload,'$.pending',1) WHERE id=1"
                )
            raise ValueError("Update during import")
    meta = dict(
        version=version,
        revision=info["source_revision"],
        build_time=info["version_datetime"],
        checked=int(time.time()),
        full_check=int(time.time())
        if any(row[0] == version for row in records)
        else state(db).get("full_check", 0),
        source=API,
        news_source=NEWS,
    )
    fingerprints = {}
    for v, kind, key, _, payload in sorted(records):
        fingerprints.setdefault(v, hashlib.sha256()).update(
            signature(kind, key, payload)
        )
    with db:
        db.execute("BEGIN IMMEDIATE")
        active = state(db)
        if (
            version < active.get("version", 0)
            or (
                active.get("revision") != previous.get("revision")
                and active.get("revision") != meta["revision"]
            )
            or (
                active.get("pending")
                and not previous.get("pending")
                and version == previous.get("version")
                and meta["revision"] == previous.get("revision")
            )
        ):
            raise ValueError("Catalog changed during import. Retry sync.")
        # Do not attach old facts to revised historical pins outside this import.
        for b in builds:
            v = b["client_version"]
            old = db.execute(
                "SELECT revision FROM builds WHERE version=?", (v,)
            ).fetchone()
            if old and old[0] != b["source_revision"]:
                db.execute("DELETE FROM fingerprints WHERE version=?", (v,))
                db.execute("DELETE FROM facts WHERE version=?", (v,))
        db.executemany(
            "INSERT OR REPLACE INTO fingerprints VALUES(?,?)",
            [(v, h.hexdigest()) for v, h in fingerprints.items()],
        )
        for v in {row[0] for row in records}:
            db.execute("DELETE FROM facts WHERE version=?", (v,))
        db.executemany("INSERT INTO facts VALUES(?,?,?,?,?)", records)
        db.executemany(
            "INSERT OR REPLACE INTO builds VALUES(?,?,?)",
            [
                (b["client_version"], b["source_revision"], b["version_datetime"])
                for b in builds
            ],
        )
        db.executemany("INSERT OR REPLACE INTO news VALUES(?,?,?,?,?)", articles)
        db.execute("INSERT OR REPLACE INTO state VALUES(1,?)", (json.dumps(meta),))
    return meta


def status(db):
    meta = state(db)
    local = installed()
    if not meta:
        return dict(status="empty", usable=False)
    age = int(time.time()) - meta["checked"]
    reason = (
        "update_pending"
        if meta.get("pending")
        else "expired"
        if not 0 <= age < TTL
        else "install_unknown"
        if not local
        else "build_mismatch"
        if local != (meta["version"], meta["revision"])
        else "installed_match"
    )
    return dict(
        **meta,
        status=reason,
        usable=reason == "installed_match",
        age_seconds=age,
        installed_version=local[0] if local else None,
    )


def lookup(db, name, field="", kind=""):
    check = status(db)
    if not check["usable"]:
        return dict(**check, instruction="Current values unavailable. Do not guess.")
    rows = db.execute(
        """SELECT * FROM facts WHERE version=? AND
        (name=? COLLATE NOCASE OR key=?) AND (?='' OR kind=?)""",
        (check["version"], name.strip(), name.strip(), kind, kind),
    ).fetchall()
    if len(rows) != 1:
        matches = db.execute(
            """SELECT name,kind,key FROM facts WHERE version=?
            AND instr(lower(name),lower(?)) AND (?='' OR kind=?) LIMIT 10""",
            (check["version"], name.strip(), kind, kind),
        )
        return dict(**check, result="clarify", choices=[dict(r) for r in matches])
    row = rows[0]
    data = json.loads(row["payload"])
    props = data.pop("properties", {}) or {}
    if field:
        values = {**data, **props}
        data = {k: v for k, v in values.items() if k.casefold() == field.casefold()}
        if field in props or any(k.casefold() == field.casefold() for k in props):
            data = {
                k: {
                    key: val
                    for key, val in v.items()
                    if key
                    in ("value", "label", "postfix", "scale_function", "prefix", "unit")
                }
                if isinstance(v, dict)
                else v
                for k, v in data.items()
            }
        if not data:
            return dict(**check, result="unknown_field", available=list(values))
    else:
        data = {
            k: v
            for k, v in data.items()
            if k in ("cost", "item_tier", "item_slot_type", "slots")
        }
        data["base_values"] = {
            k: p["value"]
            for k, p in props.items()
            if isinstance(p, dict) and "value" in p
        }
        data["details"] = list(json.loads(row["payload"]))
    endpoint = "heroes" if row["kind"] == "hero" else "items"
    return dict(
        **check,
        name=row["name"],
        kind=row["kind"],
        key=row["key"],
        facts=data,
        evidence=f"{API}{endpoint}?client_version={check['version']}",
    )


def signature(kind, key, payload):
    data = json.loads(payload)
    values = {
        k: v
        for k, v in data.items()
        if k
        in ("cost", "slots", "starting_stats", "scaling_stats", "upgrades", "item_tier")
    }
    values["properties"] = {
        k: [p.get("value"), p.get("scale_function")]
        for k, p in (data.get("properties") or {}).items()
        if isinstance(p, dict)
    }
    return json.dumps([kind, key, values], sort_keys=True).encode()


def index_existing(db):
    for row in db.execute(
        "SELECT DISTINCT version FROM facts EXCEPT SELECT version FROM fingerprints"
    ).fetchall():
        digest = hashlib.sha256()
        for fact in db.execute(
            "SELECT kind,key,payload FROM facts WHERE version=? ORDER BY kind,key", row
        ):
            digest.update(signature(*fact))
        with db:
            db.execute(
                "INSERT OR IGNORE INTO fingerprints VALUES(?,?)",
                (row[0], digest.hexdigest()),
            )


def revisions(db):
    result = []
    previous = None
    for row in db.execute("""SELECT version,stamp,digest FROM builds
                            LEFT JOIN fingerprints USING(version) ORDER BY version DESC"""):
        if not row["digest"]:
            break
        if row["digest"] != previous:
            result.append(dict(newest=row["version"]))
        result[-1].update(first=row["version"], since=row["stamp"])
        previous = row["digest"]
    return result


def history(db, name, field, kind=""):
    if not field.strip():
        return dict(result="field_required")
    current = lookup(db, name, field, kind)
    if field.casefold() in (
        "description",
        "weapon_info",
        "heroes",
        "properties",
        "item_slot_type",
    ):
        return dict(result="unsupported_history_field")
    if not current.get("facts"):
        return current
    periods = revisions(db)
    changes = []
    for offset, period in enumerate(periods):
        row = db.execute(
            "SELECT payload FROM facts WHERE version=? AND kind=? AND key=?",
            (period["first"], current["kind"], current["key"]),
        ).fetchone()
        data = json.loads(row[0]) if row else {}
        props = data.pop("properties", {}) or {}
        value = next(
            (
                v
                for k, v in {**data, **props}.items()
                if k.casefold() == field.casefold()
            ),
            None,
        )
        if isinstance(value, dict) and "value" in value:
            value = value["value"]
        changes.append(dict(**period, catalog_revisions_ago=offset, value=value))
    return dict(
        status=current["status"],
        checked=current["checked"],
        source=API,
        version=current["version"],
        name=current["name"],
        field=field,
        periods=changes[:12],
        total_periods=len(changes),
        basis="Contiguous sampled catalog revisions. Not official patch numbers. Null means unknown.",
    )


def notes(db, topic="", limit=6):
    result = []
    term = topic.strip().casefold()
    for index, row in enumerate(
        db.execute("SELECT * FROM news ORDER BY stamp DESC,gid DESC")
    ):
        lines = [
            l[:280] for l in row["body"].splitlines() if term and term in l.casefold()
        ]
        if term and not lines and term not in row["title"].casefold():
            continue
        result.append(
            dict(
                title=row["title"],
                published_utc=time.strftime("%Y-%m-%d", time.gmtime(row["stamp"])),
                announcements_ago=index,
                excerpts=lines[:5],
                matches=len(lines),
                url=row["url"],
            )
        )
        if len(result) >= max(1, min(limit, 12)):
            break
    return dict(
        freshness=status(db),
        basis="Steam announcements including non-balance news. Literal mentions only.",
        articles=result,
    )
