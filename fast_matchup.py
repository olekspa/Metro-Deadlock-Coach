"""Lane advice selected by independently verified visual and catalog evidence."""
import json
import re

# Each tip is conditional. A hero's kit doesn't establish unlock or cooldown.
TIPS = {
    "Bebop": ("Grapple Arm", "pulls", "Bebop hook. Peek from cover, bro. Stop giving him a straight line."),
    "Abrams": ("Shoulder Charge", "wall", "Against Abrams, step sideways. Don't line yourself up with a wall."),
    "Violet": ("Still Life", "looking", "Break sight on Violet's sketch. Quit posing for the portrait."),
    "Holliday": ("Powder Keg", "barrel", "Give Holliday's barrel space. You can farm from another angle."),
    "Baba": ("Threadsap", "thread", "Against Baba, move off the thread's path before it bursts."),
    "Paige": ("Bookwyrm", "dragon", "Sidestep Paige's dragon. Running straight back keeps you in its path."),
    "Solomon": ("Setup Bishop", "bishop", "Check Solomon's bishop before committing. Pick a different angle."),
    "Paradox": ("Pulse Grenade", "expands", "Clear Paradox's grenade early. The pulses spread out."),
    "Deadman Danny": ("Strix Salvo", "line", "Step across Danny's missile line. Don't run along it."),
    "The Doorman": ("Call Bell", "delay", "Move away from Doorman's bell. The explosion comes later."),
    "Drifter": ("Rend", "cone", "Keep your distance from Drifter. Don't volunteer for the swipe."),
    "Dynamo": ("Kinetic Pulse", "pulse", "Against Dynamo, stagger your angles. Don't both eat the same pulse."),
    "Rem": ("Pillow Toss", "knockback", "Watch Rem's knockback. Check what's behind you before trading."),
    "Apollo": ("Disengaging Sigil", "explodes", "Don't chase Apollo through the sigil. Let it explode first."),
    "McGinnis": ("Spectral Wall", "wall", "Against McGinnis, keep a second exit. One wall can split you."),
    "Victor": ("Pain Battery", "charges", "Damage charges Victor's battery. Leave yourself an exit before trading."),
    "Lady Geist": ("Soul Exchange", "swaps", "Low Geist? Finish from range. Don't hand her a health swap."),
    "Seven": ("Static Charge", "stuns", "If Seven charges you, split from your teammate before the stun."),
    "Haze": ("Sleep Dagger", "sleeps", "Against Haze, change your peek. Don't give her a free sleep dagger."),
    "Vindicta": ("Stake", "tethers", "Against Vindicta, stay near cover. A stake can trap you out there."),
    "Infernus": ("Afterburn", "burning", "Short trades against Infernus. Break sight before the burn builds."),
    "Kelvin": ("Frost Grenade", "heals", "Kelvin can heal with that grenade. Don't overcommit to the chase."),
    "Mo & Krill": ("Burrow", "underground", "When Mo burrows, make space. Save a dash for the exit."),
    "Lash": ("Ground Strike", "airborne", "Check high ground against Lash. He can dive straight down."),
    "Sinclair": ("Vexing Bolt", "travels", "Sinclair's bolt hits harder from range. Peek near cover."),
    "Mirage": ("Djinn's Mark", "marks", "Against Mirage, respect the mark damage. Leave before you're low."),
    "Calico": ("Gloom Bombs", "delay", "Move out of Calico's bombs. Don't wait for the explosion."),
    "Graves": ("Grasping Hands", "rift", "Against Graves, route around the rift. Don't walk straight through."),
    "Nurse Harrow": ("Leech Therapy", "leeches", "Harrow's leeches keep hurting. Leave yourself health for the retreat."),
    "Grey Talon": ("Spirit Snare", "trap", "Check the corner for Talon's trap before chasing."),
    "Venator": ("Hex-Lined Snap Trap", "trap", "Check the choke for Venator's trap. Don't face-check it."),
    "Billy": ("Bashdown", "melee", "Space Billy's slam. You don't need to trade in melee range."),
    "Rat King": ("Scrap Grenade", "multiple", "Rat King's grenade pops more than once. Stay clear."),
    "Shiv": ("Serrated Knives", "bleed", "Shiv's knives stack bleed. Break sight after the first hit."),
    "Pocket": ("Barrage", "slow", "Duck behind cover during Pocket's barrage. Don't tank the slow."),
    "Ivy": ("Stone Form", "stunning", "Bait Ivy's stone form. Save your burst until she lands."),
    "Celeste": ("Light Eater", "cone", "Spread against Celeste. Don't both stand in the same cone."),
    "Mina": ("Sanguine Retreat", "untargetable", "Bait Mina's retreat before committing your burst."),
    "Vyper": ("Slither", "slide", "Vyper slides uphill. Don't count on that slope to save you."),
    "Viscous": ("Puddle Punch", "knockup", "Keep moving against Viscous. Don't line up for the punch."),
    "Warden": ("Binding Word", "move away", "If Warden curses you, move away from the starting spot immediately."),
    "Silver": ("Entangling Bola", "movement", "Dodge Silver's bola early. It can shut down your escape."),
    "Wraith": ("Card Trick", "cards", "Wraith builds cards from weapon damage. Cut those trades short."),
    "Yamato": ("Power Slash", "channel", "When Yamato charges the slash, step behind cover."),
}


def load_tips():
    from contextlib import closing
    from deadlockcoach import knowledge
    import sqlite3

    db = knowledge.open_reader()
    if db is None:
        return {}
    with closing(db):
        try:
            status = knowledge.status(db)
            if not status.get("usable") or status.get("status") != "installed_match":
                return {}
            slots = {}
            descriptions = {}
            for hero, kind, raw in db.execute(
                "SELECT name, kind, payload FROM facts WHERE version=? AND kind IN ('hero','ability')",
                (status["version"],),
            ):
                record = json.loads(raw)
                if kind == "hero":
                    slots[hero] = record["slots"].values()
                else:
                    desc = (record.get("description") or {}).get("desc") or ""
                    descriptions.setdefault(hero, []).append(re.sub("<[^>]+>", "", desc).lower())
            return {hero: dict(hero=hero, ability=ability, tip=line, build=status["version"])
                    for hero, (ability, keyword, line) in TIPS.items()
                    if ability in slots.get(hero, ()) and
                    any(keyword in d for d in descriptions.get(ability, []))}
        except (sqlite3.Error, OSError, ValueError, KeyError, TypeError, AttributeError):
            return {}


class TipCatalog:
    """Retry a cold catalog while the observer refreshes it in the background."""
    def __init__(self):
        self.next_check = 0
        self.entries = {}

    def get(self):
        import time
        now = time.monotonic()
        if now >= self.next_check:
            self.entries = load_tips()
            self.next_check = now + (120 if self.entries else 4)
        return self.entries


def matchups(result, frames, sightings, tips):
    if not sightings or len(frames) != 3 or not tips:
        return []
    if any(f.get("life") != frames[-1].get("life") or f.get("gap") != frames[-1].get("gap")
           or f.get("session") != frames[-1].get("session") for f in frames):
        return []
    enemies = {s["hero"] for s in sightings if s["team"] == "enemy"}
    allies = {s["hero"] for s in sightings if s["team"] != "enemy"}
    output = []
    for opponent in result.get("lane_opponents", []):
        name = opponent.get("hero")
        if (name in enemies - allies and name in tips
                and opponent.get("last") is True
                and (opponent.get("first") is True or opponent.get("middle") is True)
                and tips[name] not in output):
            output.append(tips[name])
    return output[:2]


def taught(history, hero):
    # A radar call made while the catalog was cold only reported a contact.
    for entry in history:
        topic = entry.get("topic")
        if str(topic).startswith("brief:{"):
            brief = json.loads(topic[6:])
            if hero in brief["enemies"] or hero in brief.get("seen", []):
                return True
        if topic in ("matchup:" + hero, "lane-threat:" + hero):
            return True
        if topic == "radar:enemy:" + hero and "Check the next corner before you walk up." not in entry.get("line", ""):
            return True
    return False


def choose_tip(result, previous, clock):
    """One introduction per confirmed lane opponent per observer session."""
    if result.get("change") in ("worsening", "recovering"):
        return None
    for opponent in result.get("opponents", []):
        key = "matchup:" + opponent["hero"]
        if taught(previous, opponent["hero"]):
            continue
        if any(str(a.get("topic")).startswith("matchup:") and
               type(a.get("clock")) is int and clock - a["clock"] < 40 for a in previous):
            return None
        return key, opponent["tip"]
