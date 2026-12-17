"""Summarize observations. A gap or hidden wallet is never a zero."""

from collections import deque


class Analyst:
    def __init__(self):
        self.history = deque(maxlen=300)
        self.events = deque(maxlen=32)
        self.banner_count = 0
        self.in_respawn = False

    def push(self, state):
        self.history.append(state)
        banner = state["respawn_banner"]
        self.banner_count = self.banner_count + 1 if banner else 0
        if self.banner_count == 2 and not self.in_respawn:
            self.events.append(
                dict(kind="respawn_banner_confirmed", clock=state["clock"])
            )
            self.in_respawn = True
        if banner is False and state["hp"] is not None:
            if self.in_respawn:
                self.events.append(dict(kind="hp_visible_again", clock=state["clock"]))
            self.in_respawn = False

    def summary(self):
        hp = [s["hp"] for s in self.history if s["hp"] is not None]
        return dict(
            samples=len(self.history),
            lowest_observed_hp=min(hp, default=None),
            hp_samples=len(hp),
            events=list(self.events),
        )


def last_respawn(frames, seconds=15):
    """Return observed samples only. Never interpolate damage or infer a cause."""
    if not 1 <= seconds <= 60:
        raise ValueError("Choose 1 to 60 seconds")
    start = None
    for i in range(1, len(frames)):
        if frames[i]["respawn_banner"] and frames[i - 1]["respawn_banner"]:
            if i == 1 or not frames[i - 2]["respawn_banner"]:
                start = i - 1
    if start is None:
        return dict(status="no_confirmed_banner")
    clock = frames[start]["clock"]
    if clock is None:
        return dict(status="unknown_banner_time")
    points = []
    previous = clock
    last_hp_index = None
    for index in range(start - 1, -1, -1):
        frame = frames[index]
        t, hp = frame["clock"], frame["hp"]
        if (
            t is None
            or t > previous
            or t < clock - seconds
            or frame["respawn_banner"] is not False
        ):
            break
        previous = t
        if hp is not None:
            if last_hp_index is None:
                last_hp_index = index
            points.append(dict(clock=t, hp=hp))
    points.reverse()
    returned = None
    previous = clock
    for frame in frames[start + 1 :]:
        t = frame["clock"]
        if t is None or t < previous:
            break
        previous = t
        if frame["respawn_banner"] is False and frame["hp"] is not None:
            returned = t
            break
    return dict(
        status="observed",
        first_banner_clock=clock,
        hp_visible_again=returned,
        samples=points,
        last_hp_index=last_hp_index,
        net_hp_change=points[-1]["hp"] - points[0]["hp"] if len(points) > 1 else None,
    )


def price_gap(observation, quote):
    """Only compare visible wallet to full listed cost. No inventory assumptions."""
    if quote.get("usable") is not True or quote.get("kind") != "item":
        return dict(
            status="quote_unavailable", reason=quote.get("result", quote.get("status"))
        )
    cost = quote.get("facts", {}).get("cost")
    if type(cost) is not int or cost <= 0:
        return dict(status="missing_price")
    wallet = observation.get("souls")
    if (
        observation.get("status") != "experimental"
        or type(wallet) is not int
        or wallet < 0
    ):
        return dict(status="wallet_unknown")
    return dict(
        status="listed_price_comparison",
        item=quote["name"],
        version=quote["version"],
        wallet=wallet,
        listed_cost=cost,
        shortfall=max(0, cost - wallet),
        covers_listed_price=wallet >= cost,
    )
