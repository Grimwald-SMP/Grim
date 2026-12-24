"""Ranks and achievements. Mirrors rank.ts (the plugin's Rank.java) and achievements.ts (its Achievements.java)."""
from dataclasses import dataclass

PLACEMENT_GAMES = 10
DIVISIONS = 3
DIVISION_POINTS = 100
TIER_POINTS = DIVISIONS * DIVISION_POINTS
TIERS = [
    ("Copper", 0xE77C56),
    ("Iron", 0xD8D8D8),
    ("Gold", 0xFDD94B),
    ("Diamond", 0x4AEDD9),
    ("Netherite", 0x9D8A8E),
]
TOP = len(TIERS) - 1
STEPS = TOP * DIVISIONS + 1


@dataclass
class Rank:
    label: str
    color: int
    progress: str  # 47/100, +230 or 4/10 placement games
    percent: float
    step: int | None  # which rung of the ladder, or None while unranked
    next: str | None

    @property
    def short(self) -> str:
        return self.progress if self.step is None else self.label


def step_name(step: int) -> str:
    if step == STEPS - 1:
        return TIERS[TOP][0]
    return f"{TIERS[step // DIVISIONS][0]} {'I' * (step % DIVISIONS + 1)}"


def rank_of(p: dict) -> Rank:
    points, rated = p["points"], p["rated_games"]
    if points is None or rated < PLACEMENT_GAMES:
        done = min(rated, PLACEMENT_GAMES)
        return Rank("Unranked", 0xAAAAAA, f"{done}/{PLACEMENT_GAMES} placement games", done / PLACEMENT_GAMES * 100, None, None)
    index = min(TOP, points // TIER_POINTS)
    color = TIERS[index][1]
    if index == TOP:
        return Rank(TIERS[TOP][0], color, f"+{points - TOP * TIER_POINTS}", 100, STEPS - 1, None)
    into = points % DIVISION_POINTS
    step = index * DIVISIONS + points % TIER_POINTS // DIVISION_POINTS
    return Rank(step_name(step), color, f"{into}/{DIVISION_POINTS}", into, step, step_name(step + 1))


# The achievements that count something the leaderboard carries
TRACKS = [
    ("game", "games_played", [(1, "First Match"), (10, "Regular"), (50, "Veteran"), (100, "Dedicated"), (500, "Lifer")]),
    ("win", "games_won", [(1, "First Victory"), (10, "Winner"), (50, "Champion"), (100, "Hero"), (250, "Unbeatable")]),
    ("kill", "kills", [(10, "Fighter"), (50, "Slayer"), (100, "Hunter"), (500, "Executioner"), (1000, "Reaper")]),
    ("capture", "points_scored", [(1, "On the Board"), (10, "Flag Runner"), (50, "Capture Artist"), (100, "Flag Legend")]),
    ("steal", "flags_stolen", [(1, "First Theft"), (25, "Thief"), (100, "Expert Thief"), (500, "Grand Larcenist"), (1000, "Kleptomaniac")]),
    ("return", "flags_returned", [(1, "Defender"), (25, "Guardian"), (100, "Bulwark"), (500, "Gatekeeper"), (1000, "Immovable")]),
]


def achievements(p: dict) -> dict:
    """The next goal on each track, closest first, and how many are done."""
    ahead = []
    for unit, field, goals in TRACKS:
        goal = next((g for g in goals if p[field] < g[0]), None)
        if goal:
            ahead.append({"name": goal[1], "goal": goal[0], "unit": unit, "have": p[field]})
    return {
        "next": sorted(ahead, key=lambda a: -a["have"] / a["goal"]),
        "earned": sum(p[field] >= to for _, field, goals in TRACKS for to, _ in goals),
        "total": sum(len(goals) for _, _, goals in TRACKS),
    }
