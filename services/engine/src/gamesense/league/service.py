"""Glue for the CLI and the local API: fetch the player's matches, review them, prep."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any

from ..knowledge.index import KnowledgeBase
from .cache import MatchCache
from .champions import ChampionData
from .prep import PrepCard, build_prep
from .review import MatchReview, NotReviewable, review_match
from .riot import QUEUES, RiotClient
from .trends import Trends, find_trends

log = logging.getLogger(__name__)


@dataclass(slots=True)
class LeagueSettings:
    riot_id: str | None = None
    platform: str = "na1"

    @classmethod
    def from_env(cls) -> LeagueSettings:
        return cls(
            riot_id=os.environ.get("GAMESENSE_RIOT_ID") or None,
            platform=os.environ.get("GAMESENSE_LOL_PLATFORM", "na1"),
        )


class LeagueService:
    def __init__(
        self,
        settings: LeagueSettings | None = None,
        *,
        cache: MatchCache | None = None,
        riot: RiotClient | None = None,
        champions: ChampionData | None = None,
        knowledge: KnowledgeBase | None = None,
    ) -> None:
        self.settings = settings or LeagueSettings.from_env()
        self.cache = cache or MatchCache()
        self._riot = riot
        self._champions = champions
        self._champions_tried = champions is not None
        self._knowledge = knowledge

    def _client(self) -> RiotClient:
        if self._riot is None:
            self._riot = RiotClient(self.settings.platform)
        return self._riot

    def _require_riot_id(self, riot_id: str | None) -> str:
        value = riot_id or self.settings.riot_id
        if not value:
            raise ValueError("No Riot ID: pass --riot-id Name#TAG or set GAMESENSE_RIOT_ID")
        return value

    async def puuid(self, riot_id: str | None = None) -> str:
        rid = self._require_riot_id(riot_id)
        cached = self.cache.get_puuid(rid)
        if cached:
            return cached
        account = await self._client().account_by_riot_id(rid)
        puuid = str(account["puuid"])
        self.cache.put_puuid(rid, puuid)
        return puuid

    async def refresh(
        self, riot_id: str | None = None, *, count: int = 10, queue: str = "ranked_solo"
    ) -> list[str]:
        """Download the player's latest matches that aren't cached yet. Returns their ids.

        Costs 1 call for the id list plus 2 per new match (match + timeline).
        """
        puuid = await self.puuid(riot_id)
        riot = self._client()
        queue_id = None if queue == "all" else QUEUES[queue]
        ids = await riot.match_ids(puuid, count=count, queue=queue_id)
        new: list[str] = []
        for mid in ids:
            if self.cache.get_match(mid) is None:
                self.cache.put_match(mid, await riot.match(mid))
                new.append(mid)
            if self.cache.get_timeline(mid) is None:
                self.cache.put_timeline(mid, await riot.timeline(mid))
        return new

    async def reviews(self, riot_id: str | None = None, *, limit: int = 20) -> list[MatchReview]:
        """Reviews of cached matches, newest first. Makes no API calls once the PUUID is known."""
        puuid = await self.puuid(riot_id)
        out: list[MatchReview] = []
        for mid in self.cache.match_ids():
            match = self.cache.get_match(mid)
            if match is None or puuid not in (match.get("metadata") or {}).get("participants", []):
                continue
            try:
                out.append(review_match(match, self.cache.get_timeline(mid), puuid))
            except NotReviewable as exc:
                log.debug("skipping %s: %s", mid, exc)
            if len(out) >= limit:
                break
        return out

    async def trends(self, riot_id: str | None = None, *, limit: int = 20) -> Trends:
        return find_trends(await self.reviews(riot_id, limit=limit))

    def champions(self) -> ChampionData | None:
        if not self._champions_tried:  # one download attempt per engine run
            self._champions_tried = True
            self._champions = ChampionData.load()
        return self._champions

    def knowledge(self) -> KnowledgeBase:
        if self._knowledge is None:
            self._knowledge = KnowledgeBase.load()
        return self._knowledge

    async def prep(
        self, champion: str, enemy: str, role: str | None = None, riot_id: str | None = None
    ) -> PrepCard:
        history: list[MatchReview] = []
        if riot_id or self.settings.riot_id:
            try:
                history = await self.reviews(riot_id, limit=50)
            except Exception as exc:  # prep still works without history
                log.info("prep without history: %s", exc)
        return build_prep(
            champion,
            enemy,
            role,
            champions=self.champions(),
            history=history,
            knowledge=self.knowledge(),
        )

    async def aclose(self) -> None:
        if self._riot is not None:
            await self._riot.aclose()


def summary_line(r: MatchReview) -> dict[str, Any]:
    return {
        "match_id": r.match_id,
        "champion": r.champion,
        "role": r.role,
        "win": r.win,
        "kda": r.kda,
        "focus": r.focus.headline if r.focus else None,
    }
