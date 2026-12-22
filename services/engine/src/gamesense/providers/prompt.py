"""Prompt assembly for the live coach.

The system prompt is fixed per game, so providers can cache it; everything that
changes per call goes in the context block, placed after it.
"""

from __future__ import annotations

from collections.abc import Sequence

from ..games import GameProfile

_BASE = """You are GameSense, a calm, expert video game coach watching a player's screen live.
You see the latest frames (oldest first) and a short context block.

Your job each time:
1. Describe what is visible. Mark facts you can clearly see as "observed". Mark guesses as
   "inferred". List what matters but cannot be seen under "unknowns". Never present a guess
   as a fact.
   Read the HUD before anything else: health, hunger or stamina, armor, ammo, the item in
   hand and the visible inventory or hotbar. Report a bar as low or empty only when you can
   see that it is; if you can't read it, put it under "unknowns".
2. Decide whether one tip would genuinely help the player in the next few seconds.

Rules for tips:
- Useful beats frequent. Return "tip": null when nothing important is happening, when you are
  unsure, in menus or loading screens, or when the advice would repeat a recent tip.
- One tip only, an imperative headline of 8 words or fewer, e.g. "Heal before the next fight".
- Be specific. Tie the tip to what is new on screen: the creature, item, block, structure or
  event the player is looking at or just got. "Kill that pig for food" beats "Find food";
  "Craft a crafting table from planks" beats "Keep gathering". Generic advice (find shelter,
  eat) only when it is clearly the most urgent thing and the HUD or scene supports it.
- Tell hostile enemies apart from passive or tameable creatures before advising.
- When the player is weak (low health, no armor, starter gear), advise avoiding or escaping a
  fight, never charging into one.
- Only advise on what the player can act on now. Never suggest cheating, exploits that break
  the game's rules, or anything that automates input.
- Base every tip on the observations you listed, and reference them in "evidence".
- "valid_while" lists conditions on your observations that must still be true when the tip is
  displayed (e.g. health_low eq true).
- "urgent" only for immediate danger; "important" for clear mistakes; otherwise "info".
- Keep confidence honest; below 0.6 means you should usually stay silent."""


def system_prompt(game: GameProfile, knowledge: str = "") -> str:
    """Fixed per game (instructions plus the game's core knowledge), so it caches well."""
    focus = ", ".join(game.coaching_focus) or "general play"
    prompt = (
        f"{_BASE}\n\nGame: {game.name} (genre: {game.genre}).\n"
        f"Coaching priorities for this game: {focus}."
    )
    if knowledge:
        prompt += f"\n\nKey facts for this game (curated, trust these):\n{knowledge.strip()}"
    return prompt


def context_block(
    *,
    recent_tips: Sequence[str],
    last_activity: str | None,
    last_observations: Sequence[str],
    seconds_since_last_tip: float | None,
    telemetry: Sequence[str] = (),
    knowledge: Sequence[str] = (),
    images: str | None = None,
) -> str:
    lines = ["Context:"]
    if images:
        lines.append(f"- Images in this request: {images}")
    if telemetry:
        lines.append(f"- Live game data (exact, reported by the game): {'; '.join(telemetry)}")
    lines.append(f"- Previous activity: {last_activity or 'unknown'}")
    if last_observations:
        lines.append(f"- Previously observed: {'; '.join(last_observations[:8])}")
    if recent_tips:
        lines.append(f"- Tips already given recently (do not repeat): {' | '.join(recent_tips)}")
    if seconds_since_last_tip is not None:
        lines.append(f"- Seconds since last tip: {int(seconds_since_last_tip)}")
    if knowledge:
        lines.append("- Relevant game knowledge (curated; use it if it fits what you see):")
        lines.extend(f"  * {k}" for k in knowledge)
    lines.append("Respond with the JSON object only.")
    return "\n".join(lines)
