import asyncio
from datetime import date

import aiohttp
from discord import Interaction, app_commands
from discord.app_commands import Choice
from discord.ext.commands import GroupCog

from src.base.config import config
from src.bot.bot import Bot
from src.bot.cogs.timezones import storage_to_tzinfo
from src.bot.views.ctf import BookView
from src.database.database import database
from src.utils.ctf.cards import CARD_TYPES, CARDS
from src.utils.ctf.fmt import esc, map_name, player_name
from src.utils.ctf.insights import headline
from src.utils.ctf.pages import BOARD, MAP_SORTS, META, Book, Pages
from src.utils.ctf.tree import Snapshot, StatsTree, StatsUnavailable
from src.utils.ctf.week import week_name, weeks
from src.utils.embeds import create_error_embed
from src.utils.logger import logger

SETTINGS = config.ctf
tree = StatsTree(SETTINGS["stats_url"])

SORT_BOARD = [Choice(name=c.name, value=k) for k, c in BOARD.items()]
SORT_MAPS = [Choice(name=name, value=k) for k, (name, _) in MAP_SORTS.items()]
SORT_META = [Choice(name=m[0], value=k) for k, m in META.items()]
TYPES = [Choice(name=name, value=k) for k, (name, _) in CARD_TYPES.items()]
COLLECTED_TYPES = [t for t in TYPES if t.value != "killstreak"]


class Refused(app_commands.AppCommandError):
    """Something the person asked for can't be shown. The message says why."""


def pages_of(stats: Snapshot) -> Pages:
    return Pages(stats, SETTINGS["site_url"], SETTINGS["stats_url"], SETTINGS["server_address"], SETTINGS["apply_url"])


# ━ Autocomplete ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


def matching(options: list[tuple[str, str]], current: str) -> list[Choice[str]]:
    """Up to 25 of (name, value), the ones that start with what was typed first."""
    wanted = current.strip().lower()
    found = [o for o in options if wanted in o[0].lower()]
    found.sort(key=lambda o: not o[0].lower().startswith(wanted))
    return [Choice(name=name[:100], value=value[:100]) for name, value in found[:25]]


async def player_autocomplete(ctx: Interaction, current: str) -> list[Choice[str]]:
    stats = tree.peek()
    return matching([(player_name(p), p["username"] or p["id"]) for p in stats.players], current) if stats else []


async def map_autocomplete(ctx: Interaction, current: str) -> list[Choice[str]]:
    stats = tree.peek()
    if not stats:
        return []
    ids = dict.fromkeys([m["id"] for m in stats.maps] + [g["map"] for g in stats.games if g["map"]])
    return matching([(map_name(m), m) for m in ids], current)


async def match_autocomplete(ctx: Interaction, current: str) -> list[Choice[int]]:
    stats = tree.peek()
    if not stats:
        return []
    wanted = current.strip().lower()
    named = ((g["id"], f"#{g['id']} {headline(g, stats.matches.get(g['id']))}, {g['red_score']}–{g['blue_score']}") for g in stats.games)
    return [Choice(name=name[:100], value=i) for i, name in named if wanted in name.lower()][:25]


async def week_autocomplete(ctx: Interaction, current: str) -> list[Choice[str]]:
    stats = tree.peek()
    return matching([(week_name(w), str(w)) for w in weeks(stats.matches.values())], current) if stats else []


async def card_autocomplete(ctx: Interaction, current: str) -> list[Choice[str]]:
    return matching([(c["name"], c["name"]) for c in CARDS], current)


class CTF(GroupCog, name="ctf", description="GrimCTF stats, ranks and matches"):
    """CTF cog"""

    def __init__(self, bot: Bot):
        self.bot = bot
        super().__init__()

    async def cog_load(self):
        tree.peek()  # so the first command and autocomplete don't have to wait

    async def cog_unload(self):
        await tree.close()

    async def cog_app_command_error(self, ctx: Interaction, error: app_commands.AppCommandError):
        cause = getattr(error, "original", error)
        if isinstance(cause, Refused):
            message = str(cause)
        elif isinstance(cause, StatsUnavailable):
            logger.warning(f"CTF stats: {cause}")
            message = "The CTF stats can't be reached right now. Try again in a minute."
        else:
            logger.error("Error when running a CTF command", exc_info=cause)
            message = "Something went wrong with that command."
        send = ctx.followup.send if ctx.response.is_done() else ctx.response.send_message
        await send(embed=create_error_embed(message), ephemeral=True)

    # ━ Helpers ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

    async def show(self, ctx: Interaction, stats: Snapshot, book: Book):
        await BookView(book, stats.manifest, ctx.user.id).show(ctx)

    async def own_player(self, ctx: Interaction, pages: Pages) -> dict | None:
        """The player this person said they are"""
        kept = await asyncio.to_thread(database.ctf_players.find_one, {"user_id": ctx.user.id})
        return pages.known.get(kept["player_id"]) if kept else None

    @staticmethod
    def named(pages: Pages, name: str, counted: bool = False) -> dict:
        """The player with this name. Nobody is swapped for someone else, so a name that isn't found is refused."""
        found, near = pages.find(name)
        if not found:
            close = f" Did you mean {', '.join(esc(player_name(p)) for p in near[:5])}?" if near else ""
            raise Refused(f"Nobody called {esc(name)} is on the leaderboard.{close}")
        if counted and not found["games_played"]:
            raise Refused(f"{esc(player_name(found))} hasn't finished a counted match yet.")
        return found

    @staticmethod
    def on_map(pages: Pages, wanted: str | None) -> str | None:
        if not wanted:
            return None
        ids = dict.fromkeys(pages.map_ids() + pages.played_maps())
        found = next((m for m in ids if wanted.strip().lower() in (m.lower(), map_name(m).lower())), None)
        if not found:
            raise Refused(f"There is no map called {esc(wanted)}.")
        return found

    # ━ Commands ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

    @app_commands.command(name="latest", description="The latest match, the top of the ladder, and when people play")
    async def latest(self, ctx: Interaction):
        await ctx.response.defer()
        stats = await tree.snapshot()
        user = await asyncio.to_thread(database.users.find_one, {"user_id": ctx.user.id})
        stored = (user or {}).get("timezone")
        book = pages_of(stats).latest(storage_to_tzinfo(stored), "your time zone") if stored else pages_of(stats).latest()
        await self.show(ctx, stats, book)

    @app_commands.command(name="player", description="A player's rank, form, matches, cards and rivals")
    @app_commands.describe(player="Leave empty for yourself, once you've used /ctf me")
    @app_commands.autocomplete(player=player_autocomplete)
    async def player(self, ctx: Interaction, player: str | None = None):
        await ctx.response.defer()
        stats = await tree.snapshot()
        pages = pages_of(stats)
        if player:
            found, near = pages.find(player)
            book = pages.player(found) if found else pages.near(player, near)
        else:
            found = await self.own_player(ctx, pages)
            if not found:
                raise Refused("Say which player, or use `/ctf me` to tell me which one you are.")
            book = pages.player(found)
        await self.show(ctx, stats, book)

    @app_commands.command(name="me", description="Say which player you are, so other commands can start with you")
    @app_commands.describe(player="Your Minecraft name. Leave empty to be forgotten")
    @app_commands.autocomplete(player=player_autocomplete)
    async def me(self, ctx: Interaction, player: str | None = None):
        await ctx.response.defer(ephemeral=True)
        who = {"user_id": ctx.user.id}
        if not player:
            await asyncio.to_thread(database.ctf_players.delete_one, who)
            await ctx.followup.send("Done, I no longer know which player you are.", ephemeral=True)
            return
        found = self.named(pages_of(await tree.snapshot()), player)
        # Names change, so the id is what is kept
        await asyncio.to_thread(database.ctf_players.update_one, who, {"$set": {"player_id": found["id"]}}, upsert=True)
        await ctx.followup.send(f"You're **{esc(player_name(found))}**. `/ctf player` and `/ctf compare` now start with you.", ephemeral=True)

    @app_commands.command(name="leaderboard", description="Every player's rank and all-time totals")
    @app_commands.describe(sort="What to rank by", per_game="Show counts per game", lowest_first="Turn the order round", include_unranked="Include players without a rank yet", find="Only names with this in them")
    @app_commands.choices(sort=SORT_BOARD)
    async def leaderboard(self, ctx: Interaction, sort: str = "points", per_game: bool = False, lowest_first: bool = False, include_unranked: bool = True, find: str = ""):
        await ctx.response.defer()
        stats = await tree.snapshot()
        await self.show(ctx, stats, pages_of(stats).leaderboard(sort, per_game, lowest_first, include_unranked, find))

    @app_commands.command(name="matches", description="Recent matches, newest first")
    @app_commands.describe(player="Only matches they were in", map="Only matches on this map", close="Only matches decided by one flag")
    @app_commands.autocomplete(player=player_autocomplete, map=map_autocomplete)
    async def matches(self, ctx: Interaction, player: str | None = None, map: str | None = None, close: bool = False):
        await ctx.response.defer()
        stats = await tree.snapshot()
        pages = pages_of(stats)
        who = self.named(pages, player) if player else None
        await self.show(ctx, stats, pages.matches(who, self.on_map(pages, map), close))

    @app_commands.command(name="match", description="One match: the result, players, cards and how it unfolded")
    @app_commands.describe(match="The match's number. Leave empty for the latest")
    @app_commands.autocomplete(match=match_autocomplete)
    async def match(self, ctx: Interaction, match: app_commands.Range[int, 1] | None = None):
        await ctx.response.defer()
        stats = await tree.snapshot_for(match) if match else await tree.snapshot()
        wanted = match or next(iter(stats.matches), None)
        if wanted is None:
            raise Refused("No matches have finished yet.")
        book = pages_of(stats).match(wanted)
        if not book:
            raise Refused(f"Match #{wanted} isn't listed. Only the latest {len(stats.games)} matches are, and new ones appear within about five minutes.")
        await self.show(ctx, stats, book)

    @app_commands.command(name="compare", description="Two players side by side, and how it went when they met")
    @app_commands.describe(first="Leave empty for yourself, or the top of the ladder", second="Leave empty for whoever the first has faced most")
    @app_commands.autocomplete(first=player_autocomplete, second=player_autocomplete)
    async def compare(self, ctx: Interaction, first: str | None = None, second: str | None = None):
        await ctx.response.defer()
        stats = await tree.snapshot()
        pages = pages_of(stats)
        b = self.named(pages, second, counted=True) if second else None
        if first:
            a = self.named(pages, first, counted=True)
        else:
            a = await self.own_player(ctx, pages)
            if not a or not a["games_played"] or a is b:
                a = pages.rival_of(b) if b else next(iter(pages.ladder()), None)
        if a and not b:
            b = pages.rival_of(a)
        if not a or not b:
            raise Refused("This needs two players who have finished a counted match.")
        if a is b:
            raise Refused("That is the same player twice.")
        await self.show(ctx, stats, pages.compare(a, b))

    @app_commands.command(name="duos", description="Who wins together, and who keeps meeting")
    async def duos(self, ctx: Interaction):
        await ctx.response.defer()
        stats = await tree.snapshot()
        await self.show(ctx, stats, pages_of(stats).duos())

    @app_commands.command(name="records", description="The most anyone has done in one match")
    async def records(self, ctx: Interaction):
        await ctx.response.defer()
        stats = await tree.snapshot()
        await self.show(ctx, stats, pages_of(stats).records())

    @app_commands.command(name="weekly", description="A week on the server: who won most, and the match of the week")
    @app_commands.describe(week="Any date in the week, like 2026-12-21. Leave empty for the latest")
    @app_commands.autocomplete(week=week_autocomplete)
    async def weekly(self, ctx: Interaction, week: str | None = None):
        await ctx.response.defer()
        try:
            wanted = date.fromisoformat(week.strip()) if week else None
        except ValueError:
            raise Refused("That isn't a date I can read. Write it like 2026-12-21.")
        stats = await tree.snapshot()
        await self.show(ctx, stats, await asyncio.to_thread(pages_of(stats).weekly, wanted))

    @app_commands.command(name="weapons", description="What people kill with")
    async def weapons(self, ctx: Interaction):
        await ctx.response.defer()
        stats = await tree.snapshot()
        await self.show(ctx, stats, await asyncio.to_thread(pages_of(stats).weapons))

    @app_commands.command(name="maps", description="How often each map is picked, and how it plays")
    @app_commands.describe(sort="Which maps come first", map="Go straight to one map")
    @app_commands.choices(sort=SORT_MAPS)
    @app_commands.autocomplete(map=map_autocomplete)
    async def maps(self, ctx: Interaction, sort: str = "played", map: str | None = None):
        await ctx.response.defer()
        stats = await tree.snapshot()
        pages = pages_of(stats)
        chosen = self.on_map(pages, map)
        if chosen and chosen not in pages.map_ids():
            raise Refused(f"{esc(map_name(chosen))} can't be played any more. Its matches are in `/ctf matches`.")
        await self.show(ctx, stats, pages.maps(sort, chosen))

    @app_commands.command(name="cards", description="What every card does and costs")
    @app_commands.describe(find="Words in a card's name or text", type="Only this type", cheapest_first="Sort by price")
    @app_commands.choices(type=TYPES)
    @app_commands.autocomplete(find=card_autocomplete)
    async def cards(self, ctx: Interaction, find: str = "", type: str | None = None, cheapest_first: bool = False):
        await ctx.response.defer()
        stats = await tree.snapshot()
        await self.show(ctx, stats, pages_of(stats).cards(find, type, cheapest_first))

    @app_commands.command(name="meta", description="Which cards people bring, and how matches are won")
    @app_commands.describe(duels="1v1s in place of team matches", map="Only matches on this map", presets="Count presets too", type="Only this type of card", sort="What to rank cards by", lowest_first="Turn the order round", find="Only cards with this in their name")
    @app_commands.choices(type=COLLECTED_TYPES, sort=SORT_META)
    @app_commands.autocomplete(map=map_autocomplete, find=card_autocomplete)
    async def meta(self, ctx: Interaction, duels: bool = False, map: str | None = None, presets: bool = False, type: str | None = None, sort: str = "brought", lowest_first: bool = False, find: str = ""):
        await ctx.response.defer()
        stats = await tree.snapshot()
        pages = pages_of(stats)
        await self.show(ctx, stats, pages.meta(duels, self.on_map(pages, map), presets, type, sort, lowest_first, find))

    @app_commands.command(name="info", description="How to join, how ranks and cards work, and the resource pack")
    async def info(self, ctx: Interaction):
        await ctx.response.defer()
        stats = await tree.snapshot()
        try:
            sha1 = (await tree.text(f"{SETTINGS['site_url']}/resource-pack.sha1")).strip()
        except (aiohttp.ClientError, TimeoutError):
            sha1 = None
        await self.show(ctx, stats, pages_of(stats).info(sha1))


async def setup(bot: Bot):
    await bot.add_cog(CTF(bot))
