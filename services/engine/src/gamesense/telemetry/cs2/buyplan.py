"""Buy-phase plans worked out before the buy phase starts.

The idea is speculative execution: while a round is still being played, the next
round's money is already almost decided. When the round ends we know who won, so
we predict next round's money (kill rewards are already in the player's balance;
the round reward and loss bonus follow fixed rules) and pick the buy plan for
that branch. The plan shows on the round-end screen as a heads-up, seconds before
the buy menu opens.

When freeze time starts, GSI reports the real money. That is the check: if the
real numbers lead to the same plan, the heads-up was right and nothing more is
shown; if they don't (a missed bonus, a rule we got wrong, a patch), the
prediction is discarded and the corrected plan shows instead. Either way the tip
is on screen within one GSI update, with no model call and no cost.

Each prediction is kept in ``checks`` so recordings of real matches can show how
often the prediction was right (``gamesense-gsi econ round.jsonl``).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from gamesense_contracts import CoachingDecision

from .economy import BuyPlan, money_after_loss, money_after_win, plan_buy
from .state import OVERTIME_HALF, Cs2State
from .tips import buy_window, cond, make_tip

log = logging.getLogger(__name__)

# How far the real money may be from the prediction for the heads-up to count.
MATCH_TOLERANCE = 300
PREVIEW_HEADLINES = {
    "save": "Next round: save for a full buy after",
    "force": "Next round: force buy, saving won't help",
    "eco": "Next round: eco, keep your money",
    "anti_eco": "Next round: enemy likely on eco",
    "must_win": "Next round is their match point: buy all",
}


def _other(team: str) -> str:
    return "T" if team == "CT" else "CT"


def enemy_at_match_point(half: int, next_round: int, enemy_score: int, own_score: int) -> bool:
    """True when losing round ``next_round`` (0-based) would end the match."""
    regulation = 2 * half
    if next_round < regulation:
        return enemy_score == half
    ot_set = (next_round - regulation) // (2 * OVERTIME_HALF)
    base = half + OVERTIME_HALF * ot_set
    return enemy_score - base == OVERTIME_HALF and own_score - base <= OVERTIME_HALF


def _is_half_start(half: int, rnd: int) -> bool:
    """Rounds where money resets: pistol rounds and the first round of each overtime half."""
    if rnd in (0, half):
        return True
    return rnd >= 2 * half and (rnd - 2 * half) % OVERTIME_HALF == 0


def _is_last_of_half(half: int, rnd: int) -> bool:
    return _is_half_start(half, rnd + 1)


@dataclass(frozen=True, slots=True)
class MoneyCheck:
    """One prediction compared with what the game reported when freeze time started."""

    round: int  # 0-based round the money is for
    predicted: int
    actual: int
    predicted_plan: str | None
    actual_plan: str | None

    @property
    def hit(self) -> bool:
        return (
            abs(self.predicted - self.actual) <= MATCH_TOLERANCE
            and self.predicted_plan == self.actual_plan
        )


@dataclass(slots=True)
class _Prediction:
    round: int
    money: int
    plan: BuyPlan | None
    shown: bool = False


@dataclass(slots=True)
class _RoundTrack:
    """What we know about the local player during the round being played."""

    map_name: str | None
    round: int
    team: str | None = None
    money: int | None = None
    alive: bool = False
    losses: int = 0
    enemy_losses: int = 0
    score_own: int = 0
    score_enemy: int = 0
    planted: bool = False


@dataclass(slots=True)
class BuyPlanner:
    """Turns GSI updates into at most one heads-up per round end and one buy tip."""

    checks: list[MoneyCheck] = field(default_factory=list)
    _track: _RoundTrack | None = None
    _prediction: _Prediction | None = None
    _freeze_done: set[tuple[str | None, int]] = field(default_factory=set)
    _preview_done: set[tuple[str | None, int]] = field(default_factory=set)
    # (round key, plan, money when freeze time started) for the round being bought
    _plan: tuple[tuple[str | None, int], BuyPlan | None, int] | None = None
    _round_plan: tuple[tuple[str | None, int], str | None] | None = None

    def update(self, s: Cs2State) -> CoachingDecision | None:
        half = s.half_length
        if s.map_phase != "live" or half is None or s.map_round is None:
            return None
        if s.round_phase == "over":
            self._observe(s, s.map_round if self._track is None else self._track.round)
            return self._preview(s, half)
        if s.round_phase not in ("freezetime", "live"):
            return None
        self._observe(s, s.map_round)
        if s.round_phase == "freezetime" and s.in_game and s.money is not None:
            return self._freeze(s, half)
        return None

    def mark_delivered(self, decision: CoachingDecision) -> None:
        if decision.action.startswith("preview_") and self._prediction is not None:
            self._prediction.shown = True

    # -- tracking ------------------------------------------------------------------
    def _observe(self, s: Cs2State, rnd: int) -> None:
        t = self._track
        if t is None or (t.map_name, t.round) != (s.map_name, rnd):
            t = self._track = _RoundTrack(s.map_name, rnd)
        if s.bomb in ("planted", "exploded", "defused"):
            t.planted = True
        if s.player_steamid and not s.is_self:
            t.alive = False  # spectating a teammate means we died
            return  # keep the money and team we saw while alive
        if not s.is_self or s.team not in ("CT", "T"):
            return
        enemy = _other(s.team)
        scores = {"CT": s.score_ct, "T": s.score_t}
        losses = {"CT": s.losses_ct, "T": s.losses_t}
        t.team = s.team
        t.money = s.money if s.money is not None else t.money
        t.alive = s.alive
        if s.round_phase != "over":  # at round end these may already include the result
            t.losses = losses[s.team] or 0
            t.enemy_losses = losses[enemy] or 0
            t.score_own = scores[s.team] or 0
            t.score_enemy = scores[enemy] or 0

    # -- round end: predict the next round -------------------------------------------
    def _preview(self, s: Cs2State, half: int) -> CoachingDecision | None:
        t = self._track
        if t is None or t.team is None or t.money is None or s.win_team not in ("CT", "T"):
            return None
        key = (t.map_name, t.round)
        if key in self._preview_done:
            return self._cached_preview(t.round)
        self._preview_done.add(key)
        nxt = t.round + 1
        self._prediction = None
        if _is_half_start(half, nxt) or _is_last_of_half(half, nxt):
            return None  # money resets, or the "spend it all" rule covers it
        won = s.win_team == t.team
        if won:
            objective = s.bomb == ("exploded" if t.team == "T" else "defused")
            money = money_after_win(t.money, objective=objective)
            losses, enemy_losses = max(0, t.losses - 1), t.enemy_losses + 1
            score_own, score_enemy = t.score_own + 1, t.score_enemy
        else:
            is_t = t.team == "T"
            money = money_after_loss(
                t.money,
                t.losses,
                planted=is_t and t.planted,
                timed_out_alive_t=is_t and t.alive and not t.planted,
            )
            losses, enemy_losses = t.losses + 1, max(0, t.enemy_losses - 1)
            score_own, score_enemy = t.score_own, t.score_enemy + 1
        plan = plan_buy(
            money,
            t.team,
            losses,
            enemy_on_eco=won and _is_half_start(half, t.round) and enemy_losses >= 1,
            must_win=enemy_at_match_point(half, nxt, score_enemy, score_own),
        )
        self._prediction = _Prediction(nxt, money, plan)
        kind = plan.kind if plan else "none"
        log.info("buy plan for round %d predicted: $%d, %s", nxt + 1, money, kind)
        return self._cached_preview(t.round)

    def _cached_preview(self, rnd: int) -> CoachingDecision | None:
        p = self._prediction
        if p is None or p.round != rnd + 1 or p.shown or p.plan is None:
            return None
        if not p.plan.important:
            return None
        plan = p.plan
        if plan.kind == "save" and plan.next_if_lose is not None:
            detail = (
                f"About ${p.money:,} next round, short of a full buy (${plan.full_cost:,}). "
                f"Saving it gets you ${plan.next_if_lose:,} the round after."
            )
        else:
            detail = f"About ${p.money:,} next round. {plan.detail}"
        return make_tip(
            f"preview_{plan.kind}",
            "economy",
            PREVIEW_HEADLINES[plan.kind],
            detail=detail[:160].rsplit(" ", 1)[0] if len(detail) > 160 else detail,
            expires=8,
            valid_while=(cond("round_phase", "eq", "over"),),
            evidence=("win_team", "money", "consecutive_round_losses"),
        )

    # -- freeze time: confirm or correct --------------------------------------------
    def _freeze(self, s: Cs2State, half: int) -> CoachingDecision | None:
        rnd = s.map_round or 0
        key = (s.map_name, rnd)
        if key in self._freeze_done:
            return self._freeze_tip(s)
        self._freeze_done.add(key)
        self._plan = None
        self._round_plan = None
        money, team = s.money or 0, s.team or ""
        if s.is_pistol_round or s.is_last_round_of_half or team not in ("CT", "T"):
            self._prediction = None
            return None
        enemy = _other(team)
        own_losses = s.team_losses or 0
        enemy_losses = {"CT": s.losses_ct, "T": s.losses_t}[enemy] or 0
        own_score = {"CT": s.score_ct, "T": s.score_t}[team] or 0
        enemy_score = {"CT": s.score_ct, "T": s.score_t}[enemy] or 0
        plan = plan_buy(
            money,
            team,
            own_losses,
            enemy_on_eco=_is_half_start(half, rnd - 1) and own_losses == 0 and enemy_losses >= 1,
            must_win=enemy_at_match_point(half, rnd, enemy_score, own_score),
        )
        self._round_plan = (key, plan.kind if plan else None)
        p, self._prediction = self._prediction, None
        if p is not None and p.round == rnd:
            check = MoneyCheck(
                rnd, p.money, money, p.plan.kind if p.plan else None, plan.kind if plan else None
            )
            self.checks.append(check)
            log.info(
                "buy plan for round %d: predicted $%d (%s), actual $%d (%s)%s",
                rnd + 1,
                check.predicted,
                check.predicted_plan,
                check.actual,
                check.actual_plan,
                "" if check.hit else ", prediction discarded",
            )
            if check.hit and p.shown:
                return None  # the heads-up already said it
        self._plan = (key, plan, money)
        return self._freeze_tip(s)

    def saving(self, s: Cs2State) -> bool:
        """True when this round's plan is to save, so "buy armor" reminders would contradict it."""
        if self._round_plan is None or self._round_plan[0] != (s.map_name, s.map_round or 0):
            return False
        return self._round_plan[1] in ("save", "eco")

    def _freeze_tip(self, s: Cs2State) -> CoachingDecision | None:
        if self._plan is None:
            return None
        key, plan, start_money = self._plan
        if plan is None or key != (s.map_name, s.map_round or 0):
            return None
        return make_tip(
            f"buy_{plan.kind}",
            "economy",
            plan.headline,
            detail=plan.detail,
            priority="important" if plan.important else "info",
            expires=buy_window(s),
            # Once money drops the player has bought, so the advice comes too late.
            valid_while=(
                cond("round_phase", "eq", "freezetime"),
                cond("money", "ge", start_money - 50),
            ),
            evidence=("money", "consecutive_round_losses", "score"),
        )
