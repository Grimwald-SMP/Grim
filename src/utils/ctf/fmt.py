"""How things are written out. Mirrors format.ts."""
import math
import re
from decimal import ROUND_HALF_UP, Decimal

from discord.utils import escape_markdown as esc

DASH = "–"
# Fewest tries before a rate is written as a percentage. Below it, only the count.
MIN_RATE = 10


def half_up(x: float) -> int:
    """Rounds like the site does: Python's round() takes 0.5 to the even side."""
    return math.floor(x + 0.5)


def percent(x: float) -> str:
    return f"{half_up(x * 100)}%"


def fixed(x: float, digits: int = 2) -> str:
    return str(Decimal(x).quantize(Decimal(1).scaleb(-digits), ROUND_HALF_UP))


def count(n: float | None) -> str:
    """A whole number, or a dash when it was never recorded."""
    return DASH if n is None else f"{n:,}"


def plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n:,} {one if n == 1 else many or one + 's'}"


def times(n: int) -> str:
    return "once" if n == 1 else f"{n:,} times"


def rate(won: int, of: int) -> str:
    return f"{percent(won / of)}, {won:,} of {of:,}" if of >= MIN_RATE else f"{won:,} of {of:,}"


def player_name(p: dict) -> str:
    return p["username"] or "Unknown player"


def map_name(map_id: str | None) -> str:
    """legacy_1 becomes Legacy 1"""
    if not map_id:
        return "an unknown map"
    return " ".join(w[0].upper() + w[1:] for w in re.split(r"[_-]+", map_id) if w)


def ordinal(n: int) -> str:
    tail = "th" if 10 < n % 100 < 14 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{tail}"


def clock(seconds: float) -> str:
    seconds = half_up(seconds)
    return f"{seconds // 60}:{seconds % 60:02d}"


def item_name(key: str) -> str:
    """minecraft:iron_sword becomes iron sword. The game makes its knives out of flint."""
    return "knife" if key == "minecraft:flint" else re.split(r"[:/]", key)[-1].replace("_", " ")


def side_name(team: str) -> str:
    return "Red" if team == "red" else "Blue"


def listed(words: list[str]) -> str:
    if len(words) < 3:
        return " and ".join(words)
    return f"{', '.join(words[:-1])}, and {words[-1]}"
