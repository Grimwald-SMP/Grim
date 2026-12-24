"""What people kill with. Mirrors weapons.ts."""
import re
from collections import Counter, defaultdict
from typing import Iterable

from .cards import BY_ID
from .fmt import item_name
from .insights import is_duel, people


def weapon_name(weapon: str) -> str:
    card = BY_ID.get(re.split(r"[:/]", weapon)[-1])
    name = item_name(weapon)
    return card["name"] if card else name[:1].upper() + name[1:]


def armory(games: Iterable[dict]) -> dict:
    who: dict[str, dict] = {}
    by: dict[str, Counter] = defaultdict(Counter)  # weapon, then killer
    duels, alone, bare, total = Counter(), Counter(), Counter(), Counter()
    matches = 0
    # Newest first, so a player goes by the name they have now
    for g in sorted(games, key=lambda g: -g["id"]):
        if not g.get("events"):
            continue
        matches += 1
        for p in people(g):
            who.setdefault(p["id"], p)
        for e in g["events"]:
            if e["type"] != "death":
                continue
            if not e["killer"]:
                alone[item_name(e["cause"])] += 1
            elif e["killer"] in who:
                total[e["killer"]] += 1
                if e["weapon"]:
                    by[e["weapon"]][e["killer"]] += 1
                    duels[e["weapon"]] += is_duel(g)
                else:
                    bare[item_name(e["cause"])] += 1
    weapons = []
    for weapon, users in by.items():
        top, kills = users.most_common(1)[0]
        weapons.append({"id": weapon, "name": weapon_name(weapon), "kills": users.total(), "duels": duels[weapon], "users": len(users), "top": who[top], "top_kills": kills})
    weapons.sort(key=lambda w: -w["kills"])
    players = []
    for player_id, player in who.items():
        if total[player_id]:
            own = [(w["name"], by[w["id"]][player_id]) for w in weapons if by[w["id"]][player_id]]
            players.append({"player": player, "kills": total[player_id], "weapons": sorted(own, key=lambda w: -w[1])})
    players.sort(key=lambda a: -a["kills"])
    return {
        "matches": matches, "kills": total.total(), "weapons": weapons, "players": players,
        "bare": bare.most_common(),  # finished by a fall, fire or magic, with no weapon on record
        "alone": alone.most_common(),  # deaths nobody else caused
    }
