"""Local mic routing for hands-free practice only. No voice or transcript storage."""

import re

_CONTROL = re.compile(
    r"^(?:hey |okay |please )*(?:(?:coach |metro )+)?(?:stop(?: coach| coaching| talking| listening)?|end session|enough)(?: please| now)*$"
)
_ADDRESS = re.compile(r"\b(?:hey coach|hey metro|coach metro|metro|coach)\b")
_REQUEST = re.compile(
    r"^(?:what|which|where|when|why|how|who|whose|can|could|would|should|did|do|does|am|is|are|was|will|have|has|any|help|advice|ideas|tips)\b"
    r"|\b(?:what do|what should|how do|how can|where do|where should|should i|can i|do i|can you|did i|who am i|tell me|help me|teach me|explain|show me|look at|check (?:the |my )?|review|watch (?:my|the)|give me|talk to me)\b"
    r"|^(?:map|build|items?|next play|next move|rotate|push|buy|back off|go in|farm|gank|fight|stay|retreat|replay|damage|health|hp|souls|lane|left or right|again|repeat that)$"
)
_CORRECTION = re.compile(
    r"\b(?:wrong|misheard|misread|mixed up|actually meant|i meant|i said|i asked|that s not|that wasn t|that was|it was|you missed|on my team|my teammate|not an enemy|not a camp|got (?:a|the) (?:kill|assist)|i had to|i killed|i died|i need help|i m stuck|i m lost|getting ganked|i can t|calm down|less yelling|be quiet|stop (?:yelling|repeating|saying|doing)|more aggressive)\b"
)
_CHAT = re.compile(
    r"^(?:yeah|yes|yep|no|nope|okay|ok|uh|um|oh|wow|cool|great|good|nice|fine|sure|right|alright|thanks|thank you|got it|i know|bye|bye bye|haha|lol|bro|dude|damn|shit|fuck|whatever|all right|let s go)(?: (?:yeah|yes|okay|ok|uh|um|oh|cool|nice|thanks|bro|man|dude|right|good|great|sure|shit|fuck))*$"
)
_FEEDBACK = re.compile(
    r"\b(?:logs?|transcripts?|tts|latency|telemetry|voice cloning|qwen|pocket tts|the model|the experience|more reactions|more variations|more proactive|it s repeating|it keeps repeating|it s not responding)\b"
)


_SILENCE = re.compile(
    r"^(?:(?:hey|okay|please|coach|metro) )*(?:stop(?: talking| speaking| coach)?|"
    r"shut (?:the fuck )?up|be quiet|quiet|enough)(?: (?:please|now|metro|coach))*$"
)


def voice_control(text):
    q = " ".join(re.findall(r"[a-z0-9]+", text.casefold()))
    if _SILENCE.fullmatch(q):
        return "silence"
    if _CONTROL.fullmatch(q):
        return "stop"
    return None


# Whisper often returns statements without punctuation. Recognize lane
# callouts and clipped follow-ups without turning every sound into a request.
_GAME = re.compile(
    r"\b(?:deadlock|walkers?|guardians?|lanes?|creeps?|troopers?|minimap|"
    r"gank(?:s|ed|ing)?|parry|ult(?:imate)?s?|sinners?|mid ?boss|urn|"
    r"rejuv(?:enator)?|bridge buff|shrines?|zipline|respawn|cooldowns?|"
    r"assists?|kills?|teammates?|opponents?|souls|hp|builds?|items?|"
    r"minions?|counterplay|matchup|rotat(?:e|ion|ing)|pushing|denies|"
    r"team ?fight|jungle|last hit|outnumbered|low health|level up)\b"
)
_FOLLOWUP = re.compile(
    r"^(?:and |but |so )?(?:now what|then what|over there|this one|that one|"
    r"one more|next one|same thing|anything else|something else|more detail|"
    r"say it again|repeat|why not|too late|go on|keep going|still there|"
    r"talk to me|give me|tell me|you said|you told me|you never|you didn t|"
    r"you re not|you can t|you see|you know|you sure|you hear|thoughts on|"
    r"how about|what about|need (?:help|advice)|they re|they are|we re|"
    r"i (?:have|got|did|tried|went|bought|lost|missed|can|don t|didn t))\b"
)


def ignored_reason(text):
    q = " ".join(re.findall(r"[a-z0-9]+", text.casefold()))
    if not q:
        return "empty"
    if _CHAT.fullmatch(q):
        return "chatter"
    return "feedback" if _FEEDBACK.search(q) else "unmatched"


def gameplay(text):
    if _GAME.search(text):
        return True
    from fast_matchup import TIPS

    # Avoid matching ordinary English words such as "seven" in unrelated speech.
    return text in {name.casefold() for name in TIPS} or (
        bool(
            re.search(r"\b(?:against|enemy|their|our|with|vs|versus|killed by)\b", text)
        )
        and any(" " + name.casefold() + " " in " " + text + " " for name in TIPS)
    )


def route(text, awaiting=False):
    q = " ".join(re.findall(r"[a-z0-9]+", text.casefold()))
    control = voice_control(text)
    if control:
        return control
    if not q:
        return "ignore"
    if _ADDRESS.search(q) and not _FEEDBACK.search(q):
        return "direct"
    if _CHAT.fullmatch(q):
        return "answer" if awaiting and q in ("yes", "no", "yeah", "nope") else "ignore"
    if (
        _FEEDBACK.search(q)
        and not re.search(
            r"\b(?:should i|what do i|where do i|help me|tell me|can you|did i|why did|how do i)\b",
            q,
        )
        and not re.match(r"^(?:hey )?(?:coach|metro)\b", q)
    ):
        return "ignore"
    if _ADDRESS.search(q):
        return "direct"
    if re.fullmatch(r"is .+ on (?:my|our|their) team", q):
        return "direct"
    if _CORRECTION.search(q):
        return "correction"
    q = re.sub(
        r"^(?:(?:okay|ok|yeah|so|um|uh|hey|bro|please|well|like|wait|and|no) )+", "", q
    )
    if (
        "?" in text
        or _REQUEST.search(q)
        or re.search(
            r"\b(?:watch|check|look|explain|suggest|recommend|guide|teach|call out|remind me|focus on|shut up|quiet|say that again|slower|faster)\b",
            q,
        )
    ):
        return "direct"
    if _FOLLOWUP.search(q) or gameplay(q):
        return "direct"
    if awaiting:
        return "answer"
    # Whisper often drops punctuation, names and the first question word.
    if re.search(
        r"\b(?:hello|hello there|you there|you hear me|talk to me|respond|answer me|you listening|say something|i need|i want|i think|i feel|i should|i was|i just|i m|let s|we should|we need|you think|your thoughts)\b",
        q,
    ):
        return "direct"
    return "ignore"


def expects_answer(history, clock):
    if not history or type(clock) is not int:
        return False
    # A short automatic warning can land between a question and the reply.
    for last in reversed(history):
        if type(last.get("clock")) is not int:
            continue
        if not 0 <= clock - last["clock"] <= 15:
            return False
        if last.get("kind") in ("answer", "analysis", "death", "again"):
            return last.get("line", "").rstrip().endswith("?")
    return False


def conversation_busy(headset, now):
    return headset is not None and bool(
        getattr(headset, "speaking", False)
        or getattr(headset, "pending", None)
        or now < getattr(headset, "quiet_until", 0)
    )


def next_input(events, headset, state, now):
    # Only emergency HP and stop may jump a question, even before VAD
    # finalizes the first fragment. Never dequeue lower priority work here.
    item = events.update(state, now, emergency_only=True)
    if item is not None:
        return item
    item = headset.next_turn()
    if item is not None:
        return item
    # Use the gap while Luna is preparing an answer. A ready student reply
    # still goes first. No interruption of an active speaker or danger cue.
    if (
        not getattr(headset, "speaking", False)
        and now - getattr(events, "last_defense", -100) >= 4
    ):
        item = events.update(state, now, defense_only=True)
        if item is not None:
            return item
    if conversation_busy(headset, now):
        return None
    return events.update(state, now)
