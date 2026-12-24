"""The most anyone has done in one match, across the server. Mirrors records.ts."""
from typing import Iterable

from .fmt import MIN_RATE, count, fixed
from .insights import BESTS, flags, gap, is_duel, people
from .timeline import seconds, timeline


def flag_runs(game: dict) -> list[tuple[str, float]]:
    """Seconds from taking the flag off its stand to capturing it, for each capture made without a drop."""
    found = []
    # Who has each flag, if they took it from its stand themselves. One on the ground is lying until it goes home.
    held: dict[str, tuple[str, float] | None] = {"red": None, "blue": None}
    lying = {"red": False, "blue": False}
    for e in game.get("events") or []:
        if e["type"] == "death":
            continue
        flag = e["flag"]
        run, held[flag] = held[flag], None
        if e["type"] == "stolen" and not lying[flag]:
            held[flag] = (e["player"], seconds(e["at"]))
        if e["type"] == "scored" and run and run[0] == e["player"]:
            found.append((e["player"], seconds(e["at"]) - run[1]))
        lying[flag] = e["type"] == "dropped" or (e["type"] == "stolen" and lying[flag])
    return found


def player_records(games: Iterable[dict]) -> list[dict]:
    """The best by one player in one match. Whoever got there first keeps it until somebody beats it."""
    games = sorted(games, key=lambda g: g["id"])
    found = []
    for _, field, name in BESTS:
        seats = [(p[field] or 0, p, g) for g in games for p in people(g)]
        value, by, game = max(seats, key=lambda s: s[0], default=(0, None, None))
        if value:
            found.append({"name": name, "value": value, "said": count(value), "by": by, "game": game})
    runs = []
    for g in games:
        seats = {p["id"]: p for p in people(g)}
        runs += [(took, seats[who], g) for who, took in flag_runs(g) if who in seats]
    if runs:
        value, by, game = min(runs, key=lambda r: r[0])
        found.append({"name": "Quickest flag run", "value": value, "said": f"{fixed(value, 0)}s", "by": by, "game": game})
    return found


def comeback(game: dict) -> int:
    """How far down the winners were at their worst."""
    if game["winner"] == "draw":
        return 0
    sign = 1 if game["winner"] == "red" else -1
    return max([0, *(-sign * s.lead for s in timeline(game) or [])])


def match_records(games: Iterable[dict]) -> list[dict]:
    """The matches people would bring up."""
    games = sorted(games, key=lambda g: g["id"])
    kinds = [
        ("Biggest win", 2, lambda g: 0 if g["winner"] == "draw" else gap(g), lambda n, g: f"by {n}"),
        ("Biggest comeback", 2, comeback, lambda n, g: f"{n} down"),
        ("Highest score won by one flag", 3, lambda g: flags(g) if gap(g) == 1 else 0, lambda n, g: "–".join(str(s) for s in sorted((t["score"] for t in g["teams"]), reverse=True))),
        ("Most flags captured", 1, flags, lambda n, g: str(n)),
        ("Most kills by both teams", 1, lambda g: sum(p["kills"] for p in people(g)), lambda n, g: str(n)),
    ]
    found = []
    for name, least, of, say in kinds:
        top = max(games, key=of, default=None)
        if top and of(top) >= least:
            found.append({"name": name, "said": say(of(top), top), "game": top})
    return found


def split(games: Iterable[dict]) -> tuple[list[dict], list[dict]]:
    """Team matches and 1v1s hold their own records, since their numbers aren't comparable."""
    games = list(games)
    return [g for g in games if not is_duel(g)], [g for g in games if is_duel(g)]


def standing(games: Iterable[dict]) -> tuple[list[dict], list[dict]]:
    """Records by players and by matches worth mentioning elsewhere. With fewer than ten matches of a kind, nearly every one would hold something."""
    kinds = [kind for kind in split(games) if len(kind) >= MIN_RATE]
    return [r for kind in kinds for r in player_records(kind)], [r for kind in kinds for r in match_records(kind)]
