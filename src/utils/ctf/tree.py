"""Reads the stats files and keeps the last good build. Mirrors tree.ts."""
import asyncio
import json
import time
from dataclasses import dataclass, field

import aiohttp

from src.utils.logger import logger

MANIFEST_TTL = 60  # the manifest's own max-age
FRESH_MATCH_TTL = 2
TIMEOUT = 8
PARALLEL = 8


class StatsUnavailable(Exception):
    """The stats have never been reached since the bot started"""


@dataclass
class Snapshot:
    """One complete build of the stats"""

    manifest: dict
    players: list[dict]
    games: list[dict]  # newest first
    maps: list[dict]
    cards: list[dict]
    matches: dict[int, dict] = field(repr=False)  # in the order of `games`, missing any that failed to load


class StatsTree:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.current: Snapshot | None = None
        self._checked = float("-inf")
        self._lock = asyncio.Lock()
        self._session: aiohttp.ClientSession | None = None
        self._refreshing: asyncio.Task | None = None

    async def snapshot(self, ttl: float = MANIFEST_TTL) -> Snapshot:
        async with self._lock:
            if not self.current or time.monotonic() - self._checked >= ttl:
                await self._refresh()
            return self.current

    async def snapshot_for(self, match: int) -> Snapshot:
        """A build to look a match up in. One newer than any held is looked for right away."""
        held = await self.snapshot()
        newest = held.games[0]["id"] if held.games else 0
        return held if match in held.matches or match < newest else await self.snapshot(FRESH_MATCH_TTL)

    def peek(self) -> Snapshot | None:
        """Whatever is held right now, for autocomplete, which can't wait. Gets a newer one ready if it is old."""
        if time.monotonic() - self._checked >= MANIFEST_TTL and (not self._refreshing or self._refreshing.done()):
            self._refreshing = asyncio.create_task(self._quietly())
        return self.current

    async def close(self):
        if self._refreshing:
            self._refreshing.cancel()
        if self._session:
            await self._session.close()

    async def _quietly(self):
        try:
            await self.snapshot()
        except StatsUnavailable as e:
            logger.warning(f"CTF stats: {e}")

    async def _refresh(self):
        try:
            manifest = await self._get("manifest.json")
            known = self.current
            if known and known.manifest["build"] == manifest["build"] and len(known.matches) == len(known.games):
                known.manifest = manifest
            else:
                self.current = await self._load(manifest)
        except (aiohttp.ClientError, TimeoutError, ValueError, KeyError) as e:
            if not self.current:
                raise StatsUnavailable(f"The stats files can't be reached: {e!r}") from e
            logger.warning(f"CTF stats: serving the last good build: {e!r}")
        self._checked = time.monotonic()

    async def _load(self, manifest: dict) -> Snapshot:
        async def entry(name: str, required: bool = False) -> list[dict]:
            at = manifest["entries"].get(name)
            if not at and not required:
                return []
            document = await self._get(manifest["entries"][name]["path"])
            return document["players" if name == "leaderboard" else name]

        players, games, maps, cards = await asyncio.gather(entry("leaderboard", True), entry("games", True), entry("maps"), entry("cards"))
        held = {g["id"]: g["doc"]["path"] for g in self.current.games} if self.current else {}
        gate = asyncio.Semaphore(PARALLEL)

        async def match(game: dict) -> dict | None:
            # Documents never change once written, so one at the same path is the same match
            if held.get(game["id"]) == game["doc"]["path"] and game["id"] in self.current.matches:
                return self.current.matches[game["id"]]
            async with gate:
                try:
                    return await self._get(game["doc"]["path"])
                except (aiohttp.ClientError, TimeoutError, ValueError) as e:
                    logger.warning(f"CTF stats: match {game['id']} did not load: {e!r}")
                    return None

        loaded = await asyncio.gather(*map(match, games))
        return Snapshot(manifest, players, games, maps, cards, {g["id"]: g for g in loaded if g})

    async def _get(self, path: str) -> dict:
        return json.loads(await self.text(f"{self.base}/{path}"))

    async def text(self, url: str) -> str:
        if not self._session or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=TIMEOUT), headers={"User-Agent": "Grimwald-SMP/Grim"}, trust_env=True)
        async with self._session.get(url) as response:
            response.raise_for_status()
            return await response.text()
