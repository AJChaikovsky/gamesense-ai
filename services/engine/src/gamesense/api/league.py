"""Local API routes for League reviews and matchup prep (used by the dashboard).

Same per-launch token as the rest of the API. Reading reviews and prep makes no Riot
calls once matches are cached; ``POST /league/refresh`` downloads new ones, and an
AI summary is only written when the dashboard asks for one.
"""

from __future__ import annotations

import hmac
import os
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status

from ..league.narrate import WRITERS, NarrationError, narrate
from ..league.review import NotReviewable
from ..league.riot import QUEUES, RiotError
from ..league.service import LeagueService


def league_router(token: str, service: LeagueService | None = None) -> APIRouter:
    holder: dict[str, LeagueService] = {}

    def svc() -> LeagueService:
        if service is not None:
            return service
        if "svc" not in holder:
            holder["svc"] = LeagueService()
        return holder["svc"]

    async def check(x_gamesense_token: str | None = Header(default=None)) -> None:
        if x_gamesense_token is None or not hmac.compare_digest(token, x_gamesense_token):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid token")

    router = APIRouter(prefix="/league", dependencies=[Depends(check)])

    def fail(exc: Exception) -> HTTPException:
        if isinstance(exc, RiotError) and exc.status in (401, 403):
            return HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc))
        if isinstance(exc, RiotError) and exc.status == 404:
            return HTTPException(status.HTTP_404_NOT_FOUND, str(exc))
        if isinstance(exc, ValueError | NotReviewable):
            return HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))
        return HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc))

    @router.get("/status")
    async def league_status() -> dict[str, Any]:
        s = svc()
        return {
            "riot_id": s.settings.riot_id,
            "platform": s.settings.platform,
            "api_key_set": bool(os.environ.get("RIOT_API_KEY")),
            "cached_matches": len(s.cache.match_ids()),
            "live_tips": False,
            "policy": "Riot's developer policy rules out live advice for League, so GameSense "
            "reviews finished games and preps matchups before a game.",
        }

    @router.post("/refresh")
    async def refresh(
        count: int = Query(10, ge=1, le=50),
        queue: str = Query("ranked_solo"),
    ) -> dict[str, Any]:
        if queue not in (*QUEUES, "all"):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"unknown queue {queue!r}")
        try:
            new = await svc().refresh(count=count, queue=queue)
        except (RiotError, ValueError) as exc:
            raise fail(exc) from exc
        return {"new_matches": new}

    @router.get("/reviews")
    async def reviews(limit: int = Query(10, ge=1, le=50)) -> dict[str, Any]:
        from ..league.trends import find_trends

        try:
            items = await svc().reviews(limit=limit)
        except (RiotError, ValueError) as exc:
            raise fail(exc) from exc
        out = []
        for r in items:
            data = r.to_dict()
            data["summary"] = (await narrate("review", data)).text
            out.append(data)
        return {"reviews": out, "trends": find_trends(items).to_dict()}

    @router.post("/reviews/{match_id}/summary")
    async def summary(match_id: str, writer: str = Query("openai")) -> dict[str, Any]:
        if writer not in WRITERS:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"writer must be one of {WRITERS}")
        try:
            items = await svc().reviews(limit=50)
        except (RiotError, ValueError) as exc:
            raise fail(exc) from exc
        review = next((r for r in items if r.match_id == match_id), None)
        if review is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "no cached review for that match")
        try:
            n = await narrate("review", review.to_dict(), writer)
        except NarrationError as exc:
            raise fail(exc) from exc
        return {"text": n.text, "writer": n.writer, "model": n.model, "cost_usd": n.cost_usd}

    @router.get("/prep")
    async def prep(
        champion: str = Query(min_length=1, max_length=40),
        enemy: str = Query(min_length=1, max_length=40),
        role: str | None = Query(None, max_length=10),
    ) -> dict[str, Any]:
        card = await svc().prep(champion, enemy, role)
        data = card.to_dict()
        data["text"] = card.to_text()
        return data

    return router
