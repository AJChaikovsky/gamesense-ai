"""Building blocks shared by the rule tips and the buy planner."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Literal

from gamesense_contracts import CoachingDecision, Condition

from .state import Cs2State

Priority = Literal["info", "important", "urgent"]


@dataclass(frozen=True, slots=True)
class RuleTip:
    """A rule's proposal; ``key`` limits it to once per round."""

    decision: CoachingDecision
    key: tuple[int, str]


def make_tip(
    action: str,
    category: str,
    message: str,
    *,
    detail: str | None = None,
    priority: Priority = "info",
    expires: float = 8,
    valid_while: tuple[Condition, ...] = (),
    evidence: tuple[str, ...] = (),
) -> CoachingDecision:
    return CoachingDecision(
        id=f"rule_{uuid.uuid4().hex[:10]}",
        category=category,
        action=action,
        message=message,
        detail=detail,
        priority=priority,
        confidence=0.95,
        delivery="immediate",
        expires_in_seconds=max(3, min(120, round(expires))),
        valid_while=list(valid_while),
        evidence=[f"gsi:{e}" for e in evidence],
    )


def cond(observation_type: str, op: str, value: object = None) -> Condition:
    return Condition(observation_type=observation_type, op=op, value=value)  # type: ignore[arg-type]


def buy_window(s: Cs2State) -> float:
    """Seconds a buy tip stays relevant: rest of freeze time plus a little buy time."""
    return (s.phase_ends_in or 0) + 8
