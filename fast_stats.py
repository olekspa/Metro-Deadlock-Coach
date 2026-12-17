"""Build-specific public Deadlock aggregates. Only the refresh worker uses HTTP."""

import json
import math
import re
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone

from deadlockcoach import knowledge

ROOT = knowledge.DB.parent / "fast"
DB = ROOT / "matchups.sqlite3"
API = "https://api.deadlock-api.com/v1/"
PERIOD = 12 * 3600
MAX_AGE = 24 * 3600
PHASES = ("0-9m", "9-20m", "20-30m", "30m+")


def pair(names):
    return "+".join(sorted(names))


def stamp(data):
    return f"{data['version']}.{data['revision']}"


def population(row, minimum):
    n, w = row.get("matches_played", row.get("matches")), row.get("wins")
    return type(n) is int and type(w) is int and n >= minimum and 0 <= w <= n


def aggregate(kind, rows, heroes):
    out = {}
    for r in rows:
        if not population(r, 50 if kind == "duo" else 200):
            continue
        if kind == "duo":
            left, right = r["hero_ids"], r["enemy_hero_ids"]
            if (
                len(left) != 2
                or len(right) != 2
                or len(set(left + right)) != 4
                or any(i not in heroes for i in left + right)
                or r["sample_time_s"] != 480
                or not 50 <= r["sample_matches"] <= r["matches_played"]
                or not math.isfinite(r["net_worth_diff"])
            ):
                continue
            key = pair(heroes[i] for i in left) + "/" + pair(heroes[i] for i in right)
            out[key] = dict(
                souls8=round(r["net_worth_diff"]), samples=r["sample_matches"]
            )
        else:
            a, b = (
                ("hero_id", "enemy_hero_id")
                if kind == "vs"
                else ("hero_id1", "hero_id2")
            )
            x, y = heroes.get(r[a]), heroes.get(r[b])
            if not x or not y or x == y:
                continue
            key = x + "/" + y if kind == "vs" else pair([x, y])
            out[key] = dict(wins=r["wins"], matches=r["matches_played"])
    return out


def build_path(flow, items):
    # Each transition was observed. Do not concatenate independent transitions
    # into a fictional complete build or rank by late-game win percentage.
    result = {}
    for i, phase in enumerate(PHASES):
        nodes = [
            v
            for v in flow["nodes"]
            if v["column"] == i and v["item_id"] in items and population(v, 100)
        ]
        nodes.sort(key=lambda v: -v["matches"])
        if not nodes:
            continue
        common = {items[v["item_id"]]: v["matches"] for v in nodes[:3]}
        result[phase] = {"common": common}
        if i == 3:
            continue
        edges = [
            r
            for r in flow["edges"]
            if r["from_column"] == i
            and population(r, 100)
            and r["from_item_id"] == nodes[0]["item_id"]
            and r["to_item_id"] in items
            and r["from_item_id"] != r["to_item_id"]
        ]
        if edges:
            best = max(edges, key=lambda r: r["matches"])
            result[phase]["transition"] = [
                items[best["from_item_id"]],
                items[best["to_item_id"]],
                best["matches"],
            ]
    return result


def save(db, build, kind, values, now):
    with db:
        db.execute("DELETE FROM facts WHERE kind=?", (kind,))
        db.executemany(
            "INSERT INTO facts VALUES(?,?,?,?,?)",
            (
                (build, kind, k, now, json.dumps(v, separators=(",", ":")))
                for k, v in values.items()
            ),
        )
        db.execute("INSERT OR REPLACE INTO sync VALUES(?,?,?)", (kind, build, now))


def refresh(stop=None, fetch=None, path=DB):
    import httpx

    from deadlockcoach.observer import exclusive

    path.parent.mkdir(parents=True, exist_ok=True)
    with (
        exclusive(path.with_suffix(".lock"), "matchup sync"),
        closing(knowledge.open_reader()) as catalog,
    ):
        info = knowledge.status(catalog)
        if not info["usable"]:
            return
        build = stamp(info)
        when = datetime.fromisoformat(info["build_time"])
        start = int(
            (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).timestamp()
        )
        if not 0 < start < time.time():
            return
        with closing(sqlite3.connect(path)) as db, httpx.Client(timeout=45) as client:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute(
                "CREATE TABLE IF NOT EXISTS facts(build,kind,k,ts,value,PRIMARY KEY(kind,k))"
            )
            db.execute("CREATE TABLE IF NOT EXISTS sync(kind PRIMARY KEY,build,ts)")

            def due(kind):
                row = db.execute(
                    "SELECT ts FROM sync WHERE kind=? AND build=?", (kind, build)
                ).fetchone()
                return not row or not 0 <= time.time() - row[0] < PERIOD

            def get(endpoint, **params):
                if fetch:
                    return fetch(endpoint, params)
                resp = client.get(API + endpoint, params=params)
                resp.raise_for_status()
                return resp.json()

            def active():
                if stop and stop.is_set():
                    return False
                current = knowledge.status(catalog)
                return current["usable"] and stamp(current) == build

            # Validate IDs against the pinned local class names, not current names from another build.
            known = {
                (k, n)
                for k, n in catalog.execute(
                    "SELECT key,name FROM facts WHERE version=?", (info["version"],)
                )
            }

            def names(asset, **params):
                return {
                    x["id"]: x["name"]
                    for x in get(
                        "assets/" + asset, client_version=info["version"], **params
                    )
                    if (x["class_name"], x["name"]) in known
                    and (
                        asset == "heroes"
                        or x.get("type") == "upgrade"
                        and x.get("shopable")
                    )
                }

            if not due("complete"):
                return True
            heroes = names("heroes", only_active="true")
            items = names("items")
            if len(heroes) < 35 or len(items) < 120:
                raise ValueError("Patch IDs do not match catalog")
            common = dict(
                min_unix_timestamp=start,
                game_mode="normal",
                match_mode="ranked,unranked",
            )
            jobs = [
                (
                    "vs",
                    "hero-counter-stats",
                    dict(same_lane_filter="true", min_matches=20),
                ),
                (
                    "ally",
                    "hero-synergy-stats",
                    dict(same_lane_filter="true", min_matches=20),
                ),
                (
                    "duo",
                    "lane-matchup-stats",
                    dict(
                        group_by="hero_ids,enemy_hero_ids",
                        sample_time_s=480,
                        min_matches=50,
                    ),
                ),
            ]
            jobs.extend(
                ("items:" + name, "item-flow-stats", dict(hero_ids=i, min_matches=100))
                for i, name in heroes.items()
            )
            for kind, endpoint, params in jobs:
                if not due(kind):
                    continue
                if not active():
                    return
                raw = get("analytics/" + endpoint, **common, **params)
                if kind.startswith("items:"):
                    rows = {kind[6:]: build_path(raw, items)}
                else:
                    rows = aggregate(kind, raw, heroes)
                if not active():
                    return
                save(db, build, kind, rows, int(time.time()))
                if not fetch:
                    if stop:
                        if stop.wait(2):
                            return
                    else:
                        time.sleep(2)
            with db:
                db.execute(
                    "INSERT OR REPLACE INTO sync VALUES(?,?,?)",
                    ("complete", build, int(time.time())),
                )
            return True


def select(data, memory, question="", path=DB):
    """Read only indexed rows for this player. Zero network and no lock waits."""
    me = memory.get("controlled_hero")
    roster = memory.get("roster", {})
    if (
        not me
        or roster.get(me, "self") != "self"
        or me not in data.get("hero", {})
        or not path.is_file()
    ):
        return {}
    opening = memory.get("opening_lane") or {}
    allies = [
        n for n in opening.get("partners", []) if n != me and roster.get(n) == "ally"
    ]
    enemies = [
        n for n in opening.get("opponents", []) if n != me and roster.get(n) == "enemy"
    ]
    if not enemies:
        enemies = [
            r["hero"]
            for r in memory.get("recent_lane_opponents", [])
            if r.get("hero") != me
            and roster.get(r.get("hero")) == "enemy"
            and 0 <= memory.get("as_of", 0) - r["seen_at"] <= 30
        ]
        # These sightings do not establish a specific four-person assignment.
        allies = [] if enemies else allies
    shopping = bool(
        re.search(
            r"\b(item[s]?|build|buy|purchases?|shop|rush|spend|first item|gear)\b",
            question,
            re.IGNORECASE,
        )
    )
    counters = bool(
        re.search(
            r"\b(who counters|worst matchups?|hardest matchups?|bad matchups?|counterpicks?)\b",
            question,
            re.IGNORECASE,
        )
    )
    if (
        question
        and not shopping
        and not counters
        and not re.search(
            r"\b(lane|laning|matchup|duo|partner|win ?rate|counter|against|synergy|trade|opponents?)\b",
            question,
            re.IGNORECASE,
        )
    ):
        return {}
    if not (allies or enemies or shopping or counters):
        return {}
    try:
        with closing(
            sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0)
        ) as db:
            now = int(time.time())

            def read(kind, key):
                row = db.execute(
                    "SELECT value FROM facts WHERE kind=? AND k=? AND build=? AND ts BETWEEN ? AND ?",
                    (kind, key, stamp(data), now - MAX_AGE, now),
                ).fetchone()
                return json.loads(row[0]) if row else None

            out = {}
            for name in enemies[:2] if not counters else []:
                v = read("vs", me + "/" + name)
                if v:
                    out["vs " + name] = v
            if len(allies) == 1 and not counters:
                ally = allies[0]
                v = read("ally", pair([me, ally]))
                if v:
                    out["with " + ally] = v
                if len(enemies) == 2 and len(set(enemies)) == 2:
                    v = read("duo", pair([me, ally]) + "/" + pair(enemies))
                    if v:
                        out["duo"] = v
            if counters:
                rows = db.execute(
                    "SELECT k,value FROM facts WHERE kind='vs' AND k>=? AND k<? "
                    "AND build=? AND ts BETWEEN ? AND ?",
                    (me + "/", me + "0", stamp(data), now - MAX_AGE, now),
                )
                rates = [(key.split("/", 1)[1], json.loads(val)) for key, val in rows]
                supported = [(n, v) for n, v in rates if v["matches"] >= 1000]
                if supported:
                    supported.sort(key=lambda p: p[1]["wins"] / p[1]["matches"])
                    out["lowest observed final win rates for " + me] = dict(
                        supported[:3]
                    )
            if shopping:
                stages = read("items:" + me, me) or {}
                t = memory.get("as_of")
                for phase in (
                    PHASES
                    if "build" in question.lower() or type(t) != int
                    else [PHASES[sum(t >= x for x in (540, 1200, 1800))]]
                ):
                    if stages.get(phase):
                        out[phase] = stages[phase]
            return out
    except (OSError, sqlite3.Error, ValueError, TypeError, AttributeError):
        return {}


def rate(v):
    return round(100 * v["wins"] / v["matches"], 1)


def direct(question, memory):
    """Only narrow aggregate lookups. Personal results and decisions go to Luna."""
    q = " ".join(question.lower().strip(" .?!").split())
    me = memory.get("controlled_hero")
    if not me or not re.search(
        r"counter|worst matchup|win ?rate|eight minutes|8 minutes|players buy|common early",
        q,
    ):
        return None
    from fast_codex import reference

    data = reference.current()
    if me not in data.get("hero", {}):
        return None
    who = re.escape(me.lower())
    if re.fullmatch(
        rf"(?:who counters (?:me|{who})|what are (?:my|{who}'s) (?:worst|hardest) (?:lane )?matchups)(?: in lane| this patch| statistically)?",
        q,
    ):
        values = select(data, memory, "who counters me").get(
            "lowest observed final win rates for " + me
        )
        if values:
            return (
                f"{me}'s lowest observed match win rates when laning against "
                + ", ".join(f"{n} at {rate(v)} percent" for n, v in values.items())
                + ". Aggregate PvP, not your personal record."
            )
    if re.fullmatch(
        rf"(?:what do {who} players buy early|what are common early items for (?:me|{who}))",
        q,
    ):
        items = select(data, dict(memory, as_of=0), "buy").get("0-9m", {}).get("common")
        if items:
            return (
                f"Common early buys on {me} include "
                + ", ".join(items)
                + ". That's popularity, not a required order."
            )
    if re.fullmatch(
        r"how does (?:our|this) duo usually do in lane at (?:eight|8) minutes", q
    ):
        d = select(data, memory, "duo").get("duo")
        if d:
            diff = d["souls8"]
            return f"Across {d['samples']} PvP samples, our duo averaged {abs(diff)} souls {'behind' if diff < 0 else 'ahead'} at eight minutes."
    match = re.fullmatch(
        rf"what(?:'s| is) (?:the|{who}'s) (?:aggregate |match )?win ?rate (?:against|versus|vs) ([\w &'-]+?)(?: in lane| this patch)?",
        q,
    )
    if match:
        enemy = next((n for n in data["hero"] if n.lower() == match[1]), None)
        if enemy and enemy != me:
            # Hypothetical matchup query, never add this hero to the actual roster.
            lookup = dict(
                controlled_hero=me,
                roster={enemy: "enemy", me: "self"},
                opening_lane=dict(opponents=[enemy]),
            )
            row = select(data, lookup, "win rate").get("vs " + enemy)
            if row:
                return f"{me} won {rate(row)} percent of {row['matches']:,} PvP matches when laning against {enemy}. That's match wins, not lane wins."


def compact(rows, question):
    """Keep ordinary requests small and avoid putting unrelated numbers in speech."""
    if not rows:
        return {}
    if not question:
        return {"duo": rows["duo"]} if "duo" in rows else {}
    phases = {k: v for k, v in rows.items() if k in PHASES}
    if phases:
        return {
            "popular by phase, not optimal or ordered": {
                k: list(v["common"]) for k, v in phases.items()
            },
            "observed next phase examples": [
                v["transition"][:2] for v in phases.values() if "transition" in v
            ][:2],
        }
    if re.search(
        r"win ?rate|stat|counter|synergy|sample|matchup|duo", question, re.IGNORECASE
    ):
        return rows
    return {"duo": rows["duo"]} if "duo" in rows else {}


def maintain(stop):
    """Run outside the catalog writer and capture loop, retry incomplete refreshes."""
    import sys
    import httpx

    while not stop.is_set():
        try:
            refresh(stop)
        except (OSError, sqlite3.Error, httpx.HTTPError, KeyError, TypeError, ValueError, SystemExit) as exc:
            print(
                "Matchup refresh deferred",
                type(exc).__name__,
                file=sys.stderr,
                flush=True,
            )
        stop.wait(300)


if __name__ == "__main__":
    if not refresh():
        raise SystemExit("Matchup refresh requires a verified local catalog.")
