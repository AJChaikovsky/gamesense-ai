"""A small async client for the Riot Games API (Account-V1 and Match-V5).

Needs a key from https://developer.riotgames.com in ``RIOT_API_KEY``. Development
keys expire every 24 hours and allow 20 requests per second and 100 per two
minutes, so the client paces itself and honours ``Retry-After`` on 429s. Finished
matches never change, so callers should cache them (see ``cache.MatchCache``).
"""

from __future__ import annotations

import asyncio
import os
import time
from collections import deque
from collections.abc import Sequence
from typing import Any
from urllib.parse import quote

import httpx

# Platform routing values (summoner/league endpoints) -> regional routing values.
PLATFORM_TO_MATCH_REGION: dict[str, str] = {
    "na1": "americas",
    "br1": "americas",
    "la1": "americas",
    "la2": "americas",
    "euw1": "europe",
    "eun1": "europe",
    "tr1": "europe",
    "ru": "europe",
    "me1": "europe",
    "kr": "asia",
    "jp1": "asia",
    "oc1": "sea",
    "ph2": "sea",
    "sg2": "sea",
    "th2": "sea",
    "tw2": "sea",
    "vn2": "sea",
}
# Account-V1 is served from americas, europe and asia only.
_ACCOUNT_REGION = {"americas": "americas", "europe": "europe", "asia": "asia", "sea": "asia"}

# Summoner's Rift queues worth reviewing. ARAM, Arena and bots are skipped by default.
QUEUES: dict[str, int] = {
    "ranked_solo": 420,
    "ranked_flex": 440,
    "draft": 400,
    "quickplay": 490,
}
DEV_KEY_LIMITS: tuple[tuple[int, float], ...] = ((20, 1.0), (100, 120.0))


class RiotError(RuntimeError):
    """A Riot API call failed. ``status`` is the HTTP status, if there was one."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def split_riot_id(riot_id: str) -> tuple[str, str]:
    """'Faker#KR1' -> ('Faker', 'KR1')."""
    name, sep, tag = riot_id.strip().rpartition("#")
    if not sep or not name or not tag:
        raise ValueError(f"Riot ID must look like Name#TAG, got {riot_id!r}")
    return name, tag


def match_region(platform: str) -> str:
    try:
        return PLATFORM_TO_MATCH_REGION[platform.lower()]
    except KeyError as exc:
        known = ", ".join(sorted(PLATFORM_TO_MATCH_REGION))
        raise ValueError(f"unknown platform {platform!r}; use one of {known}") from exc


class RateLimiter:
    """Sliding-window limiter over several windows, e.g. 20/1s and 100/120s."""

    def __init__(
        self,
        limits: Sequence[tuple[int, float]] = DEV_KEY_LIMITS,
        *,
        clock: Any = time.monotonic,
        sleep: Any = asyncio.sleep,
    ) -> None:
        self._limits = list(limits)
        self._sent: deque[float] = deque()
        self._clock = clock
        self._sleep = sleep
        self._lock = asyncio.Lock()
        self._longest = max((w for _, w in self._limits), default=0.0)

    def _wait_needed(self, now: float) -> float:
        while self._sent and now - self._sent[0] >= self._longest:
            self._sent.popleft()
        wait = 0.0
        for count, window in self._limits:
            recent = [t for t in self._sent if now - t < window]
            if len(recent) >= count:
                wait = max(wait, window - (now - recent[-count]))
        return wait

    async def acquire(self) -> None:
        async with self._lock:
            while (wait := self._wait_needed(self._clock())) > 0:
                await self._sleep(wait)
            self._sent.append(self._clock())


class RiotClient:
    def __init__(
        self,
        platform: str,
        api_key: str | None = None,
        *,
        client: httpx.AsyncClient | None = None,
        limiter: RateLimiter | None = None,
        max_retries: int = 3,
        sleep: Any = asyncio.sleep,
    ) -> None:
        key = api_key or os.environ.get("RIOT_API_KEY", "")
        if not key:
            raise RiotError(
                "RIOT_API_KEY is not set. Get a development key at "
                "https://developer.riotgames.com and put it in .env"
            )
        self.platform = platform.lower()
        self.region = match_region(self.platform)
        self._key = key
        self._http = client or httpx.AsyncClient(timeout=10.0)
        self._limiter = limiter or RateLimiter()
        self._retries = max_retries
        self._sleep = sleep

    async def _get(self, host: str, path: str, params: dict[str, Any] | None = None) -> Any:
        url = f"https://{host}.api.riotgames.com{path}"
        for attempt in range(self._retries + 1):
            await self._limiter.acquire()
            try:
                resp = await self._http.get(url, params=params, headers={"X-Riot-Token": self._key})
            except httpx.HTTPError as exc:
                if attempt < self._retries:
                    await self._sleep(1.0 * (attempt + 1))
                    continue
                raise RiotError(f"Riot API connection error: {exc}") from exc
            if resp.status_code == 200:
                return resp.json()
            retryable = resp.status_code == 429 or resp.status_code >= 500
            if retryable and attempt < self._retries:
                retry_after = resp.headers.get("Retry-After")
                await self._sleep(float(retry_after) if retry_after else 2.0**attempt)
                continue
            raise RiotError(_explain(resp.status_code, path), resp.status_code)
        raise RiotError("Riot API retries exhausted")  # pragma: no cover

    async def account_by_riot_id(self, riot_id: str) -> dict[str, Any]:
        name, tag = split_riot_id(riot_id)
        path = f"/riot/account/v1/accounts/by-riot-id/{quote(name, safe='')}/{quote(tag, safe='')}"
        data: dict[str, Any] = await self._get(_ACCOUNT_REGION[self.region], path)
        return data

    async def match_ids(
        self, puuid: str, *, count: int = 10, queue: int | None = None, start: int = 0
    ) -> list[str]:
        params: dict[str, Any] = {"start": start, "count": max(1, min(count, 100))}
        if queue is not None:
            params["queue"] = queue
        ids: list[str] = await self._get(
            self.region, f"/lol/match/v5/matches/by-puuid/{puuid}/ids", params
        )
        return ids

    async def match(self, match_id: str) -> dict[str, Any]:
        data: dict[str, Any] = await self._get(self.region, f"/lol/match/v5/matches/{match_id}")
        return data

    async def timeline(self, match_id: str) -> dict[str, Any]:
        data: dict[str, Any] = await self._get(
            self.region, f"/lol/match/v5/matches/{match_id}/timeline"
        )
        return data

    async def aclose(self) -> None:
        await self._http.aclose()


def _explain(status: int, path: str) -> str:
    if status in (401, 403):
        return (
            f"Riot API refused the key ({status}). Development keys expire every 24 hours: "
            "regenerate it at https://developer.riotgames.com"
        )
    if status == 404:
        return f"Riot API found nothing at {path} (404). Check the Riot ID and platform."
    if status == 429:
        return "Riot API rate limit reached (429). Try again in a couple of minutes."
    return f"Riot API error {status} for {path}"
