"""What people bring and how matches are won. Mirrors meta.ts."""
import math
from collections import Counter
from dataclasses import dataclass
from itertools import combinations
from typing import Iterable

import numpy as np

from .cards import BY_ID, COLLECTIBLE
from .insights import flags, is_duel, median
from .timeline import seconds, timeline

ENDINGS = {
    "captured": "Captured",
    "killed": "Carrier was killed",
    "died": "Carrier died by accident",
    "other": "Dropped, or time ran out",
}
# Hands with a card before its wins are compared, and players who have to have been seen both with and without it
MIN_HANDS = 30
MIN_PLAYERS = 3
DRAWS = 400


@dataclass
class Hand:
    """One player's cards in one match"""

    match: int
    player: str
    preset: int | None  # None for their own cards
    won: float  # 1 for a win, a half for a draw
    cards: list[str]
    used: set[str]  # of those they have to use themselves


def held_cards(known: list[dict]) -> set[str]:
    return {c["id"] for c in known if c.get("play_type") == "held"}


def hands(games: Iterable[dict], known: list[dict]) -> list[Hand]:
    held = held_cards(known)
    found = []
    for g in games:
        for team in g["teams"]:
            won = 0.5 if g["winner"] == "draw" else float(g["winner"] == team["name"])
            for p in team["players"]:
                cards = p.get("cards")
                if cards is None:
                    continue
                found.append(Hand(
                    g["id"], p["id"], cards[0]["preset"] if cards else None, won,
                    list(dict.fromkeys(c["id"] for c in cards)),
                    {c["id"] for c in cards if c["played_at"] and c["id"] in held},
                ))
    return found


def _comparer(own: list[Hand]):
    """How much more often players win with a card than the same players without it, and the range that could really be in.

    Teammates share a result, so whole matches are redrawn. The draws are the same ones the site makes, so both show the
    same range.
    """
    matches = {m: i for i, m in enumerate(sorted({h.match for h in own}))}
    players = {p: i for i, p in enumerate(dict.fromkeys(h.player for h in own))}
    # How many times each match comes up in each draw. The first row is the matches as they were.
    counts = np.ones((DRAWS + 1, len(matches)))
    counts[1:] = 0
    seed = 1
    for d in range(1, DRAWS + 1):
        for _ in matches:
            seed = seed * 48271 % 2147483647
            counts[d, int(seed / 2147483647 * len(matches))] += 1
    weight = counts[:, [matches[h.match] for h in own]]
    who = np.zeros((len(own), len(players)))
    who[range(len(own)), [players[h.player] for h in own]] = 1
    won = np.array([h.won for h in own])

    def compare(card: str) -> tuple[float, float, float] | None:
        has = np.array([card in h.cards for h in own])
        yes, no = weight[:, has] @ who[has], weight[:, ~has] @ who[~has]
        yes_won = (weight[:, has] * won[has]) @ who[has]
        no_won = (weight[:, ~has] * won[~has]) @ who[~has]
        both = (yes > 0) & (no > 0)
        if both[0].sum() < MIN_PLAYERS:
            return None
        safe_yes, safe_no = np.where(both, yes, 1), np.where(both, no, 1)
        w = np.where(both, yes * no / (safe_yes + safe_no), 0)
        total = w.sum(axis=1)
        seen = total > 0
        lift = (w * (yes_won / safe_yes - no_won / safe_no)).sum(axis=1)[seen] / total[seen]
        draws = np.sort(lift[1:])
        n = len(draws)
        return float(lift[0]), float(draws[math.floor(n * 0.025)]), float(draws[math.ceil(n * 0.975) - 1])

    return compare


def card_figures(every: list[Hand], known: list[dict], presets: bool = False) -> list[dict]:
    """Every card in players' own hands, and in presets too if asked. Presets never count towards winning more."""
    own = [h for h in every if h.preset is None]
    counted = every if presets else own
    held = held_cards(known)
    owners = {c["id"]: c["owners"] for c in known}
    compare = _comparer(own) if own else None
    found = []
    for card in dict.fromkeys(c for h in counted for c in h.cards):
        taken = [h for h in counted if card in h.cards]
        chosen = sum(h.preset is None for h in taken)
        lift = compare(card) if chosen >= MIN_HANDS else None
        found.append({
            "id": card, "taken": len(taken), "chosen": chosen, "share": len(taken) / len(counted),
            "players": len({h.player for h in taken}), "owners": owners.get(card),
            "used": sum(card in h.used for h in taken) / len(taken) if card in held else None,
            "lift": lift and lift[0], "range": lift and lift[1:],
        })
    return found


def pairs(every: list[Hand]) -> list[dict]:
    """Cards that share a hand more often than their popularity explains. One player's habit isn't a strategy, so it takes two."""
    own = [h for h in every if h.preset is None and h.cards]
    alone = Counter(c for h in own for c in h.cards)
    met: dict[tuple, list[str]] = {}
    for h in own:
        for two in combinations(sorted(h.cards), 2):
            met.setdefault(two, []).append(h.player)
    found = []
    for (a, b), who in met.items():
        chance = alone[a] * alone[b] / len(own)
        if len(set(who)) >= 2 and len(who) >= 3 and len(who) > chance * 1.2:
            found.append({"cards": (a, b), "together": len(who), "chance": chance, "players": len(set(who))})
    return sorted(found, key=lambda p: (p["chance"] - p["together"], -p["together"]))


def _steals(events: list[dict]) -> tuple[Counter, list[float]]:
    """How each steal ended, and the seconds from each steal to its capture."""
    ends, carries, holding = Counter(), [], {}
    for i, e in enumerate(events):
        if e["type"] == "stolen":
            ends["other"] += e["player"] in holding
            holding[e["player"]] = e["at"]
        elif e["type"] in ("scored", "dropped") and e["player"] in holding:
            since = holding.pop(e["player"])
            if e["type"] == "scored":
                ends["captured"] += 1
                carries.append(seconds(e["at"]) - seconds(since))
                continue
            # Dying drops the flag in the same second, and either may be listed first
            near = events[max(0, i - 6) : i + 7]
            death = next((d for d in near if d["type"] == "death" and d["player"] == e["player"] and d["at"] == e["at"]), None)
            ends["other" if not death else "killed" if death["killer"] else "died"] += 1
    ends["other"] += len(holding)  # still carrying when the match ended
    return ends, carries


def flow(games: list[dict]) -> dict:
    """How flags get home, and how much an early lead matters."""
    ends, carries = Counter(), []
    decided = first = behind = 0
    for g in games:
        if g.get("events"):
            e, c = _steals(g["events"])
            ends += e
            carries += c
        leads = [s.lead if g["winner"] == "red" else -s.lead for s in timeline(g) or [] if s.scorer]
        if leads and g["winner"] != "draw":
            decided += 1
            first += leads[0] > 0
            behind += min(leads) < 0
    return {
        "steals": ends.total(), "ends": {k: ends[k] for k in ENDINGS}, "carry": median(carries),
        "decided": decided, "first": first, "behind": behind,
        "captures": sum(map(flags, games)) / len(games) if games else None,
        "seconds": median([g["duration_seconds"] for g in games if g["duration_seconds"] is not None]),
    }


def unbrought(every: list[Hand], known: list[dict]) -> dict[str, list[tuple[str, int | None]]]:
    """Cards nobody has brought in any match on record, split by whether anyone could have."""
    brought = {c for h in every for c in h.cards}
    owners = {c["id"]: c["owners"] for c in known}
    left = [(c, owners.get(c)) for c in COLLECTIBLE if c not in brought]
    return {
        "owned": sorted((c for c in left if c[1]), key=lambda c: (-c[1], BY_ID[c[0]]["price"])),
        "unowned": sorted((c for c in left if c[1] == 0), key=lambda c: -BY_ID[c[0]]["price"]),
        "unsure": [c for c in left if c[1] is None],
    }


def of_kind(games: Iterable[dict], duel: bool, map_id: str | None) -> list[dict]:
    """1v1s and team matches are different games, so they are never added up."""
    return [g for g in games if is_duel(g) == duel and (not map_id or g["map"] == map_id)]
