"""Optional short coach-voice summary of a review or prep card.

The default ``template`` writer is free and offline. A model writer (openai,
anthropic or google) sends only the computed numbers and findings as text, about
1,500 input tokens and up to 300 output tokens, so a review costs a fraction of a
cent on the cheap models. No frames, names or Riot IDs are sent.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any, Literal

from ..providers.pricing import estimate_cost

Kind = Literal["review", "prep"]
WRITERS = ("template", "openai", "anthropic", "google")
DEFAULT_MODELS = {
    "openai": "gpt-5.6-luna",
    "anthropic": "claude-haiku-5-5",
    "google": "gemini-3.1-flash-lite",
}

SYSTEM_PROMPT = """You are GameSense, a friendly League of Legends coach writing to the player \
after a game (or before one, for prep). Use only the data provided; never invent numbers, \
items or events. Riot's rules apply: offer options to consider, never a single instruction \
or a plan the player must follow, and never mention other players by name. Write at most \
90 words in plain sentences: one line on what went well, then the one thing to work on \
with two options to try. No headings, no lists, no emoji."""


@dataclass(frozen=True, slots=True)
class Narration:
    text: str
    writer: str
    model: str | None
    cost_usd: float
    latency_ms: int


class NarrationError(RuntimeError):
    pass


def template_review(review: dict[str, Any]) -> str:
    findings = review.get("findings") or []
    strengths = [f for f in findings if f["kind"] == "strength"]
    improve = [f for f in findings if f["kind"] == "improve"]
    result = "Win" if review.get("win") else "Loss"
    parts = [f"{result} on {review['champion']} ({review['kda']})."]
    if strengths:
        parts.append(f"Good: {strengths[0]['headline'].lower()}.")
    if improve:
        top = improve[0]
        parts.append(f"Work on: {top['headline'].lower()}.")
        if top.get("options"):
            parts.append("Try: " + " Or: ".join(top["options"][:2]))
    else:
        parts.append("No big problems stood out in this game.")
    return " ".join(parts)


def template_prep(card: dict[str, Any]) -> str:
    parts = [card["headline"] + "."]
    parts += card.get("notes", [])[:2]
    if card.get("focus"):
        parts.append(f"Your focus: {card['focus'].lower()}.")
    return " ".join(parts)


def _payload(kind: Kind, data: dict[str, Any]) -> str:
    if kind == "review":
        keep = ("champion", "role_name", "win", "kda", "duration_min", "opponent", "stats")
        slim = {k: data.get(k) for k in keep}
        slim["findings"] = [
            {k: f[k] for k in ("kind", "headline", "evidence", "options")}
            for f in data.get("findings", [])
        ]
        slim["deaths"] = [
            {k: d[k] for k in ("clock", "killer", "ganked", "allies_near", "before_objective")}
            for d in data.get("death_log", [])
        ]
    else:
        slim = {
            k: data.get(k)
            for k in (
                "champion",
                "enemy",
                "role_name",
                "notes",
                "options",
                "focus",
                "on_champion",
                "in_matchup",
                "knowledge",
            )
        }
    return f"{kind.upper()} DATA:\n" + json.dumps(slim, separators=(",", ":"))


async def narrate(
    kind: Kind,
    data: dict[str, Any],
    writer: str = "template",
    model: str | None = None,
    *,
    client: Any | None = None,
) -> Narration:
    if writer == "template":
        text = template_review(data) if kind == "review" else template_prep(data)
        return Narration(text, "template", None, 0.0, 0)
    if writer not in DEFAULT_MODELS:
        raise ValueError(f"writer must be one of {', '.join(WRITERS)}")
    model = model or DEFAULT_MODELS[writer]
    prompt = _payload(kind, data)
    started = time.monotonic()
    try:
        text, tokens_in, tokens_out = await _call(writer, model, prompt, client)
    except NarrationError:
        raise
    except Exception as exc:  # SDKs raise many unrelated error types
        raise NarrationError(f"{writer} summary failed: {exc}") from exc
    latency = int((time.monotonic() - started) * 1000)
    return Narration(
        text.strip(), writer, model, estimate_cost(model, tokens_in, tokens_out), latency
    )


async def _call(writer: str, model: str, prompt: str, client: Any | None) -> tuple[str, int, int]:
    if writer == "openai":
        if client is None:
            import openai

            client = openai.AsyncOpenAI(timeout=30.0, max_retries=1)
        resp = await client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            max_completion_tokens=1200,
            reasoning_effort="low",
        )
        text = resp.choices[0].message.content if resp.choices else None
        usage = resp.usage
        tin = int(getattr(usage, "prompt_tokens", 0) or 0)
        tout = int(getattr(usage, "completion_tokens", 0) or 0)
    elif writer == "anthropic":
        if client is None:
            import anthropic

            client = anthropic.AsyncAnthropic(timeout=30.0, max_retries=1)
        resp = await client.messages.create(
            model=model,
            max_tokens=300,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": prompt}],
        )
        text = "".join(getattr(b, "text", "") for b in resp.content)
        tin = int(resp.usage.input_tokens)
        tout = int(resp.usage.output_tokens)
    else:
        if client is None:
            from google import genai

            client = genai.Client()
        from google.genai import types

        resp = await client.aio.models.generate_content(
            model=model,
            contents=[prompt],
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT, max_output_tokens=300
            ),
        )
        text = getattr(resp, "text", None)
        meta = getattr(resp, "usage_metadata", None)
        tin = int(getattr(meta, "prompt_token_count", 0) or 0)
        tout = int(getattr(meta, "candidates_token_count", 0) or 0)
    if not text:
        raise NarrationError(f"{writer} returned no text")
    return str(text), tin, tout
