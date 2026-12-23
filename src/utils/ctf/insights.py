"""Everything worked out from the stats files. Pure functions. Mirrors insights.ts."""
import math
from collections import Counter
from dataclasses import dataclass
from statistics import median as _median
from typing import Callable, Iterable

from .fmt import MIN_RATE, fixed, half_up, listed, map_name, ordinal, percent, player_name, plural, side_name
from .timeline import timeline, twist

# Enough games for a rate to mean something
MIN_GAMES = MIN_RATE
# Matches with a winner needed before anything is concluded about winning
MIN_MATCHES = 12


# ━ Matches ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


def is_duel(g: dict) -> bool:
    """One player a side at most. These say nothing about teams, so they are often left out."""
    return all(len(t["players"]) <= 1 for t in g["teams"])


def duelists(g: dict | None) -> tuple[str, str] | None:
    """Who was in a 1v1, red first. None for anything else, or when a side was empty."""
    if not g or not is_duel(g) or not all(t["players"] for t in g["teams"]):
        return None
    red, blue = (player_name(t["players"][0]) for t in g["teams"])
    return red, blue


def headline(g: dict, match: dict | None) -> str:
    """Red takes Winter, or in a 1v1, Alice beats Bob on Winter."""
    names, where = duelists(match), map_name(g["map"])
    if not names:
        return f"A draw on {where}" if g["winner"] == "draw" else f"{side_name(g['winner'])} takes {where}"
    won, lost = names[::-1] if g["winner"] == "blue" else names
    return f"{won} and {lost} draw on {where}" if g["winner"] == "draw" else f"{won} beats {lost} on {where}"


def sizes(g: dict) -> str:
    """Who really turned up, e.g. 2 v 3. The match's own team size is only what the lobby was set to."""
    return " v ".join(str(len(t["players"])) for t in g["teams"])


def team_total(team: dict, field: str) -> int | None:
    """A count over a team, or None when nobody in it has the number recorded."""
    known = [p[field] for p in team["players"] if p[field] is not None]
    return sum(known) if known else None


def flags(g: dict) -> int:
    return sum(t["score"] for t in g["teams"])


def gap(g: dict) -> int:
    return abs(g["teams"][0]["score"] - g["teams"][1]["score"])


def people(g: dict) -> list[dict]:
    return [p for t in g["teams"] for p in t["players"]]


LEADS = [
    ("Steals", "flags_stolen", False),
    ("Returns", "flags_returned", False),
    ("Kills", "kills", False),
    ("Blocks carried", "flag_distance", False),
    ("Fewest deaths", "deaths", True),
]


def winners_lead(games: Iterable[dict]) -> tuple[list[dict], list[dict]]:
    """How often the team that led each count also won, and the counts with too few matches to say."""
    decided = [g for g in games if not is_duel(g) and g["winner"] != "draw"]
    counted = []
    for name, field, fewest in LEADS:
        matches = won = 0
        for g in decided:
            red, blue = (team_total(t, field) for t in g["teams"])
            if red is None or blue is None or red == blue:
                continue
            matches += 1
            won += ("red" if (red > blue) != fewest else "blue") == g["winner"]
        counted.append({"name": name, "matches": matches, "won": won})
    leads = [c for c in counted if c["matches"] >= MIN_MATCHES]
    return sorted(leads, key=lambda c: -c["won"] / c["matches"]), [c for c in counted if c["matches"] < MIN_MATCHES]


def median(values: list[float]) -> float | None:
    return _median(values) if values else None


def map_figures(games: list[dict]) -> dict:
    """How a map plays, from its team matches."""
    n = len(games)

    def total(field):
        return sum(team_total(t, field) or 0 for g in games for t in g["teams"])

    steals = total("flags_stolen")
    return {
        "flags": sum(map(flags, games)) / n if n else None,
        "kills": total("kills") / n if n else None,
        "steals": steals / n if n else None,
        "success": total("flags_scored") / steals if steals else None,
        "seconds": median([g["duration_seconds"] for g in games if g["duration_seconds"] is not None]),
        "close": sum(gap(g) <= 1 for g in games),
    }


def story(g: dict) -> str | None:
    """How a match went, in a sentence or two: the thing people would bring up first."""
    red, blue = g["teams"]
    if not people(g):
        return None
    duel = is_duel(g)

    def name(t):
        return player_name(t["players"][0]) if duel and t["players"] else side_name(t["name"])

    def inside(t):
        return player_name(t["players"][0]) if duel and t["players"] else t["name"]

    def steals(t):
        return team_total(t, "flags_stolen") or 0

    def kills(t):
        return team_total(t, "kills") or 0

    if g["winner"] == "draw":
        return f"Nobody could break the tie. {name(red)} stole the flag {plural(steals(red), 'time')}, {inside(blue)} {steals(blue)}."
    won, lost = (red, blue) if g["winner"] == "red" else (blue, red)
    by = won["score"] - lost["score"]

    def ahead(a, b):
        """Only a fifth or more counts as a lead, and not down to a couple of kills or steals"""
        return a - b >= 3 and a >= b * 1.2

    parts = []
    turn = twist(timeline(g) or [], g["winner"], lambda t: name(red if t == "red" else blue))
    if turn:
        parts.append(turn)
    elif lost["score"] == 0 and won["score"] >= 3:
        parts.append(f"A shutout: {inside(lost)} stole the flag {plural(steals(lost), 'time')} and never got it home.")
    elif ahead(kills(lost), kills(won)):
        parts.append(f"{name(lost)} won the fights, {kills(lost)} kills to {kills(won)}, but {inside(won)} won {'by a single flag' if by == 1 else 'the flags'}.")
    elif ahead(steals(lost), steals(won)):
        parts.append(f"{name(lost)} got to the flag more often, {steals(lost)} steals to {steals(won)}, but brought {'one fewer' if by == 1 else 'fewer'} home.")
    elif by == 1:
        parts.append("Decided by a single flag.")
    elif by >= 5:
        parts.append(f"{name(won)} ran away with it.")

    carrier = max(won["players"], key=lambda p: p["flags_scored"], default=None)
    scored = carrier["flags_scored"] if carrier else 0
    if not duel and scored >= 3 and won["score"] < scored * 2 and scored <= won["score"]:
        parts.append(
            f"{player_name(carrier)} scored all {won['score']} of {won['name']}'s flags."
            if scored == won["score"]
            else f"{player_name(carrier)} scored {scored} of {won['name']}'s {won['score']}."
        )
    elif ahead(kills(won), kills(lost)):
        parts.append(f"{name(won)} led the kills {kills(won)} to {kills(lost)}.")
    elif not parts:
        parts.append(f"{name(won)} turned {plural(steals(won), 'steal')} into {plural(won['score'], 'flag')}; {inside(lost)} got {lost['score']} from {steals(lost)}.")
    return " ".join(parts)


STANDOUTS = [
    ("Most captures", "flags_scored", lambda n: plural(n, "capture")),
    ("Most kills", "kills", lambda n: plural(n, "kill")),
    ("Best streak", "best_killstreak", lambda n: f"{n} kills in a row"),
    ("Most blocks carried", "flag_distance", lambda n: f"{n:,} blocks carried"),
]


def standouts(g: dict) -> tuple[dict | None, list[dict]]:
    """The player of a team match, if one led three things or more, and the best at whatever is left."""
    if is_duel(g):
        return None, []
    everyone = [{"player": p, "team": t["name"]} for t in g["teams"] for p in t["players"]]
    found = []
    for name, field, say in STANDOUTS:
        value = max((e["player"][field] or 0 for e in everyone), default=0)
        if value:
            found.append({"name": name, "value": value, "said": say(value), "by": [e for e in everyone if e["player"][field] == value]})
    for e in everyone:
        led = [s for s in found if len(s["by"]) == 1 and s["by"][0]["player"]["id"] == e["player"]["id"]]
        if len(led) >= 3:
            return {**e, "led": led}, [s for s in found if s not in led]
    return None, found


# ━ Players ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


def win_rate(p: dict) -> float:
    return p["games_won"] / p["games_played"]


def kill_ratio(p: dict) -> float:
    """Kills per death, counting no deaths as one so it stays a number."""
    return p["kills"] / max(1, p["deaths"])


def per_game(field: str) -> Callable[[dict], float]:
    return lambda p: p[field] / p["games_played"]


@dataclass
class Measure:
    name: str
    short: str
    of: Callable[[dict], float]
    say: Callable[[float], str] = fixed


# In the order they go round the radar chart: winning, then fighting, then defending, then attacking
MEASURES = [
    Measure("Win rate", "Win rate", win_rate, percent),
    Measure("K/D", "K/D", kill_ratio),
    Measure("Kills a game", "Kills", per_game("kills")),
    Measure("Returns a game", "Returns", per_game("flags_returned")),
    Measure("Steals a game", "Steals", per_game("flags_stolen")),
    Measure("Captures a game", "Captures", per_game("points_scored")),
]


def average(values: list[float]) -> float:
    return sum(values) / len(values)


def shape(pool: list[dict], of: Callable[[Measure], float]) -> list[float]:
    """Each measure as a share of the best on the server."""
    found = []
    for m in MEASURES:
        best = max(map(m.of, pool))
        found.append(min(1, of(m) / best) if best else 0)
    return found


def comparable(players: list[dict]) -> list[dict]:
    return [p for p in players if p["games_played"] >= MIN_GAMES]


def place_of(pool: list[dict], p: dict, of: Callable[[dict], float]) -> int:
    return sum(of(x) > of(p) for x in pool) + 1


def standout(pool: list[dict], p: dict) -> list[dict] | None:
    """What a player is known for against the others with enough games, best first. None when there is nothing fair to say."""
    if p["games_played"] < MIN_GAMES or len(pool) < 5:
        return None
    scored = []
    for what, field in [("steals", "flags_stolen"), ("captures", "points_scored"), ("flag returns", "flags_returned"), ("kills", "kills")]:
        of = per_game(field)
        every = [of(x) for x in pool]
        mean = average(every)
        spread = math.sqrt(sum((n - mean) ** 2 for n in every) / len(every))
        scored.append({"what": what, "place": place_of(pool, p, of), "z": (of(p) - mean) / spread if spread else 0})
    return sorted(scored, key=lambda s: -s["z"])


def describe(pool: list[dict], p: dict) -> str:
    """The line under a player's name."""
    scored = standout(pool, p)
    if not scored:
        if p["games_played"] < MIN_GAMES:
            return f"{plural(p['games_played'], 'game')} played. Comparisons start at {MIN_GAMES}."
        return f"Comparisons start once five players have {MIN_GAMES} games."
    low = [s for s in scored if s["z"] <= -0.4]
    near = [s for s in scored if s["z"] > -0.4]

    def at(s):
        return f"{ordinal(s['place'])} of {len(pool)} per game"

    best, worst = scored[0], scored[-1]
    if best["z"] >= 0.4:
        least = f", and least for {worst['what']}" if low else ""
        return f"Stands out most for {best['what']}, {at(best)}{least}."
    if len(low) == 1:
        return f"Near the server average, except for {worst['what']}: {at(worst)}."
    if low and near:
        return f"Near the server average for {listed([s['what'] for s in near])}, and below it for {listed([s['what'] for s in low])}."
    if low:
        return f"Below the server average per game so far, and closest to it for {low[0]['what']}."
    return "All-rounder: close to the server average for steals, captures, returns and kills."


@dataclass
class Appearance:
    """A match, from the side of a player who was in it"""

    game: dict
    team: str
    stats: dict
    mates: list[dict]
    foes: list[dict]
    result: str  # won, lost or drew


def history(games: list[dict], matches: dict[int, dict], player_id: str) -> list[Appearance]:
    """The listed matches a player was in, newest first."""
    found = []
    for game in games:
        teams = matches[game["id"]]["teams"] if game["id"] in matches else []
        for i, team in enumerate(teams):
            stats = next((p for p in team["players"] if p["id"] == player_id), None)
            if stats:
                result = "drew" if game["winner"] == "draw" else "won" if game["winner"] == team["name"] else "lost"
                mates = [p for p in team["players"] if p["id"] != player_id]
                found.append(Appearance(game, team["name"], stats, mates, teams[1 - i]["players"], result))
                break
    return found


def splits(mine: list[Appearance], keys: Callable[[Appearance], list[str]], least: int) -> list[tuple[str, int, int]]:
    """(key, won, played) for whatever `keys` gives, best win rate first."""
    played, won = Counter(), Counter()
    for a in mine:
        for key in keys(a):
            played[key] += 1
            won[key] += a.result == "won"
    rows = [(key, won[key], n) for key, n in played.items() if n >= least]
    return sorted(rows, key=lambda r: (-r[1] / r[2], -r[2]))


# What a best is called, what it counts, and what the records call it
BESTS = [
    ("Kills", "kills", "Most kills"),
    ("Best streak", "best_killstreak", "Longest killstreak"),
    ("Captures", "flags_scored", "Most captures"),
    ("Steals", "flags_stolen", "Most steals"),
    ("Returns", "flags_returned", "Most returns"),
    ("Blocks carried", "flag_distance", "Most blocks carried"),
]


def bests(mine: list[Appearance]) -> list[dict]:
    """The most a player has done in one match, leaving out what they never did or never had recorded."""
    found = []
    for name, field, record in BESTS:
        at = max(mine, key=lambda a: a.stats[field] or 0, default=None)
        if at and at.stats[field]:
            found.append({"name": name, "value": at.stats[field], "game": at.game, "record": record})
    return found


def loadouts(mine: list[Appearance]) -> dict | None:
    """The cards a player brings most, and their last hand, from the matches with cards on record."""
    recorded = [a for a in mine if a.stats.get("cards") is not None]
    last = next((a for a in recorded if a.stats["cards"]), None)
    if not last:
        return None
    taken = Counter(card for a in recorded for card in dict.fromkeys(c["id"] for c in a.stats["cards"]))
    return {"matches": len(recorded), "most": taken.most_common(), "last": last}


def habits(pool: list[dict], p: dict, mine: list[Appearance], matches: dict[int, dict]) -> list[dict]:
    """How often a steal comes home, and how much of their side's work is theirs."""
    found = []
    if p["flags_stolen"] >= MIN_RATE:
        others = [x for x in pool if x["id"] != p["id"]]
        usual = min(1, sum(x["points_scored"] for x in others) / max(1, sum(x["flags_stolen"] for x in others)))
        found.append({
            "name": "Steals brought home",
            "about": f"{p['points_scored']} captures from {p['flags_stolen']} steals, all time",
            "share": min(1, p["points_scored"] / p["flags_stolen"]),
            "mark": f"Everyone else: {half_up(usual * 100)}%",
        })
    teams = [a for a in mine if a.mates and a.game["id"] in matches]
    if len(teams) < MIN_RATE:
        return found
    even = average([1 / (len(a.mates) + 1) for a in teams])
    for what, field in [("kills", "kills"), ("captures", "flags_scored"), ("returns", "flags_returned")]:
        own = sum(a.stats[field] for a in teams)
        every = own + sum(m[field] for a in teams for m in a.mates)
        if every >= MIN_RATE:
            found.append({
                "name": f"Share of team {what}",
                "about": f"{own:,} of {every:,} {what}",
                "share": own / every,
                "mark": f"Even split: {half_up(even * 100)}%",
            })
    return found


def meetings(mine: list[Appearance], other: str, matches: dict[int, dict]) -> dict:
    """Two players' matches together: facing each other, and on the same side."""
    against = [a for a in mine if any(p["id"] == other for p in a.foes)]
    together = [a for a in mine if any(p["id"] == other for p in a.mates)]
    recorded = [events for a in against if (events := matches[a.game["id"]].get("events"))]
    kills = None
    if recorded:
        own = mine[0].stats["id"]
        deaths = Counter((e["killer"], e["player"]) for events in recorded for e in events if e["type"] == "death")
        kills = {"from": len(recorded), "theirs": deaths[own, other], "others": deaths[other, own]}
    results = Counter(a.result for a in against)
    return {
        "against": against, "together": together, "kills": kills,
        "won": results["won"], "lost": results["lost"], "drew": results["drew"],
        "won_together": sum(a.result == "won" for a in together),
    }
