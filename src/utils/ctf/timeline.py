"""The order things happened in a match, cut into stretches that each end with a capture. Mirrors timeline.ts."""
from dataclasses import dataclass
from datetime import datetime

from .fmt import side_name


def seconds(at: str) -> float:
    return datetime.fromisoformat(at).timestamp()


@dataclass
class Stretch:
    scorer: dict | None  # {player, team}, or None for what came after the last capture
    red: int
    blue: int
    start: float
    at: float
    carry: float | None  # seconds from taking the flag to bringing it home
    moments: list[tuple[float, dict]]

    @property
    def lead(self) -> int:
        """Above zero when red is ahead"""
        return self.red - self.blue


def timeline(game: dict) -> list[Stretch] | None:
    """Times count from the first event, since when play itself began is not recorded."""
    events = game.get("events")
    if not events:
        return None
    sides = {p["id"]: t["name"] for t in game["teams"] for p in t["players"]}
    zero = seconds(events[0]["at"])
    score = {"red": 0, "blue": 0}
    found: list[Stretch] = []
    moments: list[tuple[float, dict]] = []
    start = 0.0
    for event in events:
        at = seconds(event["at"]) - zero
        moments.append((at, event))
        if event["type"] != "scored":
            continue
        # The flag brought home is the other side's
        team = sides.get(event["player"]) or ("blue" if event["flag"] == "red" else "red")
        score[team] += 1
        taken = next((t for t, e in reversed(moments) if e["type"] == "stolen" and e["player"] == event["player"]), None)
        found.append(Stretch({"player": event["player"], "team": team}, score["red"], score["blue"], start, at, None if taken is None else at - taken, moments))
        moments, start = [], at
    if moments:
        found.append(Stretch(None, score["red"], score["blue"], start, moments[-1][0], None, moments))
    return found


def _captures(stretches: list[Stretch]) -> list[Stretch]:
    return [s for s in stretches if s.scorer]


def twist(stretches: list[Stretch], winner: str, name=side_name) -> str | None:
    """The turn people would tell the match by: a comeback, a late winner, a lead that kept moving."""
    captures = _captures(stretches)
    if len(captures) < 2 or not captures[-1].lead:
        return None
    won = "red" if captures[-1].lead > 0 else "blue"
    if winner != won:
        return None
    leads = [s.lead if won == "red" else -s.lead for s in captures]
    down = max(0, -min(leads))
    if down >= 2:
        return f"{name(won)} came back from {down} down."
    if len(captures) > 2 and all(n <= 0 for n in leads[:-1]):
        return f"{name(won)} never led until the last flag."
    signs = [n > 0 for n in leads if n]
    changes = sum(a != b for a, b in zip(signs, signs[1:]))
    if changes > 1:
        return f"The lead changed hands {'twice' if changes == 2 else f'{changes} times'}."
    return None


def _last_not_ahead(captures: list[Stretch], winner: str) -> int:
    sign = 1 if winner == "red" else -1
    return max((i for i, s in enumerate(captures) if sign * s.lead <= 0), default=-1)


def decider(stretches: list[Stretch], winner: str) -> Stretch | None:
    """The capture that put the winners ahead for good."""
    captures = _captures(stretches)
    if winner == "draw":
        return None
    at = _last_not_ahead(captures, winner) + 1
    return captures[at] if at < len(captures) else None


def swing(stretches: list[Stretch], winner: str) -> str | None:
    """What the order of the captures shows that the final score can't."""
    told = twist(stretches, winner)
    captures = _captures(stretches)
    if told or winner == "draw" or len(captures) < 2:
        return told
    if captures[-1].lead * (1 if winner == "red" else -1) <= 0:
        return None
    level = _last_not_ahead(captures, winner)
    if level < 0:
        return f"{side_name(winner)} led from the first capture."
    return f"Level at {captures[level].red}–{captures[level].blue} before {winner} took it."
