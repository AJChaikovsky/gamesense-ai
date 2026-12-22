"""League of Legends reviews and matchup prep.

    uv run gamesense-league review --riot-id "Name#TAG" --platform na1   # last 5 ranked games
    uv run gamesense-league review --count 10 --queue all --summary openai
    uv run gamesense-league habits                                      # from cached games only
    uv run gamesense-league prep Ahri Zed --role mid                    # before a game
    uv run gamesense-league sample --out /tmp/lol                       # synthetic games
    uv run gamesense-league review-file /tmp/lol/sample_match.json \\
        --timeline /tmp/lol/sample_timeline.json

Needs RIOT_API_KEY (from https://developer.riotgames.com) to download matches.
GAMESENSE_RIOT_ID and GAMESENSE_LOL_PLATFORM save typing the Riot ID and platform.
Summaries default to the free offline template; --summary openai|anthropic|google
asks a cheap model to word it (a fraction of a cent per game).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from ..config import load_env_file
from .narrate import WRITERS, NarrationError, narrate
from .review import ROLE_NAMES, MatchReview, NotReviewable, review_match
from .riot import QUEUES, RiotError
from .sample import ME, make_sample_match, sample_puuid
from .service import LeagueService, LeagueSettings
from .trends import Trends, find_trends


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="gamesense-league", description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def player(p: argparse.ArgumentParser) -> None:
        p.add_argument("--riot-id", help="Name#TAG (default: GAMESENSE_RIOT_ID)")
        p.add_argument("--platform", help="na1, euw1, kr, ... (default: GAMESENSE_LOL_PLATFORM)")
        p.add_argument("--json", action="store_true", help="print JSON instead of text")

    p_review = sub.add_parser("review", help="download and review your latest matches")
    player(p_review)
    p_review.add_argument("--count", type=int, default=5)
    p_review.add_argument("--queue", choices=[*QUEUES, "all"], default="ranked_solo")
    p_review.add_argument("--summary", choices=WRITERS, default="template")
    p_review.add_argument("--model", help="model for --summary (default: the cheap one)")
    p_review.add_argument("--offline", action="store_true", help="only use cached matches")

    p_habits = sub.add_parser("habits", help="habits across your cached matches")
    player(p_habits)
    p_habits.add_argument("--limit", type=int, default=20)

    p_prep = sub.add_parser("prep", help="matchup notes before a game")
    player(p_prep)
    p_prep.add_argument("champion")
    p_prep.add_argument("enemy")
    p_prep.add_argument("--role", help="top, jungle, mid, bot or support")
    p_prep.add_argument("--summary", choices=WRITERS, default="template")
    p_prep.add_argument("--model")

    p_file = sub.add_parser("review-file", help="review a saved Match-V5 JSON file")
    p_file.add_argument("match", type=Path)
    p_file.add_argument("--timeline", type=Path)
    p_file.add_argument("--puuid", help="whose game to review (default: the sample player)")
    p_file.add_argument("--json", action="store_true")
    p_file.add_argument("--summary", choices=WRITERS, default="template")
    p_file.add_argument("--model")

    p_sample = sub.add_parser("sample", help="write a synthetic match to try review-file")
    p_sample.add_argument("--out", type=Path, default=Path("."))
    return parser.parse_args(argv)


def format_review(r: MatchReview, summary: str | None = None) -> str:
    s = r.stats
    result = "WIN " if r.win else "LOSS"
    vs = f" vs {r.opponent}" if r.opponent else ""
    lines = [
        f"{result} {r.champion} {ROLE_NAMES.get(r.role, '')}{vs}  {r.kda}  "
        f"{r.duration_min:.0f} min  patch {r.patch}  ({r.match_id})"
    ]
    nums = [
        f"CS/min {s['cs_per_min']}",
        f"CS@10 {s['cs_at_10']}" if s.get("cs_at_10") is not None else "",
        f"gold@14 {s['gold_diff_14']:+}" if isinstance(s.get("gold_diff_14"), int) else "",
        f"vision/min {s['vision_per_min']}",
        f"KP {round(kp * 100)}%" if isinstance(kp := s.get("kill_participation"), float) else "",
    ]
    lines.append("  " + "  ".join(n for n in nums if n))
    if summary:
        lines.append(f"  {summary}")
    for f in r.findings:
        mark = "+" if f.kind == "strength" else "!"
        lines.append(f"  {mark} {f.headline}")
        lines += [f"      {e}" for e in f.evidence[:4]]
        lines += [f"      try: {o}" for o in f.options]
    return "\n".join(lines)


def format_trends(t: Trends) -> str:
    if not t.games:
        return "No reviewed games yet."
    lines = [f"Last {t.games} games: {t.wins}W {t.games - t.wins}L"]
    avg = {k: v for k, v in t.averages.items() if v is not None}
    lines.append("  averages: " + ", ".join(f"{k} {v}" for k, v in avg.items()))
    for h in t.habits:
        lines.append(f"  ! {h.behavior} ({h.evidence_count} of {t.games} games)")
    for s in t.strengths:
        lines.append(f"  + {s}")
    return "\n".join(lines)


async def _review(args: argparse.Namespace, svc: LeagueService) -> int:
    if not args.offline:
        new = await svc.refresh(args.riot_id, count=args.count, queue=args.queue)
        print(f"Downloaded {len(new)} new match(es).", file=sys.stderr)
    reviews = await svc.reviews(args.riot_id, limit=args.count)
    out: list[dict[str, Any]] = []
    for r in reviews:
        n = await narrate("review", r.to_dict(), args.summary, args.model)
        if args.json:
            out.append({**r.to_dict(), "summary": n.text, "summary_cost_usd": n.cost_usd})
        else:
            print(format_review(r, n.text) + "\n")
    trends = find_trends(reviews)
    if args.json:
        print(json.dumps({"reviews": out, "trends": trends.to_dict()}, indent=2))
    else:
        print(format_trends(trends))
    return 0


async def _run(args: argparse.Namespace) -> int:
    if args.command == "sample":
        args.out.mkdir(parents=True, exist_ok=True)
        for rough, name in ((True, "sample"), (False, "sample_good")):
            sample_m, sample_tl, puuid = make_sample_match(rough=rough)
            (args.out / f"{name}_match.json").write_text(json.dumps(sample_m), "utf-8")
            (args.out / f"{name}_timeline.json").write_text(json.dumps(sample_tl), "utf-8")
        print(f"Wrote synthetic matches to {args.out} (reviewed player: {puuid})")
        return 0
    if args.command == "review-file":
        match = json.loads(args.match.read_text("utf-8"))
        timeline = json.loads(args.timeline.read_text("utf-8")) if args.timeline else None
        puuid = args.puuid or sample_puuid(ME)
        r = review_match(match, timeline, puuid)
        n = await narrate("review", r.to_dict(), args.summary, args.model)
        if args.json:
            print(json.dumps({**r.to_dict(), "summary": n.text}, indent=2))
        else:
            print(format_review(r, n.text))
        return 0

    settings = LeagueSettings.from_env()
    if args.platform:
        settings.platform = args.platform
    svc = LeagueService(settings)
    try:
        if args.command == "review":
            return await _review(args, svc)
        if args.command == "habits":
            t = await svc.trends(args.riot_id, limit=args.limit)
            print(json.dumps(t.to_dict(), indent=2) if args.json else format_trends(t))
            return 0
        card = await svc.prep(args.champion, args.enemy, args.role, args.riot_id)
        if args.json:
            print(json.dumps(card.to_dict(), indent=2))
        else:
            print(card.to_text())
            if args.summary != "template":
                n = await narrate("prep", card.to_dict(), args.summary, args.model)
                print(f"\n{n.text}")
        return 0
    finally:
        await svc.aclose()


def main(argv: list[str] | None = None) -> int:
    load_env_file()
    args = parse_args(argv)
    try:
        return asyncio.run(_run(args))
    except (RiotError, NotReviewable, NarrationError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
