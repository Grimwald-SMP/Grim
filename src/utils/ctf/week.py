"""One week on the server. Weeks run Monday to Sunday in UTC, so everyone sees the same one. Mirrors week.ts."""
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from typing import Iterable

from .insights import flags, gap, is_duel, people
from .records import comeback


def week_of(at: str) -> date:
    """The Monday a moment belongs to"""
    day = datetime.fromisoformat(at).astimezone(timezone.utc).date()
    return day - timedelta(days=day.weekday())


def week_name(week: date) -> str:
    """December 14 to 20, or December 28 to January 3"""
    end = week + timedelta(days=6)
    return f"{week:%B} {week.day} to {end.day if end.month == week.month else f'{end:%B} {end.day}'}"


def weeks(games: Iterable[dict]) -> dict[date, list[dict]]:
    """Matches by the week they started in, newest first."""
    found: dict[date, list[dict]] = {}
    for g in sorted(games, key=lambda g: -g["id"]):
        at = g["created_at"] or g["ended_at"]
        if at:
            found.setdefault(week_of(at), []).append(g)
    return dict(sorted(found.items(), reverse=True))


def best_match(games: list[dict]) -> tuple[dict, str]:
    """The match of the week, and what made it one. Team matches first."""

    def drama(g):
        back = comeback(g)
        return (back * 4 if back >= 2 else 0) + (5 if gap(g) <= 1 else 0) + flags(g) / 4

    game = max([g for g in games if not is_duel(g)] or games, key=drama)
    why = []
    if comeback(game) >= 2:
        why.append(f"a comeback from {comeback(game)} down")
    if gap(game) <= 1:
        why.append("a draw" if game["winner"] == "draw" else "decided by one flag")
    said = ", ".join([*why, f"{flags(game)} flags captured"])
    return game, said[0].upper() + said[1:]


def recap(games: list[dict]) -> dict:
    tally: dict[str, dict] = {}
    cards, hands = Counter(), 0
    for g in games:
        for team in g["teams"]:
            for p in team["players"]:
                own = tally.setdefault(p["id"], {"player": p, "played": 0, "won": 0, "kills": 0, "flags_scored": 0, "flags_returned": 0})
                own["played"] += 1
                own["won"] += g["winner"] == team["name"]
                for field in ("kills", "flags_scored", "flags_returned"):
                    own[field] += p[field]
                if p.get("cards"):
                    hands += 1
                    cards.update(list(dict.fromkeys(c["id"] for c in p["cards"])))
    everyone = sorted(tally.values(), key=lambda t: (-t["won"], t["played"]))
    most = []
    for one, field in [("kill", "kills"), ("capture", "flags_scored"), ("return", "flags_returned")]:
        ranked = sorted((t for t in everyone if t[field]), key=lambda t: -t[field])
        if ranked:
            top = [t for t in ranked if t[field] == ranked[0][field]]
            runner = ranked[len(top)] if len(ranked) > len(top) else None
            most.append({"one": one, "value": top[0][field], "top": top, "next": runner and (runner["player"], runner[field])})
    return {
        "games": games, "duels": sum(map(is_duel, games)), "people": everyone, "most": most, "best": best_match(games),
        "maps": Counter(g["map"] for g in games if g["map"]).most_common(),
        "cards": cards.most_common(), "hands": hands,
        "flags": sum(map(flags, games)), "kills": sum(p["kills"] for g in games for p in people(g)),
    }
