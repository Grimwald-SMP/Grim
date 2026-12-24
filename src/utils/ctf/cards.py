"""The game's cards. Mirrors cards.ts.

assets/ctf/cards.json and cards.png are copies of the website's src/data/cards.json and public/art/cards.png,
which its scripts/cards.py makes from the plugin's code. Copy both again when cards change.
"""
import json
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[3] / "assets" / "ctf"
DATA = json.loads((ASSETS / "cards.json").read_text(encoding="utf-8"))

CARD_TYPES = {
    "melee": ("Melee", "Blades, axes, spears and shields."),
    "ranged": ("Ranged", "Bows, crossbows and anything you can throw."),
    "consumable": ("Consumable", "Potions, food and the odd bomb."),
    "legendary": ("Legendary", "One per player, and no two teammates can bring the same one."),
    "killstreak": ("Killstreak", "Earned during a match for kills in a row, and lost when you die. They can't be bought or collected."),
}
CARDS: list[dict] = DATA["cards"]
BY_ID = {c["id"]: c for c in CARDS}
PRESETS: list[dict] = DATA["hands"]
COLLECTIBLE = [c["id"] for c in CARDS if c["type"] != "killstreak"]
# Kills in a row that earn each killstreak card, from the plugin's Killstreak.java
STREAKS = {"ping": 5, "resistant": 10, "wrath": 15}


def card_name(card_id: str) -> str:
    """Its name, or for a card added to the game since the list was made, one worked out from its id."""
    card = BY_ID.get(card_id)
    return card["name"] if card else " ".join(w[:1].upper() + w[1:] for w in card_id.split("_"))


def cost(card: dict) -> str:
    if card["type"] == "killstreak":
        return f"{STREAKS[card['id']]} kills in a row"
    return f"{card['price']} {'flag' if card['type'] == 'legendary' else 'skull'} points"


def preset_name(preset: int | None) -> str | None:
    return PRESETS[preset - 1]["name"] if preset and preset <= len(PRESETS) else None
