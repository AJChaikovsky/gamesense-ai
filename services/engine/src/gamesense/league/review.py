"""Turns one finished Match-V5 match and its timeline into a coaching review.

Everything here is plain arithmetic over Riot's data, so a review is free, instant
and repeatable. A model is only used (optionally) to word the summary; see
``narrate.py``. Per Riot's policy each improvement comes with several options to
consider rather than a single instruction.

The benchmarks are rough, role-aware rules of thumb for solo queue, not hard truths.
They live in ``BENCHMARKS`` so they're easy to tune against real games.
"""

from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

Role = Literal["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY", ""]
ROLE_NAMES: dict[str, str] = {
    "TOP": "top",
    "JUNGLE": "jungle",
    "MIDDLE": "mid",
    "BOTTOM": "bot",
    "UTILITY": "support",
    "": "unknown role",
}
EPIC_MONSTERS: dict[str, str] = {
    "DRAGON": "Dragon",
    "BARON_NASHOR": "Baron",
    "RIFTHERALD": "Rift Herald",
    "HORDE": "Void Grubs",
    "ATAKHAN": "Atakhan",
}
MAP_SIZE = 14820  # Summoner's Rift coordinates run from about 0 to 14820 on both axes
NEAR_UNITS = 2500  # "an ally was nearby" radius, in game units
LANING_ENDS_MIN = 14.0
OBJECTIVE_WINDOW_S = 90  # a death this long before an enemy objective counts against it


@dataclass(frozen=True, slots=True)
class Benchmark:
    cs_per_min_good: float
    cs_per_min_low: float
    cs_at_10_good: int
    cs_at_10_low: int
    vision_per_min_low: float
    kill_participation_low: float
    early_deaths_flag: int


BENCHMARKS: dict[str, Benchmark] = {
    "TOP": Benchmark(7.5, 5.5, 75, 55, 0.5, 0.30, 2),
    "JUNGLE": Benchmark(6.5, 4.8, 60, 45, 0.7, 0.45, 2),
    "MIDDLE": Benchmark(7.5, 5.5, 75, 55, 0.5, 0.40, 2),
    "BOTTOM": Benchmark(8.0, 6.0, 75, 58, 0.5, 0.40, 2),
    "UTILITY": Benchmark(0.0, 0.0, 0, 0, 1.5, 0.45, 3),
    "": Benchmark(7.0, 5.0, 70, 50, 0.5, 0.35, 2),
}


class NotReviewable(ValueError):
    """The match can't be reviewed (remake, wrong mode, player not in it)."""


@dataclass(slots=True)
class Death:
    minute: float
    killer: str  # champion name, or "Minions/Turret/Monster"
    assisters: list[str]
    ganked: bool  # the enemy jungler took part
    allies_near: int  # approximate, from the nearest one-minute frame
    enemy_side: bool
    x: int
    y: int
    before_objective: str | None = None  # e.g. "Dragon" if the enemy took one soon after

    @property
    def clock(self) -> str:
        return _clock(self.minute)


@dataclass(slots=True)
class Finding:
    id: str
    skill: str  # laning, farming, vision, objectives, positioning, teamfighting, survival
    kind: Literal["strength", "improve"]
    severity: int  # 1 small .. 3 biggest; strengths use it for ordering too
    headline: str
    evidence: list[str] = field(default_factory=list)
    options: list[str] = field(default_factory=list)  # things to try, never a single order


@dataclass(slots=True)
class MatchReview:
    match_id: str
    queue_id: int
    patch: str
    started_at: int  # epoch ms
    duration_min: float
    champion: str
    role: str
    win: bool
    kills: int
    deaths: int
    assists: int
    opponent: str | None
    stats: dict[str, float | int | None]
    death_log: list[Death]
    findings: list[Finding]

    @property
    def focus(self) -> Finding | None:
        improve = [f for f in self.findings if f.kind == "improve"]
        return improve[0] if improve else None

    @property
    def kda(self) -> str:
        return f"{self.kills}/{self.deaths}/{self.assists}"

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["kda"] = self.kda
        data["role_name"] = ROLE_NAMES.get(self.role, self.role.lower())
        data["focus"] = self.focus.id if self.focus else None
        for d, death in zip(data["death_log"], self.death_log, strict=True):
            d["clock"] = death.clock
        return data


# --------------------------------------------------------------------------- helpers


def _clock(minute: float) -> str:
    total = round(minute * 60)
    return f"{total // 60}:{total % 60:02d}"


def _duration_seconds(info: dict[str, Any]) -> float:
    duration = float(info.get("gameDuration", 0) or 0)
    # Before patch 11.20 gameDuration was in milliseconds and gameEndTimestamp was absent.
    if "gameEndTimestamp" not in info and duration > 20_000:
        duration /= 1000
    return duration


def _patch(version: str) -> str:
    parts = version.split(".")
    return ".".join(parts[:2]) if len(parts) >= 2 else version


def _pid(participant: dict[str, Any], index: int) -> int:
    return int(participant.get("participantId") or index + 1)


def _frame_at(frames: list[dict[str, Any]], minute: float) -> dict[str, Any] | None:
    if not frames:
        return None
    index = min(max(round(minute), 0), len(frames) - 1)
    return frames[index]


def _pframe(frame: dict[str, Any] | None, pid: int) -> dict[str, Any]:
    if frame is None:
        return {}
    pf: dict[str, Any] = frame.get("participantFrames", {}).get(str(pid), {})
    return pf


def _cs(pf: dict[str, Any]) -> int:
    return int(pf.get("minionsKilled", 0) or 0) + int(pf.get("jungleMinionsKilled", 0) or 0)


def _enemy_side(team_id: int, x: float, y: float) -> bool:
    # Blue (100) base is bottom-left at (0, 0). Leave a margin around the river.
    margin = MAP_SIZE * 0.08
    if team_id == 100:
        return x + y > MAP_SIZE + margin
    return x + y < MAP_SIZE - margin


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


# Match-V5 gives champion ids ("MonkeyKing", "KSante"); show players the real names.
_DISPLAY_NAMES = {
    "MonkeyKing": "Wukong", "Kaisa": "Kai'Sa", "Khazix": "Kha'Zix", "Chogath": "Cho'Gath",
    "Velkoz": "Vel'Koz", "KogMaw": "Kog'Maw", "RekSai": "Rek'Sai", "KSante": "K'Sante",
    "Belveth": "Bel'Veth", "Nunu": "Nunu & Willump", "DrMundo": "Dr. Mundo",
    "Renata": "Renata Glasc", "JarvanIV": "Jarvan IV", "FiddleSticks": "Fiddlesticks",
}  # fmt: skip


def display_name(champion_id: str) -> str:
    if champion_id in _DISPLAY_NAMES:
        return _DISPLAY_NAMES[champion_id]
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", champion_id)


def _pct(value: float) -> str:
    return f"{round(value * 100)}%"


# --------------------------------------------------------------------------- review


def review_match(match: dict[str, Any], timeline: dict[str, Any] | None, puuid: str) -> MatchReview:
    info = match.get("info") or {}
    participants: list[dict[str, Any]] = info.get("participants") or []
    me_index = next((i for i, p in enumerate(participants) if p.get("puuid") == puuid), None)
    if me_index is None:
        raise NotReviewable("this player isn't in that match")
    if info.get("mapId") not in (None, 11):
        raise NotReviewable("only Summoner's Rift games are reviewed")
    duration_s = _duration_seconds(info)
    if duration_s < 300 or participants[me_index].get("gameEndedInEarlySurrender"):
        raise NotReviewable("remakes aren't reviewed")

    me = participants[me_index]
    my_pid = _pid(me, me_index)
    team = int(me.get("teamId", 100))
    role: str = me.get("teamPosition") or me.get("individualPosition") or ""
    if role not in BENCHMARKS:
        role = ""
    by_pid = {_pid(p, i): p for i, p in enumerate(participants)}
    allies = [pid for pid, p in by_pid.items() if p.get("teamId") == team and pid != my_pid]
    enemies = [pid for pid, p in by_pid.items() if p.get("teamId") != team]
    opp_pid = next(
        (pid for pid in enemies if role and by_pid[pid].get("teamPosition") == role), None
    )
    enemy_jg = next((pid for pid in enemies if by_pid[pid].get("teamPosition") == "JUNGLE"), None)

    minutes = duration_s / 60
    cs_total = int(me.get("totalMinionsKilled", 0) or 0) + int(
        me.get("neutralMinionsKilled", 0) or 0
    )
    team_kills = sum(int(by_pid[p].get("kills", 0) or 0) for p in (*allies, my_pid))
    team_damage = sum(
        int(by_pid[p].get("totalDamageDealtToChampions", 0) or 0) for p in (*allies, my_pid)
    )
    kills, deaths, assists = (int(me.get(k, 0) or 0) for k in ("kills", "deaths", "assists"))
    stats: dict[str, float | int | None] = {
        "cs": cs_total,
        "cs_per_min": round(cs_total / minutes, 1),
        "gold_per_min": round(int(me.get("goldEarned", 0) or 0) / minutes),
        "vision_score": int(me.get("visionScore", 0) or 0),
        "vision_per_min": round(int(me.get("visionScore", 0) or 0) / minutes, 2),
        "control_wards": int(me.get("visionWardsBoughtInGame", 0) or 0),
        "wards_placed": int(me.get("wardsPlaced", 0) or 0),
        "kill_participation": round((kills + assists) / team_kills, 2) if team_kills else None,
        "damage_share": (
            round(int(me.get("totalDamageDealtToChampions", 0) or 0) / team_damage, 2)
            if team_damage
            else None
        ),
        "cs_at_10": None,
        "cs_diff_10": None,
        "gold_diff_10": None,
        "gold_diff_14": None,
        "xp_diff_14": None,
        "deaths_before_14": None,
    }

    frames: list[dict[str, Any]] = (timeline or {}).get("info", {}).get("frames") or []
    death_log: list[Death] = []
    if frames:
        f10, f14 = _frame_at(frames, 10), _frame_at(frames, LANING_ENDS_MIN)
        if minutes >= 10:
            stats["cs_at_10"] = _cs(_pframe(f10, my_pid))
        if opp_pid is not None:
            if minutes >= 10:
                stats["cs_diff_10"] = _cs(_pframe(f10, my_pid)) - _cs(_pframe(f10, opp_pid))
                stats["gold_diff_10"] = int(_pframe(f10, my_pid).get("totalGold", 0)) - int(
                    _pframe(f10, opp_pid).get("totalGold", 0)
                )
            if minutes >= LANING_ENDS_MIN:
                stats["gold_diff_14"] = int(_pframe(f14, my_pid).get("totalGold", 0)) - int(
                    _pframe(f14, opp_pid).get("totalGold", 0)
                )
                stats["xp_diff_14"] = int(_pframe(f14, my_pid).get("xp", 0)) - int(
                    _pframe(f14, opp_pid).get("xp", 0)
                )
        death_log = _deaths(frames, by_pid, my_pid, team, allies, enemy_jg)
        stats["deaths_before_14"] = sum(1 for d in death_log if d.minute < LANING_ENDS_MIN)

    review = MatchReview(
        match_id=str(match.get("metadata", {}).get("matchId", "")),
        queue_id=int(info.get("queueId", 0) or 0),
        patch=_patch(str(info.get("gameVersion", ""))),
        started_at=int(info.get("gameStartTimestamp", 0) or 0),
        duration_min=round(minutes, 1),
        champion=display_name(str(me.get("championName", "?"))),
        role=role,
        win=bool(me.get("win")),
        kills=kills,
        deaths=deaths,
        assists=assists,
        opponent=(
            display_name(str(by_pid[opp_pid].get("championName"))) if opp_pid is not None else None
        ),
        stats=stats,
        death_log=death_log,
        findings=[],
    )
    review.findings = _findings(review, BENCHMARKS[role])
    return review


def _deaths(
    frames: list[dict[str, Any]],
    by_pid: dict[int, dict[str, Any]],
    my_pid: int,
    team: int,
    allies: list[int],
    enemy_jg: int | None,
) -> list[Death]:
    events = [e for f in frames for e in f.get("events", [])]
    enemy_objectives = [
        (int(e["timestamp"]), EPIC_MONSTERS[e["monsterType"]])
        for e in events
        if e.get("type") == "ELITE_MONSTER_KILL"
        and e.get("monsterType") in EPIC_MONSTERS
        and int(e.get("killerTeamId", 0) or 0) not in (0, team)
    ]

    def champ(pid: int) -> str:
        p = by_pid.get(pid)
        return display_name(str(p.get("championName"))) if p else "Minions/Turret/Monster"

    out: list[Death] = []
    for e in events:
        if e.get("type") != "CHAMPION_KILL" or e.get("victimId") != my_pid:
            continue
        ts = int(e.get("timestamp", 0))
        minute = ts / 60000
        pos = e.get("position") or {}
        x, y = int(pos.get("x", 0)), int(pos.get("y", 0))
        frame = _frame_at(frames, minute)
        near = 0
        for pid in allies:
            ap = _pframe(frame, pid).get("position") or {}
            if "x" in ap and math.dist((x, y), (ap["x"], ap.get("y", 0))) <= NEAR_UNITS:
                near += 1
        killer_id = int(e.get("killerId", 0) or 0)
        assist_ids = [int(a) for a in e.get("assistingParticipantIds") or []]
        objective = next(
            (name for t, name in enemy_objectives if 0 <= t - ts <= OBJECTIVE_WINDOW_S * 1000),
            None,
        )
        out.append(
            Death(
                minute=round(minute, 2),
                killer=champ(killer_id),
                assisters=[champ(a) for a in assist_ids],
                ganked=enemy_jg is not None and enemy_jg in (killer_id, *assist_ids),
                allies_near=near,
                enemy_side=_enemy_side(team, x, y),
                x=x,
                y=y,
                before_objective=objective,
            )
        )
    return out


def _findings(r: MatchReview, b: Benchmark) -> list[Finding]:
    s = r.stats
    out: list[Finding] = []
    role = r.role
    is_support = role == "UTILITY"

    # --- survival in lane
    early = [d for d in r.death_log if d.minute < LANING_ENDS_MIN]
    if len(early) >= b.early_deaths_flag:
        ganks = sum(1 for d in early if d.ganked)
        evidence = [
            f"{d.clock} to {d.killer}" + (f" with {', '.join(d.assisters)}" if d.assisters else "")
            for d in early
        ]
        options = [
            "Ward river or the nearest bush before you push past the middle of the lane.",
            "Back on a crashed wave instead of staying in lane low on health or mana.",
            "Note where the enemy jungler started and expect them on your side around 3:00.",
        ]
        if ganks >= 2 and ganks * 2 >= len(early):
            headline = (
                f"Ganked often in lane: {ganks} of {len(early)} early deaths involved the jungler"
            )
        else:
            headline = f"{len(early)} deaths before {int(LANING_ENDS_MIN)} minutes"
            options[2] = (
                "Check the trade before you take it: who has more minions and summoners up."
            )
        out.append(
            Finding(
                "early_deaths",
                "survival",
                "improve",
                3 if len(early) >= 3 else 2,
                headline,
                evidence,
                options,
            )
        )

    # --- lane result against the direct opponent
    gd14 = s.get("gold_diff_14")
    if r.opponent and isinstance(gd14, int):
        xp = s.get("xp_diff_14")
        ev = [f"{gd14:+,} gold at 14:00 vs {r.opponent}"] + (
            [f"{xp:+,} XP at 14:00"] if isinstance(xp, int) else []
        )
        if gd14 >= 750:
            out.append(
                Finding("lane_won", "laning", "strength", 2, f"Won lane against {r.opponent}", ev)
            )
        elif gd14 <= -1000:
            out.append(
                Finding(
                    "lane_lost",
                    "laning",
                    "improve",
                    2,
                    f"Fell behind {r.opponent} in lane",
                    ev,
                    [
                        "If the matchup is hard, play for farm under tower and give up trades.",
                        "Spend your first back on a component that helps you survive the lane.",
                        "When you can't win trades, shove and then roam or ward instead.",
                    ],
                )
            )

    # --- farming
    cs10, cspm = s.get("cs_at_10"), s.get("cs_per_min")
    if not is_support and isinstance(cspm, float):
        ev = [f"{cspm} CS per minute"] + ([f"{cs10} CS at 10:00"] if cs10 is not None else [])
        if cspm < b.cs_per_min_low or (isinstance(cs10, int) and cs10 < b.cs_at_10_low):
            target = f"about {b.cs_at_10_good} at 10:00 and {b.cs_per_min_good} per minute"
            options = (
                [
                    "Keep a full clear path and take camps on your way to every gank or objective.",
                    "After a fight, clear the nearest camps before resetting.",
                ]
                if role == "JUNGLE"
                else [
                    "Prioritise last hits over trades for the first few waves.",
                    "After laning, catch side waves before grouping when no objective is up.",
                    "Use a practice tool session to drill last hitting under tower.",
                ]
            )
            out.append(
                Finding(
                    "farming",
                    "farming",
                    "improve",
                    2,
                    f"Farm is below target ({target})",
                    ev,
                    options,
                )
            )
        elif cspm >= b.cs_per_min_good:
            out.append(Finding("farming_good", "farming", "strength", 1, "Strong farming", ev))

    # --- vision
    vpm, cw = s.get("vision_per_min"), s.get("control_wards")
    low_vision = isinstance(vpm, float) and (vpm < b.vision_per_min_low or cw == 0)
    if low_vision and r.duration_min >= 15:
        ev = [f"{vpm} vision score per minute", f"{cw} control wards bought"]
        options = [
            "Buy a control ward on most backs. It costs 75 gold and lasts until it's killed.",
            "Swap to the sweeper lens after laning when you're the one entering the jungle.",
        ]
        if is_support:
            options.insert(0, "Ward ahead of objectives about a minute before they spawn.")
        out.append(
            Finding(
                "vision",
                "vision",
                "improve",
                2 if is_support else 1,
                "Low vision for your role",
                ev,
                options,
            )
        )

    # --- kill participation
    kp = s.get("kill_participation")
    if isinstance(kp, float) and r.duration_min >= 20 and role != "TOP":
        if kp < b.kill_participation_low:
            out.append(
                Finding(
                    "kill_participation",
                    "teamfighting",
                    "improve",
                    1,
                    f"Low kill participation ({_pct(kp)})",
                    [f"In {_pct(kp)} of your team's kills"],
                    [
                        "Move toward the next objective about a minute before it spawns.",
                        "When your wave is pushed and your team groups, join them.",
                    ],
                )
            )
        elif kp >= 0.65:
            out.append(
                Finding(
                    "kill_participation_good",
                    "teamfighting",
                    "strength",
                    1,
                    f"High kill participation ({_pct(kp)})",
                    [],
                )
            )

    # --- deaths that gave the enemy an objective
    obj_deaths = [d for d in r.death_log if d.before_objective]
    if obj_deaths:
        out.append(
            Finding(
                "objective_deaths",
                "objectives",
                "improve",
                3 if len(obj_deaths) >= 2 else 2,
                f"{_plural(len(obj_deaths), 'death')} right before the enemy took an objective",
                [f"{d.clock}: died, then the enemy took {d.before_objective}" for d in obj_deaths],
                [
                    "Before an objective spawns, stay near your team and skip side-lane fights.",
                    "If you die near spawn time, ping your team to give it up and trade elsewhere.",
                    "Clear vision around the pit before the timer instead of facechecking.",
                ],
            )
        )

    # --- caught alone after laning
    caught = [
        d
        for d in r.death_log
        if d.minute >= 20 and d.enemy_side and d.allies_near == 0 and d.before_objective is None
    ]
    if caught:
        out.append(
            Finding(
                "caught_out",
                "positioning",
                "improve",
                2,
                f"Caught alone on the enemy side {_plural(len(caught), 'time')} after 20:00",
                [f"{d.clock} to {d.killer}" for d in caught],
                [
                    "When most enemies are missing from the map, farm on your side of the map.",
                    "Push side waves with vision, or after the enemy shows elsewhere.",
                    "Group with your team when the next objective is under a minute away.",
                ],
            )
        )

    # --- damage for carries
    share = s.get("damage_share")
    if isinstance(share, float) and role in ("MIDDLE", "BOTTOM") and r.duration_min >= 20:
        if share >= 0.30:
            out.append(
                Finding(
                    "damage_good",
                    "teamfighting",
                    "strength",
                    1,
                    f"Carried the damage ({_pct(share)} of your team's)",
                    [],
                )
            )
        elif share < 0.18:
            out.append(
                Finding(
                    "damage_low",
                    "teamfighting",
                    "improve",
                    1,
                    f"Low damage share for a carry ({_pct(share)})",
                    [],
                    [
                        "Fight from max range so you can keep attacking for the whole fight.",
                        "Look at what slowed your item spikes: farm, deaths or recall timing.",
                    ],
                )
            )

    # --- stayed alive
    if r.deaths <= 2 and r.duration_min >= 25:
        out.append(
            Finding(
                "survived",
                "survival",
                "strength",
                1,
                f"Only {_plural(r.deaths, 'death')} in {round(r.duration_min)} minutes",
                [],
            )
        )

    out.sort(key=lambda f: (f.kind != "improve", -f.severity))
    return out
