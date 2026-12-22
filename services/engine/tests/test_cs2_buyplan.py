"""CS2 buy plans: money math, the plan table, and the round-end heads-up with its check."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from gamesense.coaching.validator import first_failed
from gamesense.telemetry.cli import econ_report, load_recording
from gamesense.telemetry.cs2 import Cs2Feed, Cs2Rules, parse_state, plan_buy
from gamesense.telemetry.cs2.buyplan import enemy_at_match_point
from gamesense.telemetry.cs2.economy import (
    full_buy_cost,
    loss_bonus,
    money_after_loss,
    money_after_win,
)
from gamesense_contracts import CoachingDecision

FIXTURES = Path(__file__).parent / "fixtures" / "cs2_gsi"
BROKE = "t_broke_after_full_buy.jsonl"
SELF = "76561198000000001"


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _replay(
    rows: list[tuple[float, dict[str, Any]]], accept: Any = None
) -> tuple[list[tuple[float, CoachingDecision]], Cs2Feed]:
    clock = FakeClock()
    delivered: list[tuple[float, CoachingDecision]] = []

    def deliver(d: CoachingDecision) -> bool:
        ok = accept(d) if accept else True
        if ok:
            delivered.append((round(clock.now - 1000.0, 3), d))
        return bool(ok)

    feed = Cs2Feed(None, deliver, clock=clock)
    for t, payload in rows:
        clock.now = 1000.0 + t
        feed.handle(payload)
    return delivered, feed


def _freeze_payload(
    rnd: int,
    money: int,
    *,
    team: str = "T",
    score: tuple[int, int] = (0, 0),
    losses: tuple[int, int] = (0, 0),
) -> dict[str, Any]:
    return {
        "provider": {"steamid": SELF},
        "map": {
            "mode": "competitive",
            "name": "de_nuke",
            "phase": "live",
            "round": rnd,
            "team_ct": {"score": score[0], "consecutive_round_losses": losses[0]},
            "team_t": {"score": score[1], "consecutive_round_losses": losses[1]},
        },
        "round": {"phase": "freezetime"},
        "player": {
            "steamid": SELF,
            "team": team,
            "activity": "playing",
            "state": {"health": 100, "armor": 0, "money": money},
        },
        "phase_countdowns": {"phase": "freezetime", "phase_ends_in": "15.0"},
    }


# -- money math ----------------------------------------------------------------------
def test_loss_bonus_ladder_and_rewards() -> None:
    assert [loss_bonus(n) for n in range(0, 7)] == [1400, 1400, 1900, 2400, 2900, 3400, 3400]
    assert money_after_win(1000) == 4250 and money_after_win(1000, objective=True) == 4500
    assert money_after_loss(500, 1) == 2400  # counter goes 1 -> 2: $1,900
    assert money_after_loss(500, 1, planted=True) == 3200
    assert money_after_loss(500, 1, timed_out_alive_t=True) == 500
    assert money_after_win(15_000) == 16_000  # capped


# -- plan table -----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("money", "team", "losses", "kwargs", "kind"),
    [
        (5000, "T", 0, {}, None),  # comfortable full buy: no tip needed
        (4300, "T", 0, {}, "full_tight"),
        (4300, "CT", 0, {}, "save"),  # CT rifles cost more: $4,300 is short
        (7500, "CT", 1, {}, "drop"),
        (7500, "CT", 0, {}, None),  # after a win, teammates usually have money
        (2050, "T", 2, {}, "save"),  # round after a lost pistol: $2,050 + $2,400 = $4,450
        (2000, "T", 0, {}, "force"),  # saving only reaches $3,400
        (1200, "T", 0, {}, "eco"),
        (2000, "T", 2, {"must_win": True}, "must_win"),
        (5000, "T", 2, {"must_win": True}, None),  # can full buy anyway
        (3600, "CT", 0, {"enemy_on_eco": True}, "anti_eco"),
    ],
)
def test_plan_table(
    money: int, team: str, losses: int, kwargs: dict[str, bool], kind: str | None
) -> None:
    plan = plan_buy(money, team, losses, **kwargs)
    assert (plan.kind if plan else None) == kind


def test_every_plan_fits_the_overlay() -> None:
    for team in ("T", "CT"):
        for losses in range(0, 6):
            for money in range(0, 16_001, 50):
                for kw in ({}, {"must_win": True}, {"enemy_on_eco": True}):
                    plan = plan_buy(money, team, losses, **kw)
                    if plan is not None:
                        assert len(plan.headline) <= 80 and len(plan.detail) <= 160, plan


@pytest.mark.parametrize(
    ("nxt", "enemy", "own", "expected"),
    [
        (20, 12, 8, True),
        (20, 11, 8, False),
        (24, 12, 12, False),  # first overtime round
        (27, 15, 14, True),  # 15-14 in the first overtime: they need one more
        (30, 15, 15, False),  # second overtime starts fresh
    ],
)
def test_enemy_match_point(nxt: int, enemy: int, own: int, expected: bool) -> None:
    assert enemy_at_match_point(12, nxt, enemy, own) is expected


# -- speculative heads-up and the freeze-time check -------------------------------------
def test_heads_up_on_the_end_screen_then_silence_when_it_was_right() -> None:
    delivered, feed = _replay(load_recording(FIXTURES / BROKE))
    assert [(t, d.action) for t, d in delivered] == [
        (0.0, "buy_full_tight"),
        (61.3, "preview_save"),  # dead and spectating, but we remembered our $400
    ]
    preview = delivered[1][1]
    assert preview.message == "Next round: save for a full buy after"
    assert "$2,300" in (preview.detail or "") and "$4,700" in (preview.detail or "")
    assert feed.rules.planner is not None
    [check] = feed.rules.planner.checks
    assert (check.predicted, check.actual, check.hit) == (2300, 2300, True)
    # No "buy armor" nag at the end of freeze time either: the plan is to save.


def test_a_wrong_prediction_is_discarded_and_corrected() -> None:
    rows = load_recording(FIXTURES / BROKE)
    for _, payload in rows[6:]:
        payload["player"]["state"]["money"] = 2800  # e.g. a bonus we didn't model
    delivered, feed = _replay(rows)
    assert [(t, d.action) for t, d in delivered] == [
        (0.0, "buy_full_tight"),
        (61.3, "preview_save"),
        (68.3, "buy_save"),  # first freeze-time update, with the real numbers
    ]
    assert delivered[2][1].message == "Save: $5,200 next round for a full buy"
    assert feed.rules.planner is not None and not feed.rules.planner.checks[0].hit


def test_freeze_tip_still_shows_when_the_heads_up_never_reached_the_player() -> None:
    delivered, _ = _replay(
        load_recording(FIXTURES / BROKE), accept=lambda d: not d.action.startswith("preview_")
    )
    assert [(t, d.action) for t, d in delivered] == [(0.0, "buy_full_tight"), (68.3, "buy_save")]


def test_buy_tip_goes_stale_once_the_player_spends() -> None:
    delivered, _ = _replay([(0.0, _freeze_payload(5, 2000, losses=(0, 0)))])
    [(_, tip)] = delivered
    assert tip.action == "buy_force" and tip.priority == "important"
    assert first_failed(tip.valid_while, {"round_phase": "freezetime", "money": 2000}) is None
    assert first_failed(tip.valid_while, {"round_phase": "freezetime", "money": 250}) is not None
    assert first_failed(tip.valid_while, {"round_phase": "live", "money": 2000}) is not None


def test_must_win_and_anti_eco_rounds() -> None:
    must, _ = _replay([(0.0, _freeze_payload(20, 2000, score=(12, 8), losses=(0, 2)))])
    assert [d.action for _, d in must] == ["buy_must_win"]
    anti, _ = _replay([(0.0, _freeze_payload(1, 3600, team="CT", score=(1, 0), losses=(0, 2)))])
    assert [d.action for _, d in anti] == ["buy_anti_eco"]


def test_no_buy_plan_on_pistol_rounds_or_outside_competitive() -> None:
    pistol, _ = _replay([(0.0, _freeze_payload(12, 800))])
    assert pistol == []
    casual = _freeze_payload(5, 2000)
    casual["map"]["mode"] = "casual"
    assert _replay([(0.0, casual)])[0] == []


def test_planner_can_be_turned_off() -> None:
    rules = Cs2Rules(planner=None)
    state = parse_state(_freeze_payload(5, 2000))
    assert rules.evaluate(state, None) == []
    assert full_buy_cost("T") == 4200 and full_buy_cost("CT") == 4400


def test_econ_report_lists_tips_and_prediction_accuracy() -> None:
    report = econ_report(FIXTURES / BROKE)
    assert "Next round: save for a full buy after" in report
    assert "predicted $2,300 (save), got $2,300 (save)  ok" in report and "1/1 right" in report
