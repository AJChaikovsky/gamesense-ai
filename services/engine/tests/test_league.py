from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from gamesense.api.server import create_app
from gamesense.capture import FrameRingBuffer
from gamesense.engine import Engine
from gamesense.games import game_by_id
from gamesense.knowledge.index import KnowledgeBase
from gamesense.league import cli
from gamesense.league.cache import MatchCache
from gamesense.league.champions import ChampionData
from gamesense.league.narrate import narrate
from gamesense.league.prep import build_prep, normalise_role
from gamesense.league.review import NotReviewable, display_name, review_match
from gamesense.league.riot import RateLimiter, RiotClient, RiotError, split_riot_id
from gamesense.league.sample import make_sample_match, sample_puuid
from gamesense.league.service import LeagueService, LeagueSettings
from gamesense.league.trends import find_trends

CHAMPIONS = {
    "version": "16.24.1",
    "data": {
        "Ahri": {"name": "Ahri", "tags": ["Mage", "Assassin"], "stats": {"attackrange": 550}},
        "Zed": {"name": "Zed", "tags": ["Assassin"], "stats": {"attackrange": 125}},
        "Garen": {"name": "Garen", "tags": ["Fighter", "Tank"], "stats": {"attackrange": 175}},
        "MonkeyKing": {"name": "Wukong", "tags": ["Fighter"], "stats": {"attackrange": 175}},
    },
}


def _ids(review: Any) -> set[str]:
    return {f.id for f in review.findings}


# ------------------------------------------------------------------ policy


def test_league_never_gets_live_tips() -> None:
    assert game_by_id("league_of_legends").live_allowed is False


# ------------------------------------------------------------------ review


def test_rough_game_findings() -> None:
    match, timeline, puuid = make_sample_match(rough=True)
    r = review_match(match, timeline, puuid)
    assert (r.champion, r.role, r.opponent, r.win) == ("Ahri", "MIDDLE", "Zed", False)
    assert r.stats["cs_at_10"] == 52
    assert r.stats["gold_diff_14"] == -1120
    assert r.stats["deaths_before_14"] == 2
    assert {
        "early_deaths",
        "lane_lost",
        "farming",
        "vision",
        "kill_participation",
        "objective_deaths",
        "caught_out",
        "damage_good",
    } <= _ids(r)
    # improvements come first, biggest first, and each offers several options
    kinds = [f.kind for f in r.findings]
    assert kinds == sorted(kinds, key=lambda k: k != "improve")
    assert all(len(f.options) >= 2 for f in r.findings if f.kind == "improve")
    death = next(d for d in r.death_log if d.before_objective)
    assert (death.clock, death.before_objective) == ("26:05", "Dragon")
    first = r.death_log[0]
    assert first.ganked and first.assisters == ["Lee Sin"]
    caught = next(d for d in r.death_log if d.clock == "22:30")
    assert caught.enemy_side and caught.allies_near == 0


def test_clean_game_is_mostly_strengths() -> None:
    match, timeline, puuid = make_sample_match(rough=False)
    r = review_match(match, timeline, puuid)
    assert r.win and r.focus is None
    assert {"lane_won", "farming_good", "kill_participation_good", "survived"} <= _ids(r)


def test_review_without_timeline_still_works() -> None:
    match, _, puuid = make_sample_match()
    r = review_match(match, None, puuid)
    assert r.stats["cs_at_10"] is None and r.death_log == []
    assert "vision" in _ids(r)


def test_not_reviewable() -> None:
    match, timeline, puuid = make_sample_match()
    with pytest.raises(NotReviewable):
        review_match(match, timeline, "someone-else")
    remake = copy.deepcopy(match)
    remake["info"]["gameDuration"] = 200
    with pytest.raises(NotReviewable):
        review_match(remake, timeline, puuid)
    aram = copy.deepcopy(match)
    aram["info"]["mapId"] = 12
    with pytest.raises(NotReviewable):
        review_match(aram, timeline, puuid)


def test_old_matches_report_duration_in_ms() -> None:
    match, timeline, puuid = make_sample_match()
    old = copy.deepcopy(match)
    del old["info"]["gameEndTimestamp"]
    old["info"]["gameDuration"] = 1_880_000
    assert review_match(old, timeline, puuid).duration_min == pytest.approx(31.3)


def test_display_names() -> None:
    assert display_name("LeeSin") == "Lee Sin"
    assert display_name("MonkeyKing") == "Wukong"
    assert display_name("Kaisa") == "Kai'Sa"
    assert display_name("Ahri") == "Ahri"


# ------------------------------------------------------------------ trends and prep


def _reviews() -> list[Any]:
    rough = make_sample_match(rough=True)
    good = make_sample_match(rough=False)
    return [review_match(*rough), review_match(*rough), review_match(*good)]


def test_trends_find_repeated_habits() -> None:
    t = find_trends(_reviews())
    assert (t.games, t.wins) == (3, 1)
    behaviours = [h.behavior for h in t.habits]
    assert "Dies more than once in lane before 14:00" in behaviours
    assert all(h.evidence_count >= 2 and 0 < h.confidence <= 0.95 for h in t.habits)
    assert t.champions == {"Ahri": {"games": 3, "wins": 1}}
    assert t.averages["deaths_before_14"] == pytest.approx(1.33)
    json.dumps(t.to_dict())


def test_prep_card_uses_classes_history_and_knowledge() -> None:
    champs = ChampionData.from_json(CHAMPIONS)
    card = build_prep(
        "ahri",
        "zed",
        "mid",
        champions=champs,
        history=_reviews(),
        knowledge=KnowledgeBase.load(),
    )
    assert (card.champion, card.enemy, card.role) == ("Ahri", "Zed", "MIDDLE")
    assert any("assassin" in n for n in card.notes)
    assert any("out-range" in n for n in card.notes)
    assert len(card.options) >= 2
    assert card.focus == "Dies more than once in lane before 14:00"
    assert card.in_matchup is not None and card.in_matchup.games == 3
    assert card.in_matchup.wins == 1
    assert card.knowledge, "expected matchup snippets from the knowledge pack"
    text = card.to_text()
    assert "Ahri vs Zed (mid)" in text and "Options to consider" in text


def test_prep_works_offline_without_data() -> None:
    card = build_prep("Ahri", "Zed")
    assert card.role == "" and card.options == []
    assert "general notes" in card.notes[0]


def test_role_aliases_and_champion_lookup() -> None:
    assert normalise_role("ADC") == "BOTTOM" and normalise_role("sup") == "UTILITY"
    assert normalise_role("nonsense") == ""
    champs = ChampionData.from_json(CHAMPIONS)
    wukong = champs.find("wukong")
    assert wukong is not None and wukong.id == "MonkeyKing" and wukong.melee
    assert champs.find("Monkey King") is wukong


def test_champion_data_download_and_cache(tmp_path: Path) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path.endswith("versions.json"):
            return httpx.Response(200, json=["16.24.1", "16.23.1"])
        return httpx.Response(200, json=CHAMPIONS)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    data = ChampionData.load(tmp_path, client=client)
    assert data is not None and data.version == "16.24.1" and len(data) == 4
    assert (tmp_path / "16.24.1" / "champion.json").is_file()
    offline = ChampionData.load(tmp_path, offline=True)
    assert offline is not None and offline.find("Zed") is not None
    assert ChampionData.load(tmp_path / "empty", offline=True) is None


# ------------------------------------------------------------------ Riot client


async def test_rate_limiter_waits_for_the_window() -> None:
    now = [0.0]
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)
        now[0] += seconds

    limiter = RateLimiter([(2, 1.0), (3, 10.0)], clock=lambda: now[0], sleep=sleep)
    for _ in range(4):
        await limiter.acquire()
    assert slept == [pytest.approx(1.0), pytest.approx(9.0)]


def _riot(handler: Any, platform: str = "na1") -> RiotClient:
    async def no_sleep(_: float) -> None:
        return None

    return RiotClient(
        platform,
        "RGAPI-test",
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        limiter=RateLimiter([]),
        sleep=no_sleep,
    )


async def test_riot_routing_and_retry() -> None:
    seen: list[str] = []
    attempts = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(f"{request.url.host}{request.url.raw_path.decode()}")
        assert request.headers["X-Riot-Token"] == "RGAPI-test"
        if "accounts" in request.url.path:
            return httpx.Response(200, json={"puuid": "p1", "gameName": "Me", "tagLine": "OCE"})
        attempts["n"] += 1
        if attempts["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "1"})
        return httpx.Response(200, json=["OC1_1"])

    riot = _riot(handler, "oc1")
    assert (await riot.account_by_riot_id("Me Too#OCE"))["puuid"] == "p1"
    assert await riot.match_ids("p1", count=5, queue=420) == ["OC1_1"]
    await riot.aclose()
    # SEA platforms use asia for accounts and sea for matches; names are URL-encoded.
    assert seen[0] == "asia.api.riotgames.com/riot/account/v1/accounts/by-riot-id/Me%20Too/OCE"
    assert seen[-1].startswith("sea.api.riotgames.com/lol/match/v5/matches/by-puuid/p1/ids?")
    assert attempts["n"] == 2


async def test_riot_errors_are_explained() -> None:
    riot = _riot(lambda request: httpx.Response(403))
    with pytest.raises(RiotError, match="expire every 24 hours") as exc:
        await riot.match("NA1_1")
    assert exc.value.status == 403
    await riot.aclose()


def test_riot_needs_a_key_and_valid_inputs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with pytest.raises(RiotError, match="RIOT_API_KEY"):
        RiotClient("na1")
    with pytest.raises(ValueError):
        RiotClient("mars1", "key")
    assert split_riot_id("Faker#KR1") == ("Faker", "KR1")
    assert split_riot_id("a#b#c") == ("a#b", "c")
    with pytest.raises(ValueError):
        split_riot_id("NoTag")


# ------------------------------------------------------------------ service, cache, API


def _fake_riot_api() -> tuple[Any, list[str]]:
    rough, rough_tl, puuid = make_sample_match(rough=True)
    good, good_tl, _ = make_sample_match(rough=False)
    matches = {"NA1_5000000001": (rough, rough_tl), "NA1_5000000002": (good, good_tl)}
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        calls.append(path)
        if "by-riot-id" in path:
            return httpx.Response(200, json={"puuid": puuid})
        if path.endswith("/ids"):
            return httpx.Response(200, json=list(matches))
        mid = path.split("/")[5]
        match, timeline = matches[mid]
        return httpx.Response(200, json=timeline if path.endswith("/timeline") else match)

    return handler, calls


async def test_service_refresh_caches_and_reviews(tmp_path: Path) -> None:
    handler, calls = _fake_riot_api()
    svc = LeagueService(
        LeagueSettings("Me#NA1", "na1"), cache=MatchCache(tmp_path), riot=_riot(handler)
    )
    assert len(await svc.refresh(count=5)) == 2
    assert len(calls) == 6  # account, ids, 2 x (match + timeline)
    assert await svc.refresh(count=5) == []
    assert len(calls) == 7  # only the id list again: PUUID and matches are cached
    reviews = await svc.reviews()
    assert [r.match_id for r in reviews] == ["NA1_5000000001", "NA1_5000000002"]  # newest first
    trends = await svc.trends()
    assert trends.games == 2
    await svc.aclose()


def test_api_routes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("GAMESENSE_RIOT_ID", "Me#NA1")
    monkeypatch.setattr(
        ChampionData, "load", classmethod(lambda cls, *a, **k: cls.from_json(CHAMPIONS))
    )
    cache = MatchCache()
    cache.put_puuid("Me#NA1", sample_puuid(3))
    match, timeline, _ = make_sample_match()
    cache.put_match("NA1_5000000001", match)
    cache.put_timeline("NA1_5000000001", timeline)

    engine = Engine(FrameRingBuffer(capacity=5), None, heartbeat_interval=0.05)
    headers = {"x-gamesense-token": "t"}
    with TestClient(create_app(engine, "t")) as client:
        assert client.get("/league/status").status_code == 401
        status = client.get("/league/status", headers=headers).json()
        assert status["cached_matches"] == 1 and status["live_tips"] is False
        data = client.get("/league/reviews", headers=headers).json()
        assert data["reviews"][0]["champion"] == "Ahri"
        assert data["reviews"][0]["summary"].startswith("Loss on Ahri")
        assert data["trends"]["games"] == 1
        prep = client.get(
            "/league/prep",
            params={"champion": "Ahri", "enemy": "Zed", "role": "mid"},
            headers=headers,
        ).json()
        assert prep["enemy"] == "Zed" and prep["in_matchup"]["games"] == 1
        missing = client.post("/league/reviews/NA1_9/summary", headers=headers)
        assert missing.status_code == 404


# ------------------------------------------------------------------ narration and CLI


async def test_template_and_model_narration() -> None:
    match, timeline, puuid = make_sample_match()
    data = review_match(match, timeline, puuid).to_dict()
    template = await narrate("review", data)
    assert template.cost_usd == 0 and "Work on:" in template.text

    sent: dict[str, Any] = {}

    async def create(**kwargs: Any) -> Any:
        sent.update(kwargs)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=" Nice farming. "))],
            usage=SimpleNamespace(prompt_tokens=1500, completion_tokens=100),
        )

    fake = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    n = await narrate("review", data, "openai", client=fake)
    assert n.text == "Nice farming." and n.model == "gpt-5.6-luna"
    assert 0 < n.cost_usd < 0.001
    user = sent["messages"][1]["content"]
    assert "sample-puuid" not in user and "Zed" in user  # no IDs, champions only


def test_cli_sample_and_review_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["sample", "--out", str(tmp_path)]) == 0
    assert (
        cli.main(
            [
                "review-file",
                str(tmp_path / "sample_match.json"),
                "--timeline",
                str(tmp_path / "sample_timeline.json"),
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "LOSS Ahri mid vs Zed" in out and "try:" in out
    assert cli.main(["review-file", str(tmp_path / "sample_match.json"), "--puuid", "x"]) == 1
