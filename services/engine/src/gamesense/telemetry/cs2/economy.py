"""CS2 money math: what a round pays, and what to buy with what you will have.

Pure functions over numbers, no game state, so they are easy to test and to check
against real recordings (``gamesense-gsi econ`` prints predicted vs actual money).

Prices and rewards are for Premier/Competitive MR12 as of late 2026. Valve tweaks
them in patches, so they all live here; check them against the patch notes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

MAX_MONEY = 16_000

# -- round rewards -----------------------------------------------------------------
WIN_REWARD = 3_250  # elimination, or time running out for CT
OBJECTIVE_WIN_REWARD = 3_500  # bomb exploded (T) or defused (CT)
PLANT_LOSS_BONUS = 800  # every T gets this when they plant but still lose
LOSS_BONUS_BASE = 1_400
LOSS_BONUS_STEP = 500
LOSS_BONUS_MAX = 3_400

# -- prices ------------------------------------------------------------------------
KEVLAR = 650
KEVLAR_HELMET = 1_000
KIT = 400
SMOKE = 300
FLASH = 200
RIFLE = {"T": 2_700, "CT": 2_900}  # AK-47; M4A1-S (the M4A4 is $3,100)
RIFLE_NAME = {"T": "AK", "CT": "M4"}
CHEAP_RIFLE_NAME = {"T": "Galil", "CT": "FAMAS"}
SMG = {"T": 1_050, "CT": 1_250}  # MAC-10; MP9
SMG_NAME = {"T": "MAC-10", "CT": "MP9"}

PlanKind = Literal["full_tight", "drop", "save", "force", "eco", "anti_eco", "must_win"]


def loss_bonus(level: int) -> int:
    """Money for a lost round once the team's loss counter has reached ``level`` (1+).

    The counter is what GSI reports as ``consecutive_round_losses``. In CS2 a win
    lowers it by one instead of resetting it, and a half starts with it at 1, so
    losing the pistol round pays $1,900.
    """
    level = max(1, level)
    return min(LOSS_BONUS_MAX, LOSS_BONUS_BASE + LOSS_BONUS_STEP * (level - 1))


def full_buy_cost(team: str) -> int:
    """Rifle, armor and helmet, a smoke and a flash."""
    return RIFLE.get(team, RIFLE["CT"]) + KEVLAR_HELMET + SMOKE + FLASH


def force_buy_cost(team: str) -> int:
    """The cheapest buy worth calling a force: an SMG and kevlar."""
    return SMG.get(team, SMG["CT"]) + KEVLAR


def _cap(money: int) -> int:
    return min(MAX_MONEY, max(0, money))


def money_after_win(money: int, *, objective: bool = False) -> int:
    return _cap(money + (OBJECTIVE_WIN_REWARD if objective else WIN_REWARD))


def money_after_loss(
    money: int, losses: int, *, planted: bool = False, timed_out_alive_t: bool = False
) -> int:
    """Money next round after a loss, with the team's loss counter at ``losses`` before it.

    A T who is still alive when the round timer runs out gets no loss bonus.
    """
    bonus = 0 if timed_out_alive_t else loss_bonus(losses + 1)
    return _cap(money + bonus + (PLANT_LOSS_BONUS if planted else 0))


@dataclass(frozen=True, slots=True)
class BuyPlan:
    kind: PlanKind
    headline: str  # <= 80 chars, shown on the overlay
    detail: str  # <= 160 chars
    money: int
    full_cost: int
    next_if_lose: int | None = None  # money next round if this one is lost after saving

    @property
    def important(self) -> bool:
        return self.kind in ("save", "eco", "force", "must_win", "anti_eco")


def plan_buy(
    money: int,
    team: str,
    losses: int,
    *,
    enemy_on_eco: bool = False,
    must_win: bool = False,
) -> BuyPlan | None:
    """What to buy this round, or None when the obvious full buy needs no tip.

    ``losses`` is the team's loss counter at the start of this round. The rule of
    thumb: full buy if you can; if you can't, save when saving funds a full buy
    next round, force when it doesn't; never save when losing ends the match.
    """
    full = full_buy_cost(team)
    rifle = RIFLE.get(team, RIFLE["CT"])
    next_if_lose = money_after_loss(money, losses)

    if enemy_on_eco:
        return BuyPlan(
            "anti_eco",
            f"Enemy likely on eco: {SMG_NAME.get(team, 'SMG')} and armor",
            "They lost the pistol round. SMG kills pay $600, twice a rifle's, "
            "and they will rush close range.",
            money,
            full,
        )
    if money >= full:
        if losses >= 1 and money >= full + rifle:
            return BuyPlan(
                "drop",
                f"Spare ${money - full:,}: buy a rifle to drop",
                "After a loss, teammates are often short. Ask who needs one before the round.",
                money,
                full,
            )
        if money < full + KIT:
            kit = " Kit only if $400 is left." if team == "CT" else ""
            return BuyPlan(
                "full_tight",
                "Just enough for a full buy",
                f"{RIFLE_NAME.get(team, 'Rifle')} ${rifle:,} + armor and helmet $1,000 "
                f"+ smoke and flash. Don't skip armor.{kit}",
                money,
                full,
            )
        return None
    if must_win:
        return BuyPlan(
            "must_win",
            "Their match point: buy everything, no saving",
            f"Losing ends the match, so money is worth nothing after it. ${money:,} now.",
            money,
            full,
        )
    if next_if_lose >= full:
        return BuyPlan(
            "save",
            f"Save: ${next_if_lose:,} next round for a full buy",
            f"${money:,} can't full buy (${full:,}). Buy nothing, or a pistol at most, "
            "and play for exit kills. Follow the team's call.",
            money,
            full,
            next_if_lose,
        )
    if money >= force_buy_cost(team):
        return BuyPlan(
            "force",
            f"Force buy: {CHEAP_RIFLE_NAME.get(team, 'SMG')} or SMG and armor",
            f"Saving only gets you ${next_if_lose:,} next round, short of a full buy "
            f"(${full:,}), so make this one count.",
            money,
            full,
            next_if_lose,
        )
    return BuyPlan(
        "eco",
        "Eco: keep your money this round",
        f"${money:,} won't buy anything useful. A pistol at most, so the team can full buy soon.",
        money,
        full,
        next_if_lose,
    )
