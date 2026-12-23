"""Pairs of players: who wins together, and who keeps meeting. Mirrors pairs.ts."""
from itertools import combinations, product
from typing import Iterable

from .insights import is_duel

# Matches together, or against each other, before a pair is listed
MIN_TOGETHER = 5


def _in_order(a: dict, b: dict) -> tuple[dict, dict]:
    return (a, b) if a["id"] < b["id"] else (b, a)


def duos(games: Iterable[dict], least: int = MIN_TOGETHER) -> list[dict]:
    """Every two players who were on the same side often enough, best win rate first."""
    found: dict[tuple, dict] = {}
    for g in games:
        for team in g["teams"]:
            for a, b in combinations(team["players"], 2):
                who = _in_order(a, b)
                duo = found.setdefault((who[0]["id"], who[1]["id"]), {"who": who, "played": 0, "won": 0})
                duo["played"] += 1
                duo["won"] += g["winner"] == team["name"]
    return sorted((d for d in found.values() if d["played"] >= least), key=lambda d: (-d["won"] / d["played"], -d["played"]))


def rivalries(games: Iterable[dict], least: int = MIN_TOGETHER) -> list[dict]:
    """Every two players on opposite sides often enough, those who met most first. Whoever has won more comes first."""
    found: dict[tuple, dict] = {}
    for g in games:
        red, blue = g["teams"]
        for r, b in product(red["players"], blue["players"]):
            who = _in_order(r, b)
            pair = found.setdefault((who[0]["id"], who[1]["id"]), {"who": who, "met": 0, "won": [0, 0], "drew": 0, "duels": 0})
            pair["met"] += 1
            pair["duels"] += is_duel(g)
            if g["winner"] == "draw":
                pair["drew"] += 1
            else:
                pair["won"][0 if (r if g["winner"] == "red" else b) is who[0] else 1] += 1
    kept = [p for p in found.values() if p["met"] >= least]
    for p in kept:
        if p["won"][1] > p["won"][0]:
            p["who"], p["won"] = p["who"][::-1], p["won"][::-1]
    return sorted(kept, key=lambda p: (-p["met"], p["won"][0] - p["won"][1]))
