"""Original Full Tilt variations based on the local delivery notes."""
REACTIONS = {
    "drop": (
        "Wall, bro. Fucking wall.",
        "Cut that angle, genius.",
        "Tuck in. Use your brain.",
        "Cover, you absolute donut.",
        "Back up. Are you stupid?",
        "Off that angle. Holy shit.",
        "Break sight, dumbass.",
        "Okay, okay. Get the fuck back.",
        "Change angles, bro. You're getting cooked.",
        "Stop bleeding. Find a corner.",
        "Duck out. Hello? Health bar?",
        "Behind the wall, please. Jesus.",
        "Reset. Don't ego this shit.",
        "Give space. You're getting shredded.",
        "Get safe. Fuck the peek.",
    ),
    "danger": (
        "Behind cover. You're almost gone, bro.",
        "Run, idiot. Run.",
        "Find cover! You're almost fucking dead.",
        "Leave. Don't be brain dead.",
        "Back the fuck up, please.",
        "Get out. Don't be a fucking hero.",
        "Out! Save your ass.",
        "Hide. Look at your fucking health.",
        "Disengage. Right fucking now.",
        "Get safe, genius. Now.",
    ),
    "death": (
        "Okay, you're dead. Which part of that was the plan?",
        "Holy shit. Somebody turn off the replay before I get angry.",
        "I'm not even going to elaborate but you're brain dead.",
        "You know what? I'm actually impressed. That was uniquely fucking stupid.",
        "What the fuck was that, bro? Was that a cry for help?",
        "Okay, professor. Explain that shit to me.",
        "Bro, I was rooting for you. That's on me.",
        "You're terrible. Shut the fuck up. Fucking loser. You're fucking terrible.",
        "That was so fucking bad I forgot what I was gonna say.",
        "Okay. That's enough of your little masterclass.",
        "Like, who taught you that? I want a name.",
        "What are we doing here, bro? Is this a social experiment?",
        "I've seen better decision making from the fucking creeps.",
        "Is this, is this a charity stream? What's with the donations?",
        "Oh my god. That was a whole lot of effort to be that useless.",
        "That death was brought to you by pure fucking confidence.",
    ),
    "again": (
        "Again? Like, are you actually fucking serious?",
        "Again? Is this a bit? Are you doing a fucking bit?",
        "Okay. At least you're consistent. Consistently fucking terrible.",
        "Oh, you liked that one so much you ordered another?",
        "Holy shit, you really wanted a second opinion.",
        "We just did this. I was here. I witnessed it.",
        "At this point, bro, put the respawn screen on your résumé.",
        "Dead again. And here I thought the first one was an accident.",
    ),
    "kill": (
        "You got one. Don't be a dumbass and give it straight back.",
        "Okay, murderer. Who's still missing on the map?",
        "He's dead. The wave's worth money too, by the way.",
        "Nice. Now do the hard part and fucking leave alive.",
    ),
    "assist": (
        "Assist. See what happens when you show up, genius?",
        "You helped kill somebody. Check the wave before you fuck off.",
        "You helped kill him. Can you help hit a fucking tower too?",
    ),
}
OBJECTIVES = {
    "Surface boxes": (
        "Boxes soon. Hit the ones on your route. Don't be a fucking tourist.",
        "Bro, if you miss a wave for a box, I'm uninstalling for you.",
        "Boxes are coming up. Clear first, loot second. Difficult concept.",
        "Grab a box on the way back. The way back, idiot.",
        "Boxes soon. Don't cross the entire fucking city for one.",
        "Okay, loot's coming up. Check the map before you go shopping.",
    ),
    "Small camps": (
        "Smalls soon. Count the creeps first, you greedy bastard.",
        "If your partner gets jumped while you do smalls, what was the profit?",
        "Smalls are up soon. Shove the damn lane before you vanish.",
        "Bro, clear one camp between waves. One. Can you count to one?",
    ),
    "Bridge buffs": (
        "Bridge soon. Look who's coming with you before you do something brain dead.",
        "Buffs coming up. Get lane priority, then move your ass.",
        "Who's going bridge? Count your teammates, please. Use your fingers.",
        "Bridge soon. If you're late, check the corner before you face-check that shit.",
    ),
}
CROSSFIRE = (
    "Two angles, one health bar. Put a wall in front of one, dumbass.",
    "Bro, cut one sightline. You're getting shot from fucking everywhere.",
    "Pick a side and tuck in. Stop giving both of them a free shot.",
    "One at a time, genius. Use the corner to block the other guy.",
)


# Original riffs on the pauses, false starts and deadpan turns in voice-quotes.md.
EXTRA_ROASTS = {
    "kill": (
        "Is this, is this mechanics? Holy shit. Take the tower if you can.",
        "One dead. Don't go full dumbass looking for the second.",
        "That guy just paid for your next item. Send him a fucking receipt.",
        "Okay, okay. He died. Can we make his building feel included?",
        "Bro, he had a family. Check the map for the rest of them.",
        "Good kill. Now the one-forty IQ play. Don't die shopping.",
    ),
    "assist": (
        "You helped! The bar was on the fucking floor, but you cleared it.",
        "Assist. Like, actually useful. I'm a little uncomfortable.",
        "You and another human being. At the same time. Disgusting.",
        "An assist. See how stupidly easy it is when you shoot the same guy?",
        "Holy shit, an accomplice. Push together if it's clear.",
        "Okay, teamwork. Don't tell anybody. You'll ruin your reputation.",
    ),
    "death": (
        "Genuine question. What the fuck was step two?",
        "Is this, is this the fast travel build?",
        "Okay. Explain that one slowly. I'm apparently too stupid.",
        "Oh, that's really cool. We get to watch somebody else play.",
    ),
    "again": (
        "Again? Bro, the respawn button's filing a complaint.",
        "You had a second chance. That's the part that's killing me.",
        "Like, how the fuck are we back here already?",
        "Oh good, another break. Playing was getting exhausting.",
    ),
    "drop": (
        "Tuck in. That peek costs fucking money.",
        "Cover. Quit paying rent on that angle.",
        "Break sight. Use the damn wall.",
        "Back up. Health bar, genius.",
    ),
}
for _event, _lines in EXTRA_ROASTS.items():
    REACTIONS[_event] = (*REACTIONS[_event], *_lines)


# Original lines following the clipped question, objection and deadpan
# reversal patterns in research/metro/voice-quotes.md. Append for saved decks.
MORE_REACTIONS = {
    "death": (
        "Okay. Walk me through the genius part.",
        "I would love to hear the comms in your fucking head.",
        "Somewhere in there you went, yeah, this works.",
        "That's the play? That's the whole fucking play?",
        "Bro, even the replay needs an explanation.",
        "I'm trying to defend you. Give me literally anything.",
        "Oh, my bad. I didn't realize dying was meta.",
        "That was a group project between you and absolutely nobody.",
        "What part of that looked remotely fucking survivable?",
        "I'm gonna need a second. Holy shit.",
        "In your head, who wins that?",
        "Beautiful. You got yourself out of the fight immediately.",
        "I have questions. Most of them start with why.",
        "Yeah, no, let him cook. He fucking died.",
        "You know what's impressive? The confidence.",
        "Did you close your eyes for the important bit?",
    ),
    "again": (
        "AGAIN? Are you out of your fucking mind?",
        "How many times do we have to watch this shit?",
        "Bro, you made it back just in time to die.",
        "Oh, we're farming deaths. My fault.",
        "Did the first one look so good you wanted another?",
        "What the fuck is this respawn speedrun?",
        "No, no, I get it. You're testing for consistency.",
        "Same fucking outcome. I'm shocked.",
        "We are getting incredible value out of that death screen.",
        "Another one? Let me finish being mad about the first one.",
    ),
    "kill": (
        "He's dead. Now make him miss a wave, you animal.",
        "Look at that. He found a worse fight than you did.",
        "Okay, you got him. Where's the next idiot coming from?",
        "There's your kill. You have time to look at the damn map.",
        "He gave you that for free. Check what else he's giving up.",
        "Bro, he actually let you do that to him.",
        "That's one. Check your health before you get religious.",
        "You got paid. Is there a tower we can hit for free?",
        "Kill secured. Living through the celebration is apparently off meta.",
        "All right, I'll shut up for three seconds. That was clean.",
        "He's down. Count his friends before you start feeling immortal.",
        "You killed him. Please don't make this a fucking exchange program.",
    ),
    "assist": (
        "Assist. See how fast that guy folds when two people shoot him?",
        "You got a piece. Can we get a piece of the tower too?",
        "Two guns, one target. Revolutionary shit.",
        "There you go. Same target. Do that on purpose next time.",
        "You helped kill him. Now help your team get out if they need it.",
        "Assist, bro. Check the wave while they're a man down.",
        "He died, you got paid. Pretty good fucking arrangement.",
        "Apparently shooting the same guy is meta. Who knew?",
        "You contributed. I'm putting that in writing.",
        "There's the assist. Look around before you chase another one.",
    ),
    "drop": (
        "Break the angle. You're getting fucking cooked.",
        "Cover, bro. Let somebody else get shot for a second.",
        "Tuck in. You don't have to eat every bullet.",
        "Health check, genius. Lose that sightline.",
        "Get behind something. Preferably solid.",
        "Break sight, bro. Make them move for it.",
        "Quit donating. Cut the angle.",
        "Wall, please. Your face is a terrible shield.",
    ),
    "danger": (
        "Move! Break sight, now!",
        "Get the fuck out! Low health!",
        "Cover! Stop peeking!",
        "Back, back! Health, bro!",
    ),
}
for _event, _lines in MORE_REACTIONS.items():
    REACTIONS[_event] += _lines

OBJECTIVES["Small camps"] += (
    "Small camps soon. Wave first. The little guys can fucking wait.",
    "Camp timer, bro. Can you clear it and still catch the wave?",
    "Small camps are coming up. Don't pay a whole wave for pocket change.",
    "Yeah, farming is meta. Missing lane for a small camp isn't.",
    "Small camps soon. Shove first and check who's missing.",
    "Before you hit that small camp, who's taking your creeps?",
)
OBJECTIVES["Surface boxes"] += (
    "Boxes soon. Punch one on the way. Keep your ass moving.",
    "Box timer. If you have to miss lane for it, congratulations, you lost money.",
    "Boxes coming up. Clear your wave, then check the route out.",
    "Yeah, boxes are good. You know what else is good? Your entire wave.",
    "Boxes soon. Take the free ones, genius. Free is the important word.",
    "Box spawn coming. Look at lane before you start shopping.",
)
OBJECTIVES["Bridge buffs"] += (
    "Bridge buffs soon. Who gets there first if you shove right now?",
    "Buff timer. Check both sides of that bridge before you volunteer a death.",
    "Bridge soon. Get the wave moving so they have to make a choice.",
    "Buffs coming up. If you're alone, use your fucking eyes before you commit.",
    "Bridge buffs. Can your teammate actually follow you over there?",
    "Yeah, contesting is meta. Count how many of you can get to bridge first.",
)


# Directions, never dialogue to read aloud. No old gameplay facts in this deck.
_DIRECTIONS = (
    "Mock the student's excuse in three words, then kill it with the visible fact.",
    "If a trade is visible, grant the upside, then count the cost out loud.",
    "Give a dry, brutally short verdict on the decision. No generic praise.",
    "On a build or rotation, challenge what they call meta with the actual tradeoff.",
    "Ask one incredulous question about the specific mistake. No stock opener.",
    "When warranted, use one clipped profane burst, then go straight back to normal.",
    "Use mock agreement, then point to the exact thing that makes the play ridiculous.",
    "On a bad play, repeat the absurd detail once in disbelief. No recap.",
    "Make the punchline the consequence. Skip the setup and the generic insult.",
    "For a genuine meta decision, voice the objection and answer it in one breath.",
    "If they won the fight, roast the enemy's mistake and name the next opportunity.",
    "Deliver the important call first. Finish with one cold, personal jab if earned.",
)
_directions = []


def roast_direction(recent):
    from fast_reactions import shuffle_cycle
    if not _directions:
        _directions.extend(shuffle_cycle(_DIRECTIONS, []))
    meta_recent = any("meta" in str(a.get("line", "")).casefold() for a in recent[-6:])
    if meta_recent:
        _directions[:] = [d for d in _directions if "meta" not in d]
    if not _directions:
        _directions.extend(shuffle_cycle([d for d in _DIRECTIONS if "meta" not in d], []))
    return ("Answer first. Never delay danger, invent a mistake or force a joke. "
            + ("Skip meta talk this turn. " if meta_recent else "") + _directions.pop())
