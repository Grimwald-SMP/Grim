"""What each command shows: the pages of the GrimCTF website, as embeds."""
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timezone, tzinfo
from typing import Callable
from urllib.parse import urlencode

from discord import Embed

from . import charts
from .cards import BY_ID, CARD_TYPES, CARDS, COLLECTIBLE, PRESETS, card_name, cost, preset_name
from .fmt import DASH, MIN_RATE, clock, count, esc, fixed, half_up, item_name, listed, map_name, percent, player_name, plural, rate, side_name, times
from .insights import (
    MEASURES, MIN_GAMES, MIN_MATCHES, Appearance, average, bests, comparable, describe, duelists, habits, headline,
    history, is_duel, kill_ratio, loadouts, map_figures, meetings, sizes, splits, standouts, story, team_total, win_rate, winners_lead,
)
from .meta import ENDINGS, MIN_HANDS, MIN_PLAYERS, card_figures, flow, hands, of_kind, pairs, unbrought
from .pairs import MIN_TOGETHER, duos, rivalries
from .rank import DIVISION_POINTS, DIVISIONS, PLACEMENT_GAMES, STEPS, TIER_POINTS, TIERS, TOP, achievements, rank_of, step_name
from .records import match_records, player_records, split, standing
from .timeline import Stretch, decider, swing, timeline
from .tree import Snapshot
from .weapons import armory
from .week import recap, week_name, week_of, weeks

FLAGS = {"red": "🟥", "blue": "🟦"}
RESULTS = {"won": "Won", "lost": "Lost", "drew": "Drew"}
COLORS = {"red": 0xE5484D, "blue": 0x3B82F6, "draw": 0xB86CC0}
LINES = 10
# Discord's limit is 4096. Every line is far shorter than what is left.
ROOM = 3800
# Every pair on a busy server runs into the hundreds, and nobody reads that far
MOST_PAIRS = 24


@dataclass
class Page:
    embed: Embed
    picture: Callable[[], bytes | None] | None = None
    # The page its chapter opens on
    first: bool = False


@dataclass
class Chapter:
    name: str
    build: Callable[[], list[Page]]


@dataclass
class Book:
    """Everything one command can show"""

    url: str
    chapters: list[Chapter]


# ━ Leaderboard columns ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


@dataclass
class Column:
    name: str
    of: Callable[[dict], float | None]
    say: Callable[[float], str] = count
    counted: bool = False


def _enough(of):
    """A rate over a handful of games would sit above the regulars, so nobody gets one before the minimum."""
    return lambda p: of(p) if p["games_played"] >= MIN_GAMES else None


BOARD = {
    "points": Column("Points", lambda p: None if rank_of(p).step is None else p["points"]),
    "games": Column("Games", lambda p: p["games_played"]),
    "wins": Column("Win rate", _enough(win_rate), percent),
    "kd": Column("K/D", _enough(kill_ratio), fixed),
    "kills": Column("Kills", lambda p: p["kills"], counted=True),
    "captures": Column("Captures", lambda p: p["points_scored"], counted=True),
    "steals": Column("Steals", lambda p: p["flags_stolen"], counted=True),
    "returns": Column("Returns", lambda p: p["flags_returned"], counted=True),
}
MAP_SORTS = {
    "played": ("Most picked", "played"),
    "flags": ("Most flags a match", "flags"),
    "kills": ("Most kills a match", "kills"),
    "steals": ("Best steal success", "success"),
    "length": ("Longest", "seconds"),
}


def signed(x: float) -> str:
    n = half_up(x * 100)
    return f"+{n}" if n > 0 else f"−{-n}" if n < 0 else "0"


META = {
    "brought": ("Brought", "share", percent, "The share of loadouts with this card in them."),
    "hands": ("Loadouts", "taken", count, "How many loadouts that is."),
    "players": ("Players", "players", count, "How many different people brought it."),
    "owners": ("Owners", "owners", count, "How many people have one left now. A card is used up when it's brought, so this can be lower than Players."),
    "used": ("Used", "used", percent, "For cards you activate yourself, how often people did. A dash means the card works on its own from the start."),
    "lift": ("Extra wins", "lift", signed, "How many more matches in every 100 the same players win with the card than without it. The range is where it's likely to be. If that includes 0, the card may not help at all. Presets never count here."),
}
FORM = [
    ("Kills", "kills"), ("Deaths", "deaths"), ("Captures", "flags_scored"), ("Steals", "flags_stolen"),
    ("Returns", "flags_returned"), ("Blocks carried", "flag_distance"),
]


# ━ Small pieces ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


def stamp(at: str | None, style: str = "f") -> str:
    """A time Discord shows in each reader's own time zone"""
    return f"<t:{int(datetime.fromisoformat(at).timestamp())}:{style}>" if at else "Date not recorded"


def rate_line(name: str, won: int, of: int) -> str:
    if not of:
        return f"**{name}**\n`{charts.bar(0)}` None yet"
    return f"**{name}**\n`{charts.bar(won / of)}` {rate(won, of)}"


def upper(text: str) -> str:
    return text[:1].upper() + text[1:]


def paged(title: str, about: str, lines: list[str], empty: str = "Nothing here yet.", size: int = LINES, start: int = 0, joiner: str = "\n") -> list[Page]:
    """A list cut into pages, with the same words above each. Numbers in it are the caller's."""
    chunks, now = [], []
    for line in lines:
        if now and (len(now) == size or len(about) + sum(len(x) + 2 for x in now) + len(line) > ROOM):
            chunks.append(now)
            now = []
        now.append(line)
    chunks.append(now)
    pages = []
    for chunk in chunks:
        body = joiner.join(chunk) if chunk else empty
        pages.append(Page(Embed(title=title, description=f"{about}\n\n{body}" if about else body)))
    pages[min(start // size, len(pages) - 1)].first = True
    return pages


class Pages:
    """The books that can be made from one build of the stats"""

    def __init__(self, stats: Snapshot, site: str, base: str, address: str = "", apply: str = ""):
        self.stats = stats
        self.site = site.rstrip("/")
        self.base = base.rstrip("/")
        self.address = address
        self.apply = apply
        self.players = [p for p in stats.players if p["games_played"] > 0]
        self.known = {p["id"]: p for p in stats.players}
        self.docs = list(stats.matches.values())
        self.window = f"the last {plural(len(stats.games), 'match', 'matches')}"

    # ━ Links and pictures ━━━━━━━━━━━━━━━━━━━━━━━━━━━

    def share(self, path: str) -> str:
        """The picture the site makes for a page's link. Its address changes with the stats, since Discord keeps pictures."""
        return f"{self.site}{path}{'&' if '?' in path else '?'}v={self.stats.manifest['build']}"

    def who(self, p: dict) -> str:
        name = esc(player_name(p))
        return f"[{name}]({self.site}/players/{p['id']})" if p["id"] in self.known else name

    def to_match(self, g: dict) -> str:
        return f"[#{g['id']}]({self.site}/matches/{g['id']})"

    def preview(self, map_id: str | None) -> str | None:
        at = next((m["preview"] for m in self.stats.maps if m["id"] == map_id), None)
        return f"{self.base}/{at['path']}" if at else None

    def compare_path(self, a: dict, b: dict, picture: bool = False) -> str:
        return f"/compare{'/share.png' if picture else ''}?{urlencode({'a': a['username'] or a['id'], 'b': b['username'] or b['id']})}"

    def match_line(self, game: dict, as_: Appearance | None = None) -> str:
        """One match in a list. Given `as_`, it is told from that player's side."""
        match = self.stats.matches.get(game["id"])
        duel = duelists(match)
        size = "1v1" if duel else sizes(match) if match else plural(game["player_count"], "player")
        score = f"{FLAGS['red']} **{game['red_score']}–{game['blue_score']}** {FLAGS['blue']}"
        if as_:
            against = f" against {esc(player_name(as_.foes[0]))}" if duel and as_.foes else f", on {as_.team}"
            told = f"{RESULTS[as_.result]}{against}. {plural(as_.stats['kills'], 'kill')}, {plural(as_.stats['flags_scored'], 'capture')}"
        elif duel:
            told = f"{esc(duel[0])} on red, {esc(duel[1])} on blue"
        else:
            told = "Draw" if game["winner"] == "draw" else f"{side_name(game['winner'])} by {abs(game['red_score'] - game['blue_score'])}"
        return f"{score} **{esc(map_name(game['map']))}** {self.to_match(game)}, {size}, {stamp(game['created_at'], 'R')}\n-# {told}"

    # ━ Finding things ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

    def find(self, name: str) -> tuple[dict | None, list[dict]]:
        """The player a name or id stands for, and everyone whose name comes close."""
        wanted = name.strip().lower()
        near = [p for p in self.stats.players if wanted and wanted in player_name(p).lower()]
        exact = next((p for p in self.stats.players if wanted in (p["id"], (p["username"] or "").lower()) and wanted), None)
        return exact or (near[0] if len(near) == 1 else None), near

    def rival_of(self, p: dict) -> dict | None:
        """Whoever they have faced most, else the top of the ladder."""
        met = Counter(f["id"] for a in history(self.stats.games, self.stats.matches, p["id"]) for f in a.foes)
        others = [x for x in self.players if x["id"] != p["id"]]
        faced = [x for x in others if met[x["id"]]]
        return max(faced, key=lambda x: met[x["id"]]) if faced else next(iter(self.ladder(others)), None)

    def ladder(self, players: list[dict] | None = None) -> list[dict]:
        """Highest rank first, with the unranked at the end."""
        return sorted(self.players if players is None else players, key=lambda p: -1 if rank_of(p).step is None else p["points"], reverse=True)

    # ━ Home ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

    def latest(self, zone: tzinfo | None = None, zone_name: str = "UTC") -> Book:
        return Book(self.site, [
            Chapter("Latest matches", self._home),
            Chapter("What winners lead in", self._leads),
            Chapter("When people play", lambda: self._heat(zone, zone_name)),
        ])

    def _home(self) -> list[Page]:
        games, matches = self.stats.games, self.stats.matches
        if not games:
            return [Page(Embed(title="GrimCTF", description="No matches have finished yet."))]
        last = games[0]
        full = matches.get(last["id"])
        embed = Embed(title=esc(headline(last, full)), url=f"{self.site}/matches/{last['id']}", color=COLORS[last["winner"]])
        about = [f"**Latest match**, ended {stamp(self.stats.manifest['last_match_ended'], 'R')}{f', {sizes(full)}' if full else ''}"]
        if full and (said := story(full)):
            about.append(esc(said))
        by_week = weeks(self.docs)
        if by_week:
            week, played = next(iter(by_week.items()))
            leader = recap(played)["people"][:1]
            name = "This week" if week == week_of(self.stats.manifest["generated_at"]) else week_name(week)
            most = f", and {esc(player_name(leader[0]['player']))} has the most wins with {leader[0]['won']}" if leader and leader[0]["won"] else ""
            about.append(f"[{name}]({self.site}/weekly): {plural(len(played), 'match', 'matches')}{most}.")
        embed.description = "\n".join(about)
        embed.set_image(url=self.share(f"/matches/{last['id']}/share.png"))
        if games[1:]:
            # A field holds 1024 characters, and each match takes under 250
            embed.add_field(name="Before that", value="\n".join(self.match_line(g) for g in games[1:5]), inline=False)
        top = [p for p in self.ladder() if rank_of(p).step is not None][:6]
        rows = [f"`{i}` **{esc(player_name(p))}**, {rank_of(p).label}, {p['points']:,}" for i, p in enumerate(top, 1)]
        embed.add_field(name="Top of the ladder", value="\n".join(rows) or "Nobody has a rank yet. It takes ten rated games.", inline=False)
        more = []
        record = next((r for r in standing(self.docs)[0] if r["name"] == "Most kills"), None)
        if record:
            more.append(f"[Server records]({self.site}/records): {esc(player_name(record['by']))} has the most kills in a match, with {record['value']}.")
        met = rivalries(self.docs)
        if met:
            more.append(f"[Duos and rivalries]({self.site}/duos): {' and '.join(esc(player_name(p)) for p in met[0]['who'])} have met {times(met[0]['met'])}.")
        if more:
            embed.add_field(name="Also", value="\n".join(more), inline=False)
        return [Page(embed)]

    def _leads(self) -> list[Page]:
        leads, waiting = winners_lead(self.docs)
        lines = [rate_line(lead["name"], lead["won"], lead["matches"]) for lead in leads] or [f"This needs {MIN_MATCHES} team matches with a winner."]
        if leads and waiting:
            lines.append("-# Too few matches yet: " + ", ".join(f"{w['name'].lower()} ({w['matches']} of {MIN_MATCHES})" for w in waiting) + ".")
        about = "How often the team that led in each stat won the match. Half would mean it makes no difference."
        return [Page(Embed(title="What winners lead in", description="\n".join([about, "", *lines])))]

    def _heat(self, zone: tzinfo | None, zone_name: str) -> list[Page]:
        starts = [datetime.fromisoformat(g["created_at"]).astimezone(zone or timezone.utc) for g in self.stats.games if g["created_at"]]
        grid = [[0] * 12 for _ in range(7)]
        for at in starts:
            grid[at.weekday()][at.hour // 2] += 1
        names = ["Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays", "Saturdays", "Sundays"]
        most = max(1, *(n for row in grid for n in row))
        peaks = [f"{names[i]} from {charts.hour(j * 2)}" for i, row in enumerate(grid) for j, n in enumerate(row) if n == most]
        # Six weeks with a match in them before a busiest time is a habit and not one good evening
        busy = len({at.date().toordinal() - at.weekday() for at in starts}) >= 6 and len(peaks) <= 2
        about = f"Start times of the last {plural(len(starts), 'match', 'matches')}, in {zone_name}. {f'Busiest: {listed(peaks)}.' if busy else 'No clear busiest time yet.'}"
        if zone is None:
            about += "\n-# Set yours with `/timezone set` to see this in your own time."
        return [Page(Embed(title="When people play", description=about), lambda: charts.when_played(grid))]

    # ━ Leaderboard ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

    def leaderboard(self, sort: str = "points", per_game: bool = False, lowest: bool = False, unranked: bool = True, find: str = "") -> Book:
        query = {"sort": sort, **({"order": "lowest"} if lowest else {}), **({"per": "game"} if per_game else {}), **({} if unranked else {"unranked": "no"}), **({"find": find} if find else {})}
        return Book(f"{self.site}/leaderboard?{urlencode(query)}", [
            Chapter("Leaderboard", lambda: self._board(sort, per_game, lowest, unranked, find)),
            Chapter("Where everyone sits", self._sits),
            Chapter("How ranks work", self._ranks),
        ])

    def _board(self, sort, per_game, lowest, unranked, find) -> list[Page]:
        column = BOARD[sort]
        each = per_game and column.counted

        def value(p):
            n = column.of(p)
            if each:
                return n / p["games_played"] if p["games_played"] >= MIN_GAMES else None
            return n

        def order(p):
            n = value(p)
            # Whoever has no number for this goes last whichever way it is sorted, without a place
            return (n is None, 0 if n is None else n if lowest else -n, -p["games_played"])

        rows = sorted((p for p in self.players if unranked or rank_of(p).step is not None), key=order)
        values = [n for p in rows if (n := value(p)) is not None]
        found = [p for p in rows if find.strip().lower() in player_name(p).lower()]
        lines = []
        for p in found:
            n = value(p)
            place = DASH if n is None else sum(x > n for x in values) + 1
            said = DASH if n is None else fixed(n, 1) if each else column.say(n)
            lines.append(f"`{place:>2}` **{self.who(p)}**, **{said}**\n-# {rank_of(p).short}, {plural(p['games_played'], 'game')}, {plural(p['games_won'], 'win')}, K/D {fixed(kill_ratio(p)) if p['games_played'] >= MIN_GAMES else DASH}")
        many = plural(len(rows), "player") if len(found) == len(rows) else f"{len(found)} of {plural(len(rows), 'player')}"
        about = f"All-time stats from every match that counts. {many}, by {'lowest ' if lowest else ''}{column.name.lower() if column.name != 'K/D' else column.name}{' a game' if each else ''}."
        if len(values) < len(rows):
            about += f"\n-# A dash means too few games. Ranks and rates need {MIN_GAMES}."
        return paged("Leaderboard", about, lines, "No player by that name." if find else "Nobody has finished a counted match yet.")

    def _sits(self) -> list[Page]:
        ranked = [p for p in self.ladder() if rank_of(p).step is not None]
        lines = []
        for step in reversed(range(STEPS)):
            here = [p for p in ranked if rank_of(p).step == step]
            if here:
                lines.append(f"**{step_name(step)}**\n{', '.join(f'{esc(player_name(p))} ({p["points"]:,})' for p in here)}")
        return paged("Where everyone sits", f"{plural(len(ranked), 'ranked player')}, highest first.", lines, "Nobody has a rank yet.", size=STEPS)

    def _ranks(self) -> list[Page]:
        tiers = [f"**{name}**: {f'{i * TIER_POINTS:,} to {(i + 1) * TIER_POINTS - 1:,}' if i < TOP else f'{i * TIER_POINTS:,} and up'}" for i, (name, _) in enumerate(TIERS)]
        return [Page(Embed(title="How ranks and counting work", description="\n\n".join([
            "Your points come from your rating, which changes after every rated match. Beating a stronger team earns more, and losing to a weaker one costs more.",
            f"You get a rank after {PLACEMENT_GAMES} rated games. Copper, Iron, Gold and Diamond each have {DIVISIONS} divisions of {DIVISION_POINTS} points, going up from I to III.",
            "\n".join(tiers),
            "A match counts if at least two people played it to a result. For it to count for you, you also have to stay to the end and either deal damage or steal, score or return a flag.",
        ])))]

    # ━ Players ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

    def near(self, name: str, close: list[dict]) -> Book:
        """The names that come close to a search"""
        about = f"{plural(len(close), 'player')} with “{esc(name)}” in their name." if close else f"Nobody called “{esc(name)}” is on the leaderboard. Players appear there after their first match that counts."
        lines = [f"**{self.who(p)}**, {rank_of(p).short}" for p in close]
        return Book(f"{self.site}/players?{urlencode({'name': name})}", [Chapter("Players", lambda: paged("Find a player", about, lines, "Try `/ctf leaderboard` to see everyone."))])

    def player(self, p: dict) -> Book:
        mine = history(self.stats.games, self.stats.matches, p["id"])
        pool = comparable(self.players)
        chapters = [Chapter("Profile", lambda: self._profile(p, pool, mine))]
        if p["games_played"] >= MIN_GAMES and len(pool) > 1:
            chapters.append(Chapter("Against everyone else", lambda: self._against(p, pool)))
        if mine:
            chapters += [Chapter("Recent form", lambda: self._form(p, mine)), Chapter("Matches", lambda: self._their_matches(p, mine))]
        if loadouts(mine):
            chapters.append(Chapter("Cards", lambda: self._cards_of(p, mine)))
        chapters.append(Chapter("How they play", lambda: self._habits(p, pool, mine)))
        if mine:
            chapters += [Chapter("Wins with and against", lambda: self._others(p, mine)), Chapter("Teams, maps and bests", lambda: self._bests(p, mine))]
        return Book(f"{self.site}/players/{p['id']}", chapters)

    def _titled(self, p: dict, what: str = "", about: str = "") -> Embed:
        """An embed about a player, in the color of their rank"""
        name = esc(player_name(p))
        return Embed(title=f"{name}: {what}" if what else name, url=f"{self.site}/players/{p['id']}", description=about, color=rank_of(p).color)

    def _profile(self, p, pool, mine) -> list[Page]:
        rank = rank_of(p)
        embed = self._titled(p, about=describe(pool, p))
        held = [r for r in standing(self.docs)[0] if r["by"]["id"] == p["id"]]
        if held:
            embed.description += f"\n🏆 Holds [{plural(len(held), 'server record')}]({self.site}/records): {', '.join(r['name'].lower() for r in held)}."
        progress = rank.progress if rank.step is None else f"{p['points']:,} points" + (f", {100 - p['points'] % 100} to {rank.next}" if rank.next else "")
        embed.add_field(name=rank.label, value=f"`{charts.bar(rank.percent / 100)}`\n{progress}", inline=False)
        rated = p["games_played"] >= MIN_GAMES
        for name, value in [
            ("Games", count(p["games_played"])),
            ("Wins", f"{count(p['games_won'])}{f' ({percent(win_rate(p))})' if rated else ''}"),
            ("K/D", fixed(kill_ratio(p)) if rated else DASH),
            ("Kills", count(p["kills"])), ("Deaths", count(p["deaths"])), ("Captures", count(p["points_scored"])),
            ("Steals", count(p["flags_stolen"])), ("Returns", count(p["flags_returned"])),
            ("Last played", stamp(mine[0].game["created_at"], "R") if mine else f"Not in {self.window}"),
        ]:
            embed.add_field(name=name, value=value)
        embed.set_image(url=self.share(f"/players/{p['id']}/share.png"))
        return [Page(embed)]

    def _against(self, p, pool) -> list[Page]:
        about = f"Compared with players who have at least {MIN_GAMES} games. On the chart, the outer edge is the best on the server and the middle is zero. Below it, a brighter patch means more players, and the white marker is {esc(player_name(p))}."
        embed = self._titled(p, "against everyone else", about)
        return [Page(embed, lambda: charts.against_everyone(pool, p, player_name(p)))]

    def _form(self, p, mine) -> list[Page]:
        shown = mine[:20][::-1]
        pages = []
        for name, field in FORM:
            values = [a.stats[field] for a in shown]
            known = [n for n in values if n is not None]
            if known:
                mean = average(known)
                about = f"{count(half_up(mean)) if mean >= 100 else fixed(mean, 1)} a match on average over their last {plural(len(shown), 'match', 'matches')}"
                about += f", counting the {len(known)} where it was recorded." if len(known) < len(shown) else "."
            else:
                about = "Not recorded in these matches."
            embed = self._titled(p, f"recent form, {name.lower()}", f"{about}\n-# Newest on the right. The other pages have the other counts.")
            pages.append(Page(embed, lambda values=values: charts.form([(a.result, a.team, n) for a, n in zip(shown, values)])))
        return pages

    def _their_matches(self, p, mine) -> list[Page]:
        results = Counter(a.result for a in mine)
        about = f"{plural(len(mine), 'match', 'matches')} from {self.window}: won {results['won']}, lost {results['lost']}, drew {results['drew']}."
        return paged(f"{esc(player_name(p))}: matches", about, [self.match_line(a.game, a) for a in mine], size=8)

    def _cards_of(self, p, mine) -> list[Page]:
        hand = loadouts(mine)
        last: Appearance = hand["last"]
        cards = last.stats["cards"]
        embed = self._titled(p, "cards")
        embed.add_field(name="Most common cards", value=f"-# From {plural(hand['matches'], 'recent match', 'recent matches')}\n" + "\n".join(rate_line(card_name(c), n, hand["matches"]) for c, n in hand["most"][:5]), inline=False)
        preset = preset_name(cards[0]["preset"])
        lines = [
            f"{f'The {preset} preset, in match' if preset else 'Match'} {self.to_match(last.game)} on {esc(map_name(last.game['map']))}, {stamp(last.game['ended_at'], 'R')}.",
            ", ".join(card_name(c["id"]) for c in cards),
        ]
        idle = [card_name(c["id"]) for c in cards if not c["played_at"]]
        if idle:
            lines.append(f"-# Never used: {', '.join(idle)}.")
        embed.add_field(name="Last loadout", value="\n".join(lines), inline=False)
        return [Page(embed, lambda: charts.card_art([[c["id"] for c in cards]]))]

    def _habits(self, p, pool, mine) -> list[Page]:
        embed = self._titled(p, "how they play")
        ways = habits(pool, p, mine, self.stats.matches)
        embed.description = "\n".join(f"**{h['name']}**\n`{charts.bar(h['share'])}` {percent(h['share'])}\n-# {h['about']}. {h['mark']}" for h in ways) or "This needs 10 steals or 10 team matches."
        if ways:
            embed.description += f"\n\n-# Steals cover every game they've played. Team shares cover {self.window}, without 1v1s."
        done = achievements(p)
        ahead = [f"**{a['name']}**, {plural(a['goal'], a['unit'])}\n`{charts.bar(a['have'] / a['goal'])}` {a['have']:,} / {a['goal']:,}" for a in done["next"][:4]]
        embed.add_field(name="Closest achievements", value=f"-# {done['earned']} of {done['total']} earned, counting only those for games, wins, kills and flags\n" + "\n".join(ahead), inline=False)
        return [Page(embed)]

    def _others(self, p, mine) -> list[Page]:
        usual = rate(sum(a.result == "won" for a in mine), len(mine))
        seen = {x["id"]: x for a in reversed(mine) for x in a.mates + a.foes} | self.known
        found = []
        for name, about, of in [
            ("wins with", "Teammates from five or more matches", lambda a: a.mates),
            ("wins against", "Opponents from five or more matches, including 1v1s", lambda a: a.foes),
        ]:
            rows = splits(mine, lambda a: [x["id"] for x in of(a)], MIN_TOGETHER)
            lines = [rate_line(self.who(seen[key]), won, played) for key, won, played in rows]
            found += paged(f"{esc(player_name(p))}: {name}", f"{about}, best first. Their win rate in {self.window}: {usual}.", lines, "Not enough matches yet.")
        for page in found[1:]:
            page.first = False
        return found

    def _bests(self, p, mine) -> list[Page]:
        embed = self._titled(p, "teams, maps and bests", f"From {self.window}, including 1v1s.")
        sides = []
        for team in ("red", "blue"):
            on = [a for a in mine if a.team == team]
            sides.append(rate_line(f"{FLAGS[team]} {side_name(team)}", sum(a.result == "won" for a in on), len(on)))
        embed.add_field(name="Wins by team", value="\n".join(sides), inline=False)
        rows = splits(mine, lambda a: [a.game["map"]] if a.game["map"] else [], 3)
        # Long lists keep their best and worst in view
        kept = rows if len(rows) <= 8 else rows[:4] + rows[-4:]
        lines = [f"**{esc(map_name(key))}**: {rate(won, played)}" for key, won, played in kept]
        if len(kept) < len(rows):
            lines.insert(4, f"-# {len(rows) - 8} more in between")
        embed.add_field(name="Wins by map, from three matches", value="\n".join(lines) or "Not enough matches yet.", inline=False)
        held = [r for r in standing(self.docs)[0] if r["by"]["id"] == p["id"]]
        lines = []
        for b in bests(mine):
            record = next((r for r in held if (r["name"], r["value"], r["game"]["id"]) == (b["record"], b["value"], b["game"]["id"])), None)
            trophy = f" 🏆 {'1v1' if is_duel(record['game']) else 'Server'} record" if record else ""
            lines.append(f"**{b['name']}**: {b['value']:,} on {esc(map_name(b['game']['map']))} {self.to_match(b['game'])}{trophy}")
        embed.add_field(name="Best in one match", value="\n".join(lines) or "Nothing yet.", inline=False)
        return [Page(embed)]

    # ━ Matches ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

    def matches(self, player: dict | None = None, map_id: str | None = None, close: bool = False) -> Book:
        query = {**({"player": player["username"] or player["id"]} if player else {}), **({"map": map_id} if map_id else {}), **({"close": "1"} if close else {})}
        return Book(f"{self.site}/matches{f'?{urlencode(query)}' if query else ''}", [Chapter("Matches", lambda: self._matches(player, map_id, close))])

    def _matches(self, player, map_id, close) -> list[Page]:
        games = self.stats.games
        theirs = {a.game["id"]: a for a in history(games, self.stats.matches, player["id"])} if player else {}
        found = [
            g for g in games
            if (not player or g["id"] in theirs) and (not map_id or g["map"] == map_id) and (not close or (g["winner"] != "draw" and abs(g["red_score"] - g["blue_score"]) == 1))
        ]
        title = f"{esc(player_name(player))}'s matches" if player else "Matches"
        if map_id:
            title += f" on {esc(map_name(map_id))}"
        if close:
            title += " decided by one flag"
        about = f"{plural(len(found), 'match', 'matches')} from the last {plural(len(games), 'finished match', 'finished matches')}, newest first"
        if player and found:
            results = Counter(theirs[g["id"]].result for g in found)
            about += f": won {results['won']}, lost {results['lost']}, drew {results['drew']}"
        elif duels := sum(g["id"] in self.stats.matches and is_duel(self.stats.matches[g["id"]]) for g in found):
            about += f", {duels} of them 1v1"
        return paged(title, f"{about}.", [self.match_line(g, theirs.get(g["id"])) for g in found], "No matches like that yet.", size=8)

    def match(self, match_id: int) -> Book | None:
        g = self.stats.matches.get(match_id)
        if not g:
            return None
        chapters = [Chapter("Result", lambda: self._result(g)), Chapter("Players", lambda: self._rosters(g))]
        if any(p.get("cards") for t in g["teams"] for p in t["players"]):
            chapters.append(Chapter("What they brought", lambda: self._brought(g)))
        if g.get("events"):
            chapters.append(Chapter("How it unfolded", lambda: self._unfolded(g)))
        return Book(f"{self.site}/matches/{g['id']}", chapters)

    def _about_match(self, g: dict, what: str = "") -> Embed:
        return Embed(title=f"{esc(headline(g, g))}{f': {what}' if what else ''}", url=f"{self.site}/matches/{g['id']}", color=COLORS[g["winner"]])

    def _result(self, g) -> list[Page]:
        embed = self._about_match(g)
        said = story(g)
        about = [esc(said)] if said else []
        people, whole = standing(self.docs)
        held = [f"{r['name'].lower()} ({esc(player_name(r['by']))}, {r['said']})" for r in people if r["game"]["id"] == g["id"]]
        held += [f"{r['name'].lower()} ({r['said']})" for r in whole if r["game"]["id"] == g["id"]]
        if held:
            about.append(f"🏆 {'1v1' if duelists(g) else 'Server'} {'records' if len(held) > 1 else 'record'}: {', '.join(held)}.")
        length = f", {clock(g['duration_seconds'])} from lobby to finish" if g["duration_seconds"] is not None else ""
        about.append(f"-# Match #{g['id']}, {stamp(g['created_at'])}, {sizes(g)}{length}")
        embed.description = "\n".join(about)
        rows = []
        for name, field in [("Captures", None), ("Kills", "kills"), ("Steals", "flags_stolen"), ("Returns", "flags_returned"), ("Blocks carried", "flag_distance"), ("Flags dropped", "flags_dropped")]:
            red, blue = (t["score"] if field is None else team_total(t, field) for t in g["teams"])
            rows.append(f"{name:<15}{count(red):>6}{count(blue):>6}")
        embed.add_field(name="Side by side", value="```\n" + "\n".join([f"{'':<15}{'Red':>6}{'Blue':>6}", *rows]) + "\n```", inline=False)
        star, rest = standouts(g)
        if star:
            embed.add_field(name="Player of the match", value=f"{FLAGS[star['team']]} **{self.who(star['player'])}** led with {listed([s['said'] for s in star['led']])}", inline=False)
        for s in rest:
            embed.add_field(name=s["name"], value=f"{s['said']}\n" + ", ".join(f"{FLAGS[b['team']]} {esc(player_name(b['player']))}" for b in s["by"][:10]))
        games = self.stats.games
        at = next((i for i, x in enumerate(games) if x["id"] == g["id"]), None)
        if at is not None:
            around = [f"{name}: {self.to_match(x)} {esc(map_name(x['map']))}, {x['red_score']}–{x['blue_score']}" for name, x in [("Match before", games[at + 1] if at + 1 < len(games) else None), ("Match after", games[at - 1] if at else None)] if x]
            on_map = sum(x["map"] == g["map"] for x in games)
            if g["map"] and on_map > 1:
                around.append(f"[All {on_map} on {esc(map_name(g['map']))}]({self.site}/matches?{urlencode({'map': g['map']})})")
            if around:
                embed.add_field(name="Other matches", value="\n".join(around), inline=False)
        embed.set_image(url=self.share(f"/matches/{g['id']}/share.png"))
        return [Page(embed)]

    def _rosters(self, g) -> list[Page]:
        found = []
        for t in g["teams"]:
            lines = []
            for p in t["players"]:
                lines.append(
                    f"**{self.who(p)}**\n{plural(p['kills'], 'kill')}, {plural(p['deaths'], 'death')}, {plural(p['flags_scored'], 'capture')}\n"
                    f"-# {plural(p['flags_stolen'], 'steal')}, {plural(p['flags_returned'], 'return')}, best streak {count(p['best_killstreak'])}, {count(p['flag_distance'])} blocks carried"
                )
            found += paged(f"{FLAGS[t['name']]} {side_name(t['name'])}, {plural(t['score'], 'capture')}", "", lines, "Nobody was on this side.", size=12)
        for page in found:
            page.first = page is found[0]
            page.embed.color = COLORS["red" if "🟥" in page.embed.title else "blue"]
        return found

    def _brought(self, g) -> list[Page]:
        found = []
        for t in g["teams"]:
            lines, art = [], []
            for p in t["players"]:
                cards = p.get("cards")
                own = list(dict.fromkeys(c["id"] for c in cards or []))
                preset = preset_name(cards[0]["preset"]) if cards else None
                kind = "Not recorded" if cards is None else f"{preset} preset" if preset else "Own cards" if own else "No cards"
                lines.append(f"**{self.who(p)}**, {kind}\n{', '.join(map(card_name, own))}".rstrip())
                if own:
                    art.append(own)
            embed = self._about_match(g, f"what {t['name']} brought")
            embed.color = COLORS[t["name"]]
            embed.description = "\n".join(lines)[:4096] or "Nobody was on this side."
            found.append(Page(embed, lambda art=art: charts.card_art(art, 2) if art else None))
        return found

    def _unfolded(self, g) -> list[Page]:
        """A page for each capture and what led to it, opening on the last one."""
        stretches = timeline(g)
        turn, turned = swing(stretches, g["winner"]), decider(stretches, g["winner"])
        names = {p["id"]: p for t in g["teams"] for p in t["players"]}
        last = max((i for i, s in enumerate(stretches) if s.scorer), default=0)

        def name(player_id):
            return esc(player_name(names[player_id])) if player_id in names else "Unknown player"

        def told(e: dict) -> str:
            if e["type"] != "death":
                verb = {"stolen": "took", "dropped": "dropped", "returned": "returned", "scored": "captured"}[e["type"]]
                line = f"{FLAGS[e['flag']]} {name(e['player'])} {verb} {e['flag']}'s flag"
                return f"**{line}**" if e["type"] == "scored" else line
            if not e["killer"]:
                return f"💀 {name(e['player'])} died, {item_name(e['cause'])}"
            return f"💀 {name(e['killer'])} killed {name(e['player'])}{f', {item_name(e["weapon"])}' if e['weapon'] else ''}"

        def heading(i: int, s: Stretch) -> str:
            if not s.scorer:
                return "**After the last capture**\nNobody brought another flag home."
            lines = [f"**{name(s.scorer['player'])} makes it {s.red}–{s.blue}**", f"{clock(s.at)} in{f', {clock(s.at - s.start)} after the one before' if i else ''}."]
            if s.carry:
                lines[1] += f" {name(s.scorer['player'])} carried it home in {plural(max(1, half_up(s.carry)), 'second')}."
            if s is turned and i:
                lines[1] += f" That put {s.scorer['team']} ahead for good."
            return "\n".join(lines)

        found = []
        intro = f"{f'{turn} ' if turn else ''}Red's lead rises above the line, and blue's drops below it. Times count from the first steal or kill."
        for i, s in enumerate(stretches):
            lines = [f"`{clock(at):>5}` {told(e)}" for at, e in s.moments]
            part = paged(f"{esc(headline(g, g))}: how it unfolded", f"-# {intro}\n\n{heading(i, s)}", lines, size=25)
            for page in part:
                page.first = i == last and page is part[0]
                page.embed.color = COLORS[s.scorer["team"]] if s.scorer else None
                page.picture = lambda i=i: charts.unfolded(stretches, i)
            found += part
        return found

    # ━ Pairs ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

    def compare(self, a: dict, b: dict) -> Book:
        mine = history(self.stats.games, self.stats.matches, a["id"])
        met = meetings(mine, b["id"], self.stats.matches)
        shared = [x for x in mine if any(p["id"] == b["id"] for p in x.mates + x.foes)]
        chapters = [Chapter("Side by side", lambda: self._side_by_side(a, b, met))]
        if all(p["games_played"] >= MIN_GAMES for p in (a, b)):
            chapters.append(Chapter("Chart", lambda: self._both(a, b)))
        if shared:
            title = f"{esc(player_name(a))} and {esc(player_name(b))}: matches with both"
            chapters.append(Chapter("Matches with both", lambda: paged(title, f"Won and lost are {esc(player_name(a))}'s results.", [self.match_line(x.game, x) for x in shared], size=8)))
        return Book(self.site + self.compare_path(a, b), chapters)

    def _side_by_side(self, a, b, met) -> list[Page]:
        names = [esc(player_name(p)) for p in (a, b)]
        embed = Embed(title=" and ".join(names), url=self.site + self.compare_path(a, b))
        rows = [("Rank points", BOARD["points"].of, count), ("Games", lambda p: p["games_played"], count), *((m.name, _enough(m.of), m.say) for m in MEASURES)]
        short = [f"{player_name(p)[:9]:>10}" for p in (a, b)]
        lines = [f"{'':<16}{''.join(short)}"] + [f"{name:<16}" + "".join(f"{DASH if (n := of(p)) is None else say(n):>10}" for p in (a, b)) for name, of, say in rows]
        embed.description = f"{names[0]} is {rank_of(a).label}, {names[1]} is {rank_of(b).label}.\n```\n" + "\n".join(lines) + "\n```"
        few = [f"{esc(player_name(p))} has {p['games_played']}" for p in (a, b) if p["games_played"] < MIN_GAMES]
        if few:
            embed.description += f"-# Rates and the chart need {MIN_GAMES} games, but {' and '.join(few)}."
        told = []
        if met["against"]:
            told.append(f"**{names[0]} won {met['won']}, {names[1]} won {met['lost']}**\nOn opposite teams {times(len(met['against']))}{f', {met["drew"]} drawn' if met['drew'] else ''}.")
            if k := met["kills"]:
                partly = f", going by the {plural(k['from'], 'match', 'matches')} with kill details" if k["from"] < len(met["against"]) else ""
                told.append(f"{names[0]} killed {names[1]} {times(k['theirs'])}, and {names[1]} killed {names[0]} {times(k['others'])}{partly}.")
        else:
            told.append("They haven't been on opposite teams yet.")
        together = len(met["together"])
        told.append(f"On the same team {times(together)}, winning {rate(met['won_together'], together)}." if together else "They haven't been on the same team yet.")
        embed.add_field(name=f"When they met, from {self.window}", value="\n".join(told), inline=False)
        embed.set_image(url=self.share(self.compare_path(a, b, picture=True)))
        return [Page(embed)]

    def _both(self, a, b) -> list[Page]:
        embed = Embed(title=f"{esc(player_name(a))} and {esc(player_name(b))}", description="All-time stats. The outer edge is the best on the server and the middle is zero.")
        return [Page(embed, lambda: charts.comparison(comparable(self.players), [a, b], [player_name(a), player_name(b)]))]

    def duos(self) -> Book:
        return Book(f"{self.site}/duos", [Chapter("Biggest rivalries", self._rivalries), Chapter("Wins together", self._duos)])

    def _pair(self, who: tuple[dict, dict]) -> str:
        name = " and ".join(esc(player_name(p)) for p in who)
        # Comparing needs both to be on the leaderboard
        there = all(self.known.get(p["id"], {}).get("games_played") for p in who)
        return f"[{name}]({self.site}{self.compare_path(*who)})" if there else name

    def _rivalries(self) -> list[Page]:
        every = rivalries(self.docs)
        lines = []
        for r in every[:MOST_PAIRS]:
            duels = f", {'all' if r['duels'] == r['met'] else r['duels']} in 1v1s" if r["duels"] else ""
            lines.append(f"**{self._pair(r['who'])}**, **{r['won'][0]}–{r['won'][1]}**\n-# Met {times(r['met'])}{duels}{f', {r["drew"]} drawn' if r['drew'] else ''}")
        cut = f" The top {MOST_PAIRS} of {len(every)}." if len(every) > MOST_PAIRS else ""
        return paged("Biggest rivalries", f"Players on opposite sides {MIN_TOGETHER} or more times in {self.window}, 1v1s included, most meetings first.{cut}", lines, f"Nobody has met {MIN_TOGETHER} times yet.", size=8)

    def _duos(self) -> list[Page]:
        every = duos(self.docs)
        lines = [rate_line(self._pair(d["who"]), d["won"], d["played"]) for d in every[:MOST_PAIRS]]
        cut = f" The top {MOST_PAIRS} of {len(every)}." if len(every) > MOST_PAIRS else ""
        return paged("Wins together", f"Teammates from {MIN_TOGETHER} or more of {self.window}, best win rate first.{cut}", lines, f"No two players have been on the same team {MIN_TOGETHER} times yet.", size=8)

    # ━ Records, weeks and weapons ━━━━━━━━━━━━━━━━━━━

    def records(self) -> Book:
        teams, duels = split(self.docs)
        chapters = []
        if teams or not duels:
            chapters.append(Chapter("Team matches", lambda: self._records("Records in team matches", f"The best in one match, from {plural(len(teams), 'match', 'matches')}. A tie goes to whoever got there first.", teams)))
        if duels:
            chapters.append(Chapter("1v1s", lambda: self._records("Records in 1v1s", f"The best in one match, from {plural(len(duels), 'match', 'matches')}. 1v1s have their own records, since the numbers aren't comparable with a team's.", duels)))
        return Book(f"{self.site}/records", chapters)

    def _records(self, title, about, games) -> list[Page]:
        embed = Embed(title=title, url=f"{self.site}/records", description=about if games else "No matches have finished yet.")
        people = player_records(games)
        for r in people:
            embed.add_field(name=r["name"], value=f"**{r['said']}** by {self.who(r['by'])}\n-# {esc(map_name(r['game']['map']))} {self.to_match(r['game'])}, {stamp(r['game']['created_at'], 'd')}")
        if any(r["name"] == "Quickest flag run" for r in people):
            embed.description += "\n-# A flag run goes from the flag's stand to a capture, without a drop."
        whole = [f"**{r['name']}**: {r['said']}\n-# {esc(headline(r['game'], r['game']))} {self.to_match(r['game'])}, {stamp(r['game']['created_at'], 'd')}" for r in match_records(games)]
        if whole:
            embed.add_field(name="By a match", value="\n".join(whole), inline=False)
        return [Page(embed)]

    def weekly(self, wanted: date | None = None) -> Book:
        """The week a date falls in, or the latest anybody played in."""
        every = weeks(self.docs)
        if not every:
            return Book(f"{self.site}/weekly", [Chapter("Weekly recap", lambda: [Page(Embed(title="Weekly recap", description="No matches have finished yet."))])])
        week = week_of(f"{wanted}T00:00:00Z") if wanted else None
        missing = week is not None and week not in every
        if week not in every:
            week = next(iter(every))
        r = recap(every[week])
        listed_here = [g for g in self.stats.games if any(x["id"] == g["id"] for x in r["games"])]
        name = f"Week of {week_name(week)}"
        chapters = [
            Chapter("Recap", lambda: self._recap(week, r, every, missing)),
            Chapter("Most wins", lambda: self._week_wins(name, r)),
            Chapter("Maps and cards", lambda: self._week_picks(name, r)),
            Chapter("Every match", lambda: paged(f"{name}: every match", "", [self.match_line(g) for g in listed_here], size=8)),
        ]
        return Book(f"{self.site}/weekly?week={week}", chapters)

    def _recap(self, week, r, every, missing) -> list[Page]:
        games, order = r["games"], list(every)
        so_far = " so far" if week == week_of(self.stats.manifest["generated_at"]) else ""
        about = [f"{plural(len(games), 'match', 'matches')}{f', {r["duels"]} of them 1v1' if r['duels'] else ''}, with {plural(len(r['people']), 'player')}, {plural(r['flags'], 'capture')} and {plural(r['kills'], 'kill')}{so_far}."]
        if missing:
            about.insert(0, "No matches from that week are listed, so this is the latest one.")
        at = order.index(week)
        if at + 1 == len(order) and self.stats.manifest["counted_games"] > len(self.stats.games):
            about.append("-# Earlier matches from this week are no longer listed.")
        embed = Embed(title=f"Week of {week_name(week)}", url=f"{self.site}/weekly?week={week}", description="\n".join(about))
        best, why = r["best"]
        size = "" if is_duel(best) else f", {sizes(best)}"
        embed.add_field(name="Match of the week", value=f"**{esc(headline(best, best))}**{size} {self.to_match(best)}\n{best['teams'][0]['score']}–{best['teams'][1]['score']}. {why}.", inline=False)
        for m in r["most"]:
            after = f"\n-# Next: {esc(player_name(m['next'][0]))} with {m['next'][1]:,}" if m["next"] else ""
            embed.add_field(name=f"Most {m['one']}s", value=f"{', '.join(self.who(t['player']) for t in m['top'][:5])}\n{plural(m['value'], m['one'])}{after}")
        around = [f"{name}: [{week_name(w)}]({self.site}/weekly?week={w}), `/ctf weekly week:{w}`" for name, w in [("Earlier", order[at + 1] if at + 1 < len(order) else None), ("Later", order[at - 1] if at else None)] if w]
        if around:
            embed.add_field(name="Other weeks", value="\n".join(around), inline=False)
        embed.set_image(url=self.share(f"/weekly/share.png?week={week}"))
        return [Page(embed)]

    def _week_wins(self, name, r) -> list[Page]:
        rows = r["people"]
        lines = []
        for t in rows:
            place = next(i for i, x in enumerate(rows, 1) if (x["won"], x["played"]) == (t["won"], t["played"]))
            lines.append(f"`{place:>2}` **{self.who(t['player'])}**, **{t['won']}** of {t['played']}")
        return paged(f"{name}: most wins", "Out of the matches each player was in.", lines, size=15)

    def _week_picks(self, name, r) -> list[Page]:
        embed = Embed(title=f"{name}: maps and cards")
        embed.add_field(name="Maps picked", value="\n".join(rate_line(esc(map_name(m)), n, len(r["games"])) for m, n in r["maps"][:10]) or "None recorded.", inline=False)
        if r["hands"]:
            embed.add_field(name="Most common cards", value=f"-# Out of {plural(r['hands'], 'loadout')}, presets included\n" + "\n".join(rate_line(card_name(c), n, r["hands"]) for c, n in r["cards"][:5]), inline=False)
        return [Page(embed, lambda: charts.card_art([[c for c, _ in r["cards"][:5]]]))]

    def weapons(self) -> Book:
        found = armory(self.docs)
        return Book(f"{self.site}/weapons", [Chapter("By weapon", lambda: self._weapons(found)), Chapter("By player", lambda: self._arsenals(found))])

    @staticmethod
    def _part(n: int, of: int) -> str:
        """A share of kills, never rounded down to nothing"""
        return "<1%" if n / of < 0.005 else percent(n / of)

    def _weapons(self, found) -> list[Page]:
        if not found["kills"]:
            return [Page(Embed(title="Weapons", description="No match has recorded its kills yet."))]
        about = [f"How {plural(found['kills'], 'kill')} were made, from the last {plural(found['matches'], 'match', 'matches')} with kill details, 1v1s included. A kill counts for the weapon that hit last, even when a fall finished it."]
        for title, causes in [("Kills with no weapon recorded", found["bare"]), ("Deaths nobody else caused", found["alone"])]:
            if causes:
                about.append(f"-# {title}: {', '.join(f'{name} {n}' for name, n in causes)}.")
        lines = []
        most = found["weapons"][0]["kills"] if found["weapons"] else 1
        for w in found["weapons"]:
            top = esc(player_name(w["top"]))
            users = f"{w['users']} players, most by {top} ({w['top_kills']:,})" if w["users"] > 1 else f"Only by {top}"
            lines.append(f"**{w['name']}**\n`{charts.bar(w['kills'] / most)}` {w['kills']:,}, {self._part(w['kills'], found['kills'])}\n-# {users}{f', {w["duels"]:,} in 1v1s' if w['duels'] else ''}")
        return paged("Weapons", "\n".join(about), lines, size=8)

    def _arsenals(self, found) -> list[Page]:
        lines = []
        for a in found["players"]:
            own = [f"{name} {f'{n} of {a["kills"]}' if a['kills'] < MIN_RATE else self._part(n, a['kills'])}" for name, n in a["weapons"][:3]]
            lines.append(f"**{self.who(a['player'])}**, {plural(a['kills'], 'kill')}\n-# {', '.join(own) or 'No weapon recorded'}")
        return paged("Weapons by player", "Their three deadliest weapons, with the share of their kills.", lines, "No match has recorded its kills yet.")

    # ━ Maps ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

    def map_ids(self) -> list[str]:
        """Without the maps document, the maps people have been playing are the best list there is"""
        return [m["id"] for m in self.stats.maps] or self.played_maps()

    def played_maps(self) -> list[str]:
        return sorted({g["map"] for g in self.stats.games if g["map"]}, key=map_name)

    def maps(self, sort: str = "played", map_id: str | None = None) -> Book:
        rows = []
        for m in self.map_ids():
            on = [g for g in self.stats.games if g["map"] == m]
            team = [d for g in on if (d := self.stats.matches.get(g["id"])) and not is_duel(d)]
            rows.append({"id": m, "played": len(on), "last": on[0]["ended_at"] if on else None, "team": len(team), **map_figures(team)})
        by = MAP_SORTS[sort][1]
        rows.sort(key=lambda r: (-1 if r[by] is None else r[by], r["team"], r["played"]), reverse=True)
        chapters = [Chapter("All maps", lambda: self._maps(sort, rows)), Chapter("One by one", lambda: self._each_map(rows, map_id))]
        return Book(f"{self.site}/maps?sort={sort}", chapters[::-1] if map_id else chapters)

    def _maps(self, sort, rows) -> list[Page]:
        lines = []
        for i, r in enumerate(rows, 1):
            figures = f"{fixed(r['flags'], 1)} flags, {fixed(r['kills'], 1)} kills, {DASH if r['success'] is None else percent(r['success'])} of steals score, {DASH if r['seconds'] is None else clock(r['seconds'])}" if r["team"] else "No team matches lately"
            lines.append(f"`{i:>2}` **{esc(map_name(r['id']))}**, picked {times(r['played']) if r['played'] else 'never lately'}\n-# {figures}")
        about = f"{MAP_SORTS[sort][0]} first, from {self.window}. Flags and kills are per match. Only picks include 1v1s, and match length includes time in the lobby."
        return paged("Maps", about, lines, "No maps have been published yet.")

    def _each_map(self, rows, map_id) -> list[Page]:
        found = []
        for r in rows:
            embed = Embed(title=esc(map_name(r["id"])), url=f"{self.site}/matches?{urlencode({'map': r['id']})}")
            embed.description = f"{f'Last played {stamp(r["last"], "R")}' if r['last'] else 'Played lately' if r['played'] else 'Not played lately'}\n{rate_line('Picked', r['played'], len(self.stats.games))}"
            if duels := r["played"] - r["team"]:
                embed.description += f"\n-# {duels} of them 1v1, which the numbers below leave out"
            if r["team"]:
                for name, value in [
                    ("Flags a match", fixed(r["flags"], 1)), ("Kills a match", fixed(r["kills"], 1)), ("Typical length", DASH if r["seconds"] is None else clock(r["seconds"])),
                    ("Steals a match", fixed(r["steals"], 1)), ("Steals that score", DASH if r["success"] is None else percent(r["success"])), ("Within one flag", f"{r['close']} of {r['team']}"),
                ]:
                    embed.add_field(name=name, value=value)
            embed.set_image(url=self.preview(r["id"]))
            found.append(Page(embed, first=r["id"] == map_id))
        return found or [Page(Embed(title="Maps", description="No maps have been published yet."))]

    # ━ Cards ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

    def cards(self, find: str = "", kind: str | None = None, cheapest: bool = False) -> Book:
        wanted = find.strip().lower()
        exact = [c for c in CARDS if c["name"].lower() == wanted]
        found = exact or [c for c in CARDS if (not kind or c["type"] == kind) and wanted in f"{c['name']} {c['text']}".lower()]
        found.sort(key=lambda c: (c["price"] if cheapest else 0, c["name"].lower()))
        query = {**({"find": find} if find else {}), **({"type": kind} if kind else {}), **({"sort": "price"} if cheapest else {})}
        chapters = [
            Chapter(name, lambda t=t, name=name, about=about: self._cards(name, about, [c for c in found if c["type"] == t]))
            for t, (name, about) in CARD_TYPES.items() if any(c["type"] == t for c in found)
        ]
        if not chapters:
            chapters = [Chapter("Cards", lambda: [Page(Embed(title="Cards", description="No card like that."))])]
        chapters += [Chapter("Presets", self._presets), Chapter("How cards work", self._how_cards)]
        return Book(f"{self.site}/cards{f'?{urlencode(query)}' if query else ''}", chapters)

    def _cards(self, name, about, cards) -> list[Page]:
        pages = paged(name, f"{about} {plural(len(cards), 'card')}.", [f"**{c['name']}**, {cost(c)}\n{esc(c['text'])}" for c in cards], size=5)
        for i, page in enumerate(pages):
            page.picture = lambda i=i: charts.card_art([[c["id"] for c in cards[i * 5 : i * 5 + 5]]])
        return pages

    def _presets(self) -> list[Page]:
        embed = Embed(title="Presets", description="Ready-made loadouts anyone can use, even without a collection.")
        for h in PRESETS:
            embed.add_field(name=h["name"], value=", ".join(map(card_name, h["cards"])), inline=False)
        return [Page(embed, lambda: charts.card_art([h["cards"] for h in PRESETS], 2))]

    def _how_cards(self) -> list[Page]:
        return [Page(Embed(title="How cards work", description="\n\n".join([
            f"You can bring up to four normal cards and one legendary into a match. There are {len(COLLECTIBLE)} to collect, and {len(CARDS) - len(COLLECTIBLE)} more you only get by going on a killstreak.",
            "You buy cards with skull points and flag points, paid out when a match ends. Each kill earns a skull point, with extra on killstreaks. Each flag your team scores earns a flag point.",
            "A number in a card's name is how many you get: +4 Diamond Tomahawks gives you four.",
        ])))]

    def meta(self, duel: bool = False, map_id: str | None = None, presets: bool = False, kind: str | None = None, sort: str = "brought", lowest: bool = False, find: str = "") -> Book:
        games = of_kind(self.docs, duel, map_id)
        theirs = hands(games, self.stats.cards)
        what = f"{'1v1s' if duel else 'team matches'}{f' on {esc(map_name(map_id))}' if map_id else ''}"
        query = {**({"size": "1v1"} if duel else {}), **({"map": map_id} if map_id else {}), **({"presets": "yes"} if presets else {}), **({"type": kind} if kind else {}), "sort": sort, **({"order": "lowest"} if lowest else {}), **({"find": find} if find else {})}
        chapters = [Chapter("Cards", lambda: self._meta_cards(theirs, what, presets, kind, sort, lowest, find))]
        if games:
            chapters += [
                Chapter("Brought together", lambda: self._combos(theirs, what)),
                Chapter("Presets and own cards", lambda: self._meta_presets(theirs, what)),
                Chapter("How matches are won", lambda: self._flow(games, what)),
            ]
        chapters += [Chapter("Never brought", self._never), Chapter("What the numbers mean", self._means)]
        return Book(f"{self.site}/meta?{urlencode(query)}", chapters)

    def _meta_cards(self, theirs, what, presets, kind, sort, lowest, find) -> list[Page]:
        own = [h for h in theirs if h.preset is None]
        counted = theirs if presets else own
        if not counted:
            return [Page(Embed(title="Meta", description=f"Nobody has brought {'any' if presets else 'their own'} cards in {what} yet."))]
        figures = card_figures(theirs, self.stats.cards, presets)
        compared = any(c["lift"] is not None for c in figures)
        note = ""
        if not compared:
            most = max(c["chosen"] for c in figures) if figures else 0
            note = f"\n-# There isn't enough here to say which cards help people win. A card needs to be in {MIN_HANDS} loadouts people chose themselves, and at least {MIN_PLAYERS} people need matches both with and without it. The most any card has here is {plural(most, 'loadout')}."
            sort = "brought" if sort == "lift" else sort
        name, key, say, _ = META[sort]
        wanted = find.strip().lower()
        rows = [c for c in figures if (not kind or BY_ID.get(c["id"], {}).get("type") == kind) and wanted in card_name(c["id"]).lower()]
        rows.sort(key=lambda c: (c[key] is None, 0 if c[key] is None else c[key] if lowest else -c[key], -c["taken"], card_name(c["id"]).lower()))
        lines = []
        for i, c in enumerate(rows, 1):
            small = [plural(c["taken"], "loadout"), plural(c["players"], "player")]
            if c["owners"] is not None:
                small.append(plural(c["owners"], "owner"))
            if c["used"] is not None:
                small.append(f"used {percent(c['used'])}")
            if c["lift"] is not None:
                small.append(f"extra wins {signed(c['lift'])} ({signed(c['range'][0])} to {signed(c['range'][1])})")
            lead = f", **{DASH if c[key] is None else say(c[key])}** {name.lower()}" if sort != "brought" else ""
            lines.append(f"`{i:>2}` **{card_name(c['id'])}**, **{percent(c['share'])}** brought{lead}\n-# {', '.join(small)}")
        about = f"What people bring {'' if presets else 'when they choose for themselves'}{'(presets included)' if presets else ''}, from {plural(len(counted), 'loadout')} in {what}. Sorted by {'lowest ' if lowest else ''}{name.lower()}. Popular doesn't mean strong: {'a preset brings all of its cards at once.' if presets else 'cards are used up when they are brought, and everyone starts with one of each preset card.'}{note}"
        return paged("Meta", about, lines, "Nobody brought a card like that.")

    def _combos(self, theirs, what) -> list[Page]:
        found = pairs(theirs)[:24]
        lines = [f"**{' and '.join(map(card_name, p['cards']))}**\n-# In {plural(p['together'], 'loadout')}, by {plural(p['players'], 'player')}. Chance alone would give about {max(1, half_up(p['chance']))}." for p in found]
        about = f"Pairs that share a loadout in {what} more often than you'd expect from how common each card is. At least two people have brought each pair, and presets don't count."
        return paged("Brought together", about, lines, f"No pair stands out in {what} yet. Every one is about as common as chance would make it.", size=6)

    def _meta_presets(self, theirs, what) -> list[Page]:
        embed = Embed(title="Presets and own cards", description=f"How presets compare with cards people chose, in {what}. Different people pick each one, so a win rate also depends on who picked it.")
        brought, wins = [], []
        for name, preset in [*((h["name"], i) for i, h in enumerate(PRESETS, 1)), ("Own cards", None)]:
            of = [h for h in theirs if h.preset == preset]
            brought.append(rate_line(name, len(of), len(theirs)))
            wins.append(rate_line(f"{name}, {plural(len({h.player for h in of}), 'player')}", sum(h.won == 1 for h in of), sum(h.won != 0.5 for h in of)))
        embed.add_field(name="How often each is brought", value="\n".join(brought), inline=False)
        embed.add_field(name="How often each wins", value="\n".join(wins), inline=False)
        return [Page(embed)]

    def _flow(self, games, what) -> list[Page]:
        f = flow(games)
        embed = Embed(title="How matches are won", description=f"From {plural(len(games), 'match', 'matches')}: {what}. Draws are left out of what winners did, and match length includes time in the lobby.")
        embed.add_field(name="How steals end", value="\n".join(rate_line(name, f["ends"][k], f["steals"]) for k, name in ENDINGS.items()), inline=False)
        embed.add_field(name="What winners did", value="\n".join([rate_line("Captured first", f["first"], f["decided"]), rate_line("Were behind at some point", f["behind"], f["decided"])]), inline=False)
        embed.add_field(name="Typical time to carry a flag home", value=DASH if f["carry"] is None else f"{half_up(f['carry'])}s")
        embed.add_field(name="Captures a match, both teams", value=DASH if f["captures"] is None else fixed(f["captures"], 1))
        embed.add_field(name="Typical match length", value=DASH if f["seconds"] is None else clock(f["seconds"]))
        return [Page(embed)]

    def _never(self) -> list[Page]:
        left = unbrought(hands(self.docs, self.stats.cards), self.stats.cards)
        lines = []
        for kind, name in [("owned", "Owned, but not brought"), ("unowned", "Not owned by anyone"), ("unsure", "Not brought, and who owns it isn't known yet")]:
            lines += [f"**{card_name(c)}**, {cost(BY_ID[c])}\n-# {name}{f', {plural(owners, "owner")}' if owners else ''}" for c, owners in left[kind]]
        return paged("Never brought", f"{len(lines)} of {len(COLLECTIBLE)} cards weren't brought to any of {self.window}, counting 1v1s and presets. The filters don't change this list.", lines, "Every card has been brought.")

    def _means(self) -> list[Page]:
        about = "A loadout is one player's cards in one match. Use this to pick what to playtest: it can't prove a card is too strong."
        return [Page(Embed(title="What the numbers mean", description="\n\n".join([about, *(f"**{name}**: {means}" for name, _, _, means in META.values())])))]

    # ━ About ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

    def info(self, sha1: str | None) -> Book:
        def join():
            m = self.stats.manifest
            embed = Embed(title="GrimCTF", url=self.site, description="Capture the flag on the Grimwald Minecraft server.")
            embed.add_field(name="Server address", value=f"`{self.address}`\nWhitelisted players only. [Apply to join]({self.apply})", inline=False)
            embed.add_field(name="Stats", value=f"{plural(m['counted_games'], 'counted match', 'counted matches')}, {plural(len(self.players), 'player')}\nLast match ended {stamp(m['last_match_ended'], 'R') if m['last_match_ended'] else 'never'}. New matches appear within about five minutes.", inline=False)
            return [Page(embed)]

        def pack():
            url = f"{self.site}/resource-pack.zip"
            embed = Embed(title="Resource pack", url=f"{self.site}/resource-pack", description=f"Textures, models and icons for the GrimCTF server. [Download the pack]({url})")
            embed.add_field(name="Add it yourself", value="In Minecraft, open Options, Resource Packs. Drag the zip onto that screen, then turn it on.", inline=False)
            lines = f"```\nresource-pack={url}\nresource-pack-sha1={sha1}\n```Copy them again when the pack changes, or new downloads will fail." if sha1 else f"The site can't be reached right now. The lines are on [its page]({self.site}/resource-pack)."
            embed.add_field(name="Send it from a server", value=f"Set these lines in server.properties, then restart.\n{lines}", inline=False)
            return [Page(embed)]

        return Book(self.site, [Chapter("Join", join), Chapter("How ranks work", self._ranks), Chapter("How cards work", self._how_cards), Chapter("Resource pack", pack)])
