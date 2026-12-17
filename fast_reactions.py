"""Normal delivery except critical health and repeated deaths. Shuffle within each event, remembering only phrase indices."""

import json
import random
from pathlib import Path

BANK = {
    "danger": (
        "Get the fuck out. Now.",
        "Cover. Move your ass.",
        "Get back. No stupid shit.",
        "Live, bro. Get out.",
        "Out, bro. Heal.",
        "Break sight. Now.",
        "Stop, stop. Get out.",
        "Back the fuck up. Now.",
        "Cover first. Heal.",
        "No peek. You're low.",
        "Leave, bro. Seriously.",
        "Disengage. Reset.",
        "Get safe. No hero shit.",
        "Health, hello? Pull back.",
        "Back up. Live first.",
        "Get out. Don't donate.",
    ),
    "drop": (
        "Cut the angle, bro. You're getting cooked.",
        "Cover. Stop paying the idiot tax.",
        "Break sight. Give the guy a chance to miss, genius.",
        "Break sight. Fuck the ego.",
        "Cover, bro. Move.",
        "Break that angle.",
        "Get behind something. Anything, for fuck's sake.",
        "Back up, you're melting.",
        "Stop taking that shit. Move.",
        "Break sight. You're not bulletproof, dumbass.",
        "Drop back. Now.",
        "Make space, bro.",
        "Cover. Like, actually.",
        "Get out of the open. You're a fucking billboard.",
    ),
    "recovered": (
        "Okay. Health's back. Keep it.",
        "Look at that. A health bar.",
        "Health's back. Don't piss it away in installments, genius.",
        "You lived. Revolutionary.",
        "Okay, you lived. Don't immediately do something stupid.",
        "Health's back, by the way.",
        "Alive. I like this patch.",
        "Health's back. Try not to spend it like a dumbass.",
    ),
    # Original lines shaped by the exchanges at 0:48 and 3:29 in 8WpFyYkaAVY,
    # 2:16 and 5:53 in bCVih4q6gGc, and the self-correction in MetmWiDusrs.
    "death": (
        "That's really cool. No, that's fucking great.",
        "Like, what was that? What was that?",
        "Okay, explain the part where you live.",
        "Bro, what the fuck am I watching?",
        "No, no. I'm actually curious. For what?",
        "Is that how you play that? Jesus fucking Christ.",
        "Oh, you're dead. Sick fucking plan.",
        "Like, what are you doing? No, seriously, what are you doing?",
        "Like, how do you die there, bro?",
        "You're brain dead. Don't speak.",
        "Yeah, that went well. That went really fucking well.",
        "Are you stupid?",
        "Okay, okay. How's that supposed to work?",
        "Bro, they're gonna start charging you for coaching.",
        "You died for what, exactly?",
        "You planned that? That makes it so much fucking worse.",
        "Okay. What the fuck did we just accomplish?",
        "Oh, that's some absolute garbage right there.",
        "Oh my god. The confidence. The absolute lack of a fucking plan.",
        "Please tell me there's a reason for that shit.",
        "That looked terrible. Actually fucking terrible.",
        "Use your brain, please, idiot.",
        "What a performance. I'm gonna need a minute.",
        "No, like, what's the idea there?",
        "Very cool. Now you're fucking dead.",
        "Fucking shitter!",
    ),
    "again": (
        "Again? No, no. You just fucking died.",
        "Bro, you were just dead. You were just dead.",
        "Okay, okay. Are we trying to die nonstop?",
        "Use your brain, please. Again?",
        "You're dead again. That's really cool, by the way.",
        "Like, can we play one fucking life out?",
        "Wait. How are you dead already?",
        "Again, bro? What the fuck are we doing?",
        "Okay. I'm actually losing it. Again?",
        "You respawned for that? For that?",
        "No, I'm just wondering. Why are we dead again?",
        "You just got here, you absolute muppet.",
        "Another one. Can we stop, please?",
        "We're dead. Again. That's fucking ridiculous.",
        "Bro, how short was that life? Hello?",
        "Okay, this dying nonstop shit. Enough.",
    ),
    "kill": (
        "One dead. Put the acceptance speech away, dickhead. Push.",
        "Nice kill. Don't make the sequel a fucking donation.",
        "He's dead. Map, genius. Before his friends collect the idiot tax.",
        "Nice kill. Don't fucking donate it back.",
        "You killed him. Now take something, you greedy bastard.",
        "One dead. The wave's right there, Sherlock.",
        "Holy shit, you made that guy look like a fucking tutorial.",
        "He's dead. Where's the objective, or are we just collecting fucking souvenirs?",
        "You got one. Don't let the extra zero on your ego get you killed.",
        "Got him. Find your exit before your brain shuts off.",
        "That's a kill, by the way. Keep the ego reasonable.",
        "Okay, that was clean. Who the fuck has the mouse?",
        "Save the victory lap, bro. It's one kill, not a fucking dynasty.",
        "One dead. Make it worth something. A kill isn't a retirement plan.",
    ),
    "assist": (
        "Assist. Holy shit, cooperation is enabled.",
        "You helped. Don't fuck up the encore by going alone.",
        "An assist. Turns out the other five aren't decorative.",
        "An assist. Holy shit, you found the multiplayer part.",
        "Holy shit, your teammates have unlocked you as a playable character.",
        "You helped. Stay with them before you get any clever fucking ideas.",
        "Assist, bro. Shared custody of the kill.",
        "Assist. Two brain cells finally made contact.",
        "An assist. What's next, genius? Don't just stand there admiring it.",
        "Assist secured. Don't chase the fucking credits.",
        "Look at that. You showed up and something fucking died.",
        "You got the assist. Don't pull a hamstring patting yourself on the back.",
        "Assist. Group project. You finally opened the fucking document.",
        "Assist. Let the ego go, bro. The guy's fucking dead.",
        "Somebody clip that. He knows how to help and we've got evidence.",
    ),
}


# Short fragments from research/metro/{quotes,voice-quotes}.md mixed with
# original gameplay lines. Append so existing saved indices remain valid.
EXTRA = {
    "danger": [
        "Stop. Stop. No, no. Get out.",
        "Move, move! Get behind the damn wall.",
        "Get out, bro. Use your brain, please.",
        "Cover. Now. What the fuck?",
        "Pull back. Don't run it down.",
        "Get out. I'm actually begging.",
    ],
    "drop": [
        "Break sight. What is that damage?",
        "Get cover. That's fucking disgusting.",
        "Back up. That shit hurts, by the way.",
        "Okay, listen. Break sight.",
        "Move, bro. You're getting shit on.",
    ],
    "recovered": [
        "Okay. Okay. A health bar, finally.",
        "You're alive. That's really cool.",
        "You got health back. That's not a fucking dare.",
        "Health bar's back. Can we keep it for five whole seconds?",
    ],
    "death": [
        "That's really cool. No, that's... what is that?",
        "I'm frustrated. It's whatever, man.",
        "I need the one-forty IQ explanation, bro.",
        "And that's okay, right? I know you're not my rank. It's okay.",
        "The fuck was that? Like, actually.",
        "Oh, that should work that way. Sure.",
        "I can't tell if you're trolling or if that was your best effort.",
        "What is that? What is that fucking death?",
        "This guy is such a noob.",
        "Okay. We're dead. That's really fucking cool.",
        "You don't even understand why you're brain dead.",
        "Can you explain that shit to me, please?",
    ],
    "again": [
        "Stop. Stop. No, no, no. Again?",
        "Like, are we actually running it down?",
        "Again? That's some brain-dead shit, bro.",
        "I'm losing it. I'm actually losing it.",
        "Use your brain, please. One life.",
        "What the fuck? You were just dead.",
        "This is so bad. This is so fucking bad.",
        "Okay. Okay. Another one, by the way.",
        "Why the fuck are we dying nonstop?",
        "I'm still mad about the last one, bro.",
        "Again? That makes no fucking sense.",
        "Bro, the loading screen had more gameplay.",
    ],
    "kill": [
        "That's really cool. For us. That guy got absolutely shit on.",
        "One down. Use your brain, please. What can we steal?",
        "You killed him. Don't run it down celebrating.",
        "Holy shit. Good kill, bro. Check the map.",
        "One down. Use your brain, please, idiot. What's next?",
        "One dead. No refunds, you generous bastard.",
    ],
    "assist": [
        "Yeah, it counts. No, you're not carrying. Relax.",
        "Holy shit. An assist. Should I call your mother?",
        "An assist. You can stop auditioning for main character now.",
        "Good assist. Don't do some brain-dead chase now.",
        "You helped, by the way. Keep doing that shit.",
    ],
}
BANK["banter"] = ()
# Short transcript excerpts from research/metro/voice-quotes.md, then original riffs.
EXTRA["banter"] = [
    "Am I going to cry? No.",
    "Like, how do people stay sane playing this?",
    "You're a very talented player. At what, I'm still figuring out.",
    "Carry on, professor. I wanna see where this bullshit goes.",
    "Like, it's funny. Like once, man.",
    "Keep playing, genius. I'm trying to understand the thought process.",
    "Okay, okay. Keep playing, noob.",
    "Keep playing, bro. I'm emotionally invested now.",
    "Go on, genius. I'm taking notes.",
    "Like, are we cooking or ordering out?",
    "Keep playing, idiot. I wanna see where this goes.",
    "I'm gonna need a coffee. And a fucking explanation.",
]
EXTRA["kill"] += [
    "Oh my god, you killed him. I owe somebody money.",
    "Wait. Who taught you how to do that?",
    "You killed him. Somebody check on his keyboard.",
    "Send him the replay. Actually, no. He's suffered enough.",
    "You got a kill. Now do the hard part. Read the fucking map.",
    "He's dead. Check the wave before you chase another.",
    "Look at you, earning souls. Your first fucking job.",
    "Oh my god. He has to watch you play now.",
    "He's dead. Find the wave. It's the little guys, genius.",
    "One down. Can we hit a building or is that advanced shit?",
    "Bro, he's gonna queue a different game.",
    "Got him. Count who's missing. Use your fingers if you have to.",
]
EXTRA["assist"] += [
    "There's the assist. Look at us having friends.",
    "You helped! Is this a permanent feature or just a bug?",
    "Assist, bro. Group project, and you actually showed up.",
    "Assist. Shove together if you can. Don't suddenly get stupid.",
    "You got credit. No need to chase a second receipt.",
    "Okay, teamwork. Who the fuck are you?",
]
EXTRA["death"] += [
    "Okay, he's dead. How was the tour?",
    "Bro, even the kill feed looks embarrassed.",
    "That's one way to free up your schedule.",
    "Like, if you want coaching, bro, it's fifty bucks an hour.",
]
EXTRA["again"] += [
    "Again? Bro, I just sat down.",
    "Oh, a sequel. Somehow the budget got smaller.",
    "Like, are we speedrunning the fucking obituary?",
    "Welcome back. Your chair's still warm.",
]
EXTRA["kill"] += [
    "Okay, you killed him. Can we kill the wave too, or is that asking a lot?",
    "Nice. Now look at the map before his friends come collect.",
    "He's down. Buy something before that money turns into a stupid idea.",
]
EXTRA["assist"] += [
    "You helped. Holy shit. Now help shove the wave.",
    "Assist. Look at your health before you volunteer for round two.",
    "Okay, teamwork. Disgusting. Do it again.",
]
from fast_full_tilt import REACTIONS

for _event, _lines in REACTIONS.items():
    EXTRA[_event] += list(_lines)
for _event, _lines in EXTRA.items():
    BANK[_event] += tuple(_lines)


def shuffle_cycle(choices, recent):
    """Each choice once, with a rolling half-pool exclusion at the seam."""
    remaining = list(choices)
    window = max(1, len(remaining) // 2)
    history = list(recent)
    while remaining:
        eligible = [x for x in remaining if x not in history[-window:]]
        pick = random.choice(eligible or remaining)
        remaining.remove(pick)
        history.append(pick)
        yield pick


class RoastPause:
    """A punchline may only fill silence during the same confirmed death."""
    def __init__(self):
        self.remaining = 0

    def arm(self, count, state, stamp, text):
        self.remaining = count
        self.armed = stamp
        self.identity = (state["session"], state["events"], state["gaps"])
        pause = random.uniform(1.35, 2.1) if "?" in text else random.uniform(.95, 1.6)
        self.pause = pause
        self.due = stamp + pause
        self.expires = stamp + 9.0

    def poll_valid(self, state):
        return (state.get("live") and state.get("banner_confirmed")
                and self.identity == (state.get("session"), state.get("events"), state.get("gaps")))

    def poll_mic(self, state, stamp, audio, mic, output=None):
        from fast_student import conversation_busy
        if not self.remaining:
            return False
        # Wait for routing before dropping a punchline over a laugh or "yeah".
        cancelled = isinstance(audio, str) or mic.interrupted(self.armed)
        ready = self.poll(state, stamp, cancelled, output)
        return ready and audio is None and not conversation_busy(mic, stamp)

    def poll(self, state, stamp, busy, output=None):
        if not self.remaining:
            return False
        if busy or stamp > self.expires or not self.poll_valid(state):
            self.remaining = 0
            return False
        if output is not None:
            finish = output.last_finish()
            if finish is None:
                return False
            return stamp >= max(self.due, finish + self.pause)
        return stamp >= self.due


class Deck:
    def __init__(self, folder):
        self.path = Path(folder) / "reaction-order.json"
        try:
            self.data = json.loads(self.path.read_text())
            if not isinstance(self.data, dict):
                self.data = {}
        except (OSError, ValueError):
            self.data = {}
        sizes = self.data.get("_sizes", {})
        if not isinstance(sizes, dict):
            sizes = {}
        recent = self.data.get("_recent")
        if not isinstance(recent, dict):
            self.data["_recent"] = {}
        for event, lines in BANK.items():
            order = self.data.get(event)
            if (
                not isinstance(order, list)
                or not order
                or len(order) != len(set(i for i in order if type(i) is int))
                or not all(type(i) is int and 0 <= i < len(lines) for i in order)
            ):
                self.data[event] = random.sample(range(len(lines)), len(lines))

            else:
                previous = sizes.get(event, len(lines) - len(EXTRA[event]))
                if type(previous) is int and 0 < previous < len(lines):
                    fresh = [i for i in range(previous, len(lines)) if i not in order]
                    random.shuffle(fresh)
                    if fresh:
                        order.insert(0, fresh.pop())
                        for i in fresh:
                            order.insert(random.randint(1, len(order)), i)
        self.data["_sizes"] = {k: len(v) for k, v in BANK.items()}

    def sequence(self, event):
        if event not in ("death", "again"):
            return (event,)
        lengths = self.data.get("_lengths")
        if not isinstance(lengths, list) or not lengths or not all(
                type(x) is int and 1 <= x <= 3 for x in lengths):
            lengths = self.data["_lengths"] = random.sample([1, 2, 2, 2, 3, 3], 6)
        # A repeat death gets one angry opener, then dry, normal delivery.
        return (event,) + ("death",) * (lengths.pop() - 1)

    def take(self, event):
        order = self.data[event]
        index = order.pop(0)
        size = len(BANK[event])
        history = self.data["_recent"].get(event)
        if not isinstance(history, list) or any(type(i) is not int for i in history):
            history = []
        # Preserve the primed head until take() consumes it.
        recent = (history + [index])[-max(1, size // 2):]
        self.data["_recent"][event] = recent
        if not order:
            order.extend(shuffle_cycle(list(range(size)), recent))
        if event == "death":
            # Avoid stacking questions or repeating the same opening. Only
            # promote eligible lines before the next recording is primed.
            def rank(i):
                line, prev = BANK[event][i], BANK[event][index]
                return ("?" in prev and "?" in line, line.split()[0] == prev.split()[0])
            eligible = [i for i in order if i not in recent]
            if eligible:
                pick = min(eligible, key=rank)
                order.remove(pick)
                order.insert(0, pick)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data))
            tmp.replace(self.path)
        except OSError:
            pass
        return BANK[event][index]

GREETING = "Coach Metro here."


def speech_text(text, *, proactive=False):
    import re
    # A HUD label is not an interact prompt. Suppress fabricated mechanics
    # before either local synthesis or subscription speech.
    if re.search(r"(?i)\bshrines?\b", text) and re.search(
            r"(?i)\b(?:activat\w*|interact\w*|channel\w*|captur\w*|turn (?:it|the shrine) on|press [ef])\b", text):
        if proactive:
            return ""
        return "Defend friendly shrines and destroy enemy shrines. There's no activation step."
    # Retire the actual recurring punchlines without discarding the answer.
    text = re.sub(r"(?i)[,;]\s*(?:and the other options are|just don.t turn it into|so don.t turn the respawn into) (?:a|another) scenic detour[.!]?", ".", text)
    text = re.sub(r"(?i)\bteamwork is legal(?:,? by the way)?[.!]?", "", text).strip(" ,;")
    text = re.sub(r"(?i)\bscenic detour\b", "detour", text)
    text = re.sub(r"\bbots\b", "opponents", text, flags=re.I)
    text = re.sub(r"\bbot\b", "opponent", text, flags=re.I)
    return re.sub(r"(?i)\b(?:(?:i['\u2019]m|i am|it['\u2019]s|this is|your)\s+)?coach\s*metro\b(?:\s+(?:here|checking in|online))?[.,:!\s\u2014-]*", "", text).strip()


class Greeting:
    """Claim once per match. Observer IDs can change during a restart."""
    def __init__(self, folder):
        self.path = Path(folder) / "last-greeting.json"
        self.checked = None

    def claim(self, memory, now):
        with memory.lock:
            epoch = memory.data["match_epoch"]
            if epoch == self.checked or memory.rollback is not None:
                return False
            hud = memory.data["hud"]
            clock = hud.get("clock")
            if type(clock) is not int or clock < 0:
                return False
            if clock > 60 or hud.get("life") or any(x.get("kind") == "intro" for x in memory.data["audio"]):
                self.checked = epoch
                return False
            if (hud.get("hp") or 0) <= 100:
                return False
            self.checked = epoch
        try:
            last = json.loads(self.path.read_text())
            if last["epoch"] == epoch or abs(now - clock - last["start"]) <= 60:
                return False
        except (OSError, ValueError, KeyError, TypeError):
            pass
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(dict(epoch=epoch, start=now-clock)))
            tmp.replace(self.path)
        except OSError:
            return False
        return True


def generic_damage_verdict(text):
    """HP telemetry cannot establish what either team gained."""
    import re
    normalized = " ".join(re.findall(r"[a-z0-9]+", text.casefold()))
    return bool(re.search(
        r"\b(?:for (?:absolutely |fucking )*nothing|(?:paid|got|gained|achieved) (?:you |us )?(?:absolutely |fucking )*nothing|"
        r"nothing (?:back|in return|to show)|no payoff|(?:garbage|trash|bad|awful|terrible|worthless) trade|"
        r"trade (?:s |was |is )?(?:absolute |fucking )*(?:garbage|trash|bad|worthless)|"
        r"(?:lost|bled|dropped|burned|wasted) (?:[a-z0-9]+ ){0,3}(?:health|hp))\b", normalized
    ))


def death_followup(raw, opener, history):
    """Strip previously spoken openings before generating any review audio."""
    import re
    from difflib import SequenceMatcher

    label, sep, body = raw.partition("|")
    if not sep:
        body = raw
    previous = [a["line"] for a in history if a["kind"] in ("death", "again")][-10:]
    def words(s):
        return re.findall(r"[a-z0-9]+", s.casefold())
    for prior in [opener, *reversed(previous)]:
        tokens = words(prior)
        if not tokens:
            continue
        # Normalize punctuation and contractions while keeping the spoken fix intact.
        pattern = r"(?<!\w)" + r"[\W_]+".join(tokens) + r"(?!\w)"
        body = re.sub(pattern, "", body, flags=re.I).rstrip().lstrip(" .?!,;:-—…‘’“”\"'")
    if generic_damage_verdict(body) or words(body) in ([], ["skip"]) or (opener and len(words(body)) < 3):
        return None
    for prior in [opener, *previous]:
        if prior and SequenceMatcher(None,words(body),words(prior)).ratio() >= .82:
            return None
    return (label + sep if sep else "") + body
