"""Habits across several reviewed matches: what keeps coming up, and averages."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from statistics import mean
from typing import Any

from gamesense_contracts import HabitObservation

from .review import MatchReview

HABIT_SHARE = 0.4  # a finding is a habit when it shows up in at least 40% of games...
HABIT_MIN_GAMES = 2  # ...and in at least two of them


@dataclass(slots=True)
class Trends:
    games: int
    wins: int
    habits: list[HabitObservation]
    strengths: list[str]
    averages: dict[str, float | None]
    champions: dict[str, dict[str, int]] = field(default_factory=dict)  # name -> {games, wins}

    def to_dict(self) -> dict[str, Any]:
        return {
            "games": self.games,
            "wins": self.wins,
            "habits": [h.model_dump() for h in self.habits],
            "strengths": self.strengths,
            "averages": self.averages,
            "champions": self.champions,
        }


def _avg(values: Sequence[Any]) -> float | None:
    nums = [float(v) for v in values if isinstance(v, int | float)]
    return round(mean(nums), 2) if nums else None


def find_trends(reviews: Sequence[MatchReview], *, label: str = "league") -> Trends:
    n = len(reviews)
    improve: Counter[str] = Counter()
    strong: Counter[str] = Counter()
    examples: dict[str, list[str]] = {}
    headlines: dict[str, str] = {}
    skills: dict[str, str] = {}
    for r in reviews:
        for f in r.findings:
            if f.kind == "improve":
                improve[f.id] += 1
                skills[f.id] = f.skill
                headlines.setdefault(f.id, f.headline)
                examples.setdefault(f.id, []).append(f"{r.champion} {r.match_id}: {f.headline}")
            else:
                strong[f.id] += 1
                headlines.setdefault(f.id, f.headline)

    habits = [
        HabitObservation(
            skill=skills[fid],
            behavior=_HABIT_TEXT.get(fid, headlines[fid]),
            session_id=f"{label}:last-{n}",
            evidence=examples[fid][:5],
            evidence_count=count,
            confidence=round(min(0.95, 0.4 + 0.5 * count / n), 2),
        )
        for fid, count in improve.most_common()
        if count >= HABIT_MIN_GAMES and count / n >= HABIT_SHARE
    ]
    strengths = [
        f"{_STRENGTH_TEXT.get(fid, headlines[fid])} ({count} of {n} games)"
        for fid, count in strong.most_common()
        if count >= HABIT_MIN_GAMES and count / n >= HABIT_SHARE
    ]
    champions: dict[str, dict[str, int]] = {}
    for r in reviews:
        c = champions.setdefault(r.champion, {"games": 0, "wins": 0})
        c["games"] += 1
        c["wins"] += int(r.win)
    return Trends(
        games=n,
        wins=sum(r.win for r in reviews),
        habits=habits,
        strengths=strengths,
        averages={
            "cs_per_min": _avg([r.stats.get("cs_per_min") for r in reviews if r.role != "UTILITY"]),
            "cs_at_10": _avg([r.stats.get("cs_at_10") for r in reviews if r.role != "UTILITY"]),
            "deaths": _avg([r.deaths for r in reviews]),
            "deaths_before_14": _avg([r.stats.get("deaths_before_14") for r in reviews]),
            "gold_diff_14": _avg([r.stats.get("gold_diff_14") for r in reviews]),
            "vision_per_min": _avg([r.stats.get("vision_per_min") for r in reviews]),
            "kill_participation": _avg([r.stats.get("kill_participation") for r in reviews]),
        },
        champions=champions,
    )


_HABIT_TEXT = {
    "early_deaths": "Dies more than once in lane before 14:00",
    "lane_lost": "Falls behind the lane opponent by 14:00",
    "farming": "Farms below target for the role",
    "vision": "Buys few control wards and places little vision",
    "kill_participation": "Misses many of the team's fights",
    "objective_deaths": "Dies shortly before the enemy takes an objective",
    "caught_out": "Gets caught alone on the enemy side after laning",
    "damage_low": "Deals a low share of the team's damage as a carry",
}
_STRENGTH_TEXT = {
    "lane_won": "Wins lane",
    "farming_good": "Farms well",
    "kill_participation_good": "Shows up for fights",
    "damage_good": "Carries the team's damage",
    "survived": "Stays alive",
}
