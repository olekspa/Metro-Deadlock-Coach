"""Compact coaching reference derived from the locally verified build."""
import html
import json
import os
import re
import time
from pathlib import Path
from contextlib import closing
import sqlite3

from deadlockcoach import knowledge
from fast_matchup import TIPS

FILE = knowledge.DB.parent / "fast" / "game-codex.json"
SHRINES = ("Shrines are defensive base structures. Defend friendly shrines and destroy enemy shrines. "
           "They are not activated, interacted with, captured, or channeled. "
           "A Friendly Shrine label does not grant a player action.")
LESSONS = {
    "wave": "Before trading, check which creeps are about to die. Secure the last hit from cover before committing to a chase.",
    "rotate": "Check the incoming wave, exposed objectives and last enemy sightings before leaving lane. Missing enemies are not proof of safety.",
    "death": "Use the last safe position and the first observable change to teach one alternative. Do not infer the cause of death from a single image.",
    "trade": "Compare health spent to the actual payoff. Check the partner's angle and an escape route before extending.",
    "push": "Check for an allied wave and a safe exit before hitting a structure. Identify who can respond before committing.",
}


def clean(value):
    text = html.unescape(re.sub(r"<[^>]+>", " ", value or ""))
    return " ".join(text.split())[:240]


def build(db, status):
    if not status.get("usable") or status["status"] != "installed_match":
        return {}
    entries = {"hero": {}, "ability": {}, "item": {}}
    descriptions = {}
    for name, kind, raw in db.execute(
        "SELECT name,kind,payload FROM facts WHERE version=? AND kind IN ('hero','ability','item')",
        (status["version"],)):
        data = json.loads(raw)
        if kind == "hero":
            row = {"abilities": list(data.get("slots", {}).values())}
        else:
            desc = data.get("description") or {}
            if kind == "ability" and isinstance(desc, dict):
                descriptions.setdefault(name, []).append(re.sub("<[^>]+>", "", desc.get("desc") or "").lower())
            row = {key: clean(desc[key]) for key in ("desc","active","passive")
                   if isinstance(desc, dict) and isinstance(desc.get(key), str)}
            if kind == "item" and type(data.get("cost")) is int:
                row["cost"] = data["cost"]
        entries[kind][name] = row
    for hero, (ability, keyword, tip) in TIPS.items():
        row = entries["hero"].get(hero, {})
        if ability in row.get("abilities", []) and any(keyword in text for text in descriptions.get(ability, [])):
            row["counterplay"] = tip
    return dict(version=status["version"], revision=status["revision"], source=knowledge.API,
                checked=status["checked"], coaching=LESSONS, **entries)


def export(db, path=FILE):
    """Called by the catalog writer only. Never put a refresh on the audio path."""
    try:
        data = build(db, knowledge.status(db))
        if not data:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf8")
        tmp.replace(path)
    except (sqlite3.Error, OSError, ValueError, TypeError, AttributeError) as exc:
        print("Codex export unavailable", type(exc).__name__, file=__import__("sys").stderr)


class Reference:
    def __init__(self):
        self.data = {}
        self.next_check = 0
        self.key = None

    def current(self):
        t = time.monotonic()
        if t >= self.next_check:
            self.next_check = t + 5
            try:
                db = knowledge.open_reader()
                if db is None:
                    return self.clear()
                with closing(db):
                    s = knowledge.status(db)
                if not s["usable"] or s["status"] != "installed_match":
                    return self.clear()
                key = s["version"], s["revision"], s["checked"]
                if key != self.key:
                    data = json.loads(FILE.read_text(encoding="utf8"))
                    if (data["version"], data["revision"], data["checked"]) != key:
                        return self.clear()
                    self.data, self.key = data, key
            except (OSError, sqlite3.Error, ValueError, KeyError, TypeError):
                return self.clear()
        if self.key and not 0 <= time.time()-self.key[2] < knowledge.TTL:
            return self.clear()
        return self.data

    def clear(self):
        self.key, self.data = None, {}
        return {}

    def select(self, question, memory):
        data = self.current()
        from fast_objectives import select as objective_cards
        structure = objective_cards(question, memory)
        if re.search(r"\bshrines?\b", question, re.I):
            structure["shrines"] = SHRINES
        if not data:
            return structure
        q = " " + " ".join(re.findall(r"[\w]+", question.casefold())) + " "
        result = {"build":data["version"], **structure}
        for kind in ("item","ability","hero"):
            names = data[kind] if question else {}
            for name in sorted(names, key=len, reverse=True):
                key = " ".join(re.findall(r"\w+", name.casefold()))
                if key and " "+key+" " in q:
                    result[kind] = {name:names[name]}
                    break
        own = memory.get("controlled_hero")
        if own in data["hero"] and "hero" not in result:
            result["hero"] = {own:{"abilities":data["hero"][own]["abilities"]}}
        roster = memory.get("roster", {})
        tips = {}
        for name in (memory.get("opening_lane") or {}).get("opponents", []):
            tip = data["hero"].get(name, {}).get("counterplay")
            if name != own and roster.get(name) == "enemy" and tip:
                tips[name] = tip
        if tips:
            result["opening_counters"] = dict(list(tips.items())[:2])
        for key, text in LESSONS.items():
            if key in q:
                result["coaching"] = text
                break
        from fast_stats import select, compact
        matches = compact(select(data, memory, question),question)
        if matches:
            result["pvp"] = matches
        return result if len(result)>1 else {}


reference = Reference()
