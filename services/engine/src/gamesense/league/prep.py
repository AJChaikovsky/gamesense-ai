"""Pre-game matchup prep: static notes to read in champion select or the loading screen.

Riot allows overlays and tools that show static information available before a game,
and training tools built on the player's own match history. Prep uses only:

- the two champions' Riot classes and attack range (Data Dragon),
- general matchup knowledge from ``knowledge/league_of_legends/``,
- the player's own reviewed games (their record on the champion and in the matchup,
  and the habit they're working on).

It never looks up other players, and it offers options rather than a game plan.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from ..knowledge.index import KnowledgeBase
from .champions import Champion, ChampionData
from .review import ROLE_NAMES, MatchReview
from .trends import find_trends

GAME_ID = "league_of_legends"
ROLE_ALIASES: dict[str, str] = {
    "top": "TOP",
    "jungle": "JUNGLE",
    "jg": "JUNGLE",
    "mid": "MIDDLE",
    "middle": "MIDDLE",
    "bot": "BOTTOM",
    "adc": "BOTTOM",
    "bottom": "BOTTOM",
    "support": "UTILITY",
    "sup": "UTILITY",
    "utility": "UTILITY",
}

# What to expect from each enemy class, with options to consider. Keyed by Riot's tags.
CLASS_NOTES: dict[str, tuple[str, list[str]]] = {
    "Assassin": (
        "Assassins look for a level spike or a lone target to burst.",
        [
            "Respect their first all-in level (often 3 or 6) and keep health above burst range.",
            "Ping when they leave lane so your side lanes aren't caught alone.",
            "A defensive component or stopwatch-style item can blunt their burst.",
        ],
    ),
    "Fighter": (
        "Fighters win extended trades and get stronger the longer a fight lasts.",
        [
            "Take short trades and step back before their sustain or passive kicks in.",
            "Kite backward when they commit; their damage drops off if they can't stick.",
            "Anti-heal helps if they heal a lot through items or abilities.",
        ],
    ),
    "Mage": (
        "Mages poke and zone with abilities on cooldowns.",
        [
            "Trade right after they use their main damage or crowd-control spell.",
            "Stand behind your minions to block skillshots.",
            "Magic resist early, such as a Null-Magic Mantle, can make the lane playable.",
        ],
    ),
    "Marksman": (
        "Marksmen deal steady auto-attack damage and get stronger with items.",
        [
            "Punish them when they walk up to last hit.",
            "Look for engages when their movement spell or flash is down.",
            "Armor items are efficient against them as the game goes on.",
        ],
    ),
    "Tank": (
        "Tanks are hard to kill and set up fights with crowd control.",
        [
            "Farm freely and scale, since they rarely kill you alone.",
            "Percent-health or armor/magic penetration items help later.",
            "Watch for their engage cooldown before stepping forward.",
        ],
    ),
    "Support": (
        "Enchanters and catchers support their carry with shields, heals or picks.",
        [
            "Stay behind minions against hook and root skillshots.",
            "Anti-heal helps against heavy healing and shielding.",
            "Trade when their key spell is on cooldown.",
        ],
    ),
}


@dataclass(slots=True)
class MatchupHistory:
    games: int
    wins: int
    avg_gold_diff_14: float | None
    common_issue: str | None


@dataclass(slots=True)
class PrepCard:
    champion: str
    enemy: str
    role: str
    headline: str
    notes: list[str]
    options: list[str]
    focus: str | None  # the habit to work on this game, from the player's own history
    on_champion: MatchupHistory | None
    in_matchup: MatchupHistory | None
    knowledge: list[str] = field(default_factory=list)
    patch: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["role_name"] = ROLE_NAMES.get(self.role, self.role.lower())
        return data

    def to_text(self) -> str:
        lines = [f"{self.champion} vs {self.enemy} ({ROLE_NAMES.get(self.role, '?')})", ""]
        lines.append(self.headline)
        lines += [f"- {n}" for n in self.notes]
        if self.options:
            lines += ["", "Options to consider:"] + [f"- {o}" for o in self.options]
        if self.focus:
            lines += ["", f"Your focus this game: {self.focus}"]
        for label, hist in (("On", self.on_champion), ("Against", self.in_matchup)):
            if hist and hist.games:
                name = self.champion if label == "On" else self.enemy
                line = (
                    f"{label} {name}: {hist.wins}W {hist.games - hist.wins}L in your reviewed games"
                )
                if hist.avg_gold_diff_14 is not None:
                    line += f", {hist.avg_gold_diff_14:+.0f} gold at 14:00 on average"
                if hist.common_issue:
                    line += f". Most common issue: {hist.common_issue}"
                lines.append(line)
        if self.knowledge:
            lines += ["", "From the knowledge pack:"] + [f"- {k}" for k in self.knowledge]
        return "\n".join(lines)


def normalise_role(role: str | None) -> str:
    if not role:
        return ""
    value = ROLE_ALIASES.get(role.strip().lower(), role.strip().upper())
    return value if value in ROLE_NAMES else ""


def _history(reviews: Sequence[MatchReview]) -> MatchupHistory | None:
    if not reviews:
        return None
    diffs = [r.stats.get("gold_diff_14") for r in reviews]
    nums = [float(d) for d in diffs if isinstance(d, int | float)]
    issues: Counter[str] = Counter()
    headline: dict[str, str] = {}
    for f in (f for r in reviews for f in r.findings if f.kind == "improve"):
        issues[f.id] += 1
        headline.setdefault(f.id, f.headline)
    common = headline[issues.most_common(1)[0][0]] if issues else None
    return MatchupHistory(
        games=len(reviews),
        wins=sum(r.win for r in reviews),
        avg_gold_diff_14=round(sum(nums) / len(nums)) if nums else None,
        common_issue=common,
    )


def _range_notes(me: Champion | None, enemy: Champion | None) -> tuple[list[str], list[str]]:
    if me is None or enemy is None:
        return [], []
    if me.melee and not enemy.melee:
        return (
            [f"You're melee against a ranged champion ({enemy.attack_range} range)."],
            [
                "Expect poke while you last hit; take trades when they step up for a minion.",
                "Consider all-ins at your level spikes rather than trading evenly.",
            ],
        )
    if not me.melee and enemy.melee:
        return (
            [f"You out-range {enemy.name} ({me.attack_range} vs {enemy.attack_range})."],
            [
                "Auto-attack them when they walk up to last hit.",
                "Keep your escape or crowd control for when they commit.",
            ],
        )
    return [], []


def build_prep(
    champion: str,
    enemy: str,
    role: str | None = None,
    *,
    champions: ChampionData | None = None,
    history: Sequence[MatchReview] = (),
    knowledge: KnowledgeBase | None = None,
) -> PrepCard:
    me_c = champions.find(champion) if champions else None
    en_c = champions.find(enemy) if champions else None
    my_name = me_c.name if me_c else champion
    en_name = en_c.name if en_c else enemy
    role_id = normalise_role(role)

    notes: list[str] = []
    options: list[str] = []
    if en_c is not None and en_c.primary in CLASS_NOTES:
        note, opts = CLASS_NOTES[en_c.primary]
        article = "an" if en_c.primary[0] in "AEIOU" else "a"
        notes.append(f"{en_name} is {article} {en_c.primary.lower()}. {note}")
        options += opts[:2]
    range_notes, range_opts = _range_notes(me_c, en_c)
    notes += range_notes
    options += range_opts
    if en_c is None:
        notes.append(f"No champion data for {en_name} (offline?), so these are general notes only.")

    def same(a: str, b: str) -> bool:
        return a.lower().replace(" ", "") == b.lower().replace(" ", "")

    on_champ = [r for r in history if same(r.champion, my_name) or same(r.champion, champion)]
    in_matchup = [
        r for r in history if r.opponent and (same(r.opponent, en_name) or same(r.opponent, enemy))
    ]
    focus = None
    if history:
        trends = find_trends(history)
        if trends.habits:
            focus = trends.habits[0].behavior

    snippets: list[str] = []
    if knowledge is not None:
        terms = [ROLE_NAMES.get(role_id, ""), "lane", "matchup"]
        if en_c is not None:
            terms += [t.lower() for t in en_c.tags]
            terms.append("ranged" if not en_c.melee else "melee")
        snippets = knowledge.for_situation(GAME_ID, terms, limit=2, max_chars=600)

    headline = (
        f"{my_name} into {en_name}: what to expect"
        if en_c is not None
        else f"{my_name} into {en_name}"
    )
    return PrepCard(
        champion=my_name,
        enemy=en_name,
        role=role_id,
        headline=headline,
        notes=notes,
        options=options,
        focus=focus,
        on_champion=_history(on_champ),
        in_matchup=_history(in_matchup),
        knowledge=snippets,
        patch=champions.version if champions else None,
    )
