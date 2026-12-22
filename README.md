# GameSense AI

[![CI](https://github.com/AJChaikovsky/gamesense-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/AJChaikovsky/gamesense-ai/actions/workflows/ci.yml)

**A real-time AI coach for PC games.** GameSense watches your screen, works out what is happening, and shows one short, specific tip in a click-through overlay, the way a coach sitting next to you would. One engine covers very different genres: a tactical shooter (Counter-Strike 2), a FromSoftware-style action RPG and Minecraft.

It observes and recommends only. It never sends inputs, reads game memory or touches anti-cheat.

<!-- TODO(AJ): add a 20-30 s demo GIF here (overlay tip appearing over real gameplay). -->

## Why it's interesting

Calling a vision model on a screenshot is easy. Making it useful while someone is playing is the hard part, and most of this repo is about that:

- **Tips have to still be true when they land.** Every tip the model returns carries machine-checkable `valid_while` conditions (for example `health le 25`). Just before display, a validator re-checks them against the freshest facts, and stale tips are dropped instead of shown.
- **Timing matters as much as content.** Low-priority tips wait for a lull (buy time, round end, no combat for 15 s) instead of interrupting a fight. Urgent ones show immediately. Cooldowns and duplicate suppression keep it from nagging.
- **Exact data beats pixels where it exists.** For CS2 the engine runs a local receiver for Valve's official Game State Integration, so health, money, round phase and bomb state are exact. That gives instant, free rule-based tips and grounds every model prompt in real numbers.
- **Cost is a design constraint.** Two-tier models (a cheap, fast vision model for live tips, a stronger one for reviews), a hard per-hour spend cap, exponential backoff on provider failures, and a fallback mode where rule tips keep flowing while model calls are paused.
- **Models are chosen by data, not vibes.** An eval harness replays labeled gameplay clips through the exact live pipeline and scores each provider on usefulness, groundedness, perception, correct silence, latency and cost. An LLM judge sees the same frames.
- **It respects publisher rules.** A per-game policy gate turns live advice off where a publisher forbids it.

## How it works

```mermaid
flowchart LR
    subgraph pc [Game PC]
        G[Game window] -->|Windows Graphics Capture| C[Capture + ring buffer]
        GSI[CS2 Game State Integration] -->|local HTTP| T[Telemetry + rule tips]
    end
    C --> F[Fast path<br/>scene-change score, triggers]
    F --> O[Coaching orchestrator<br/>cooldowns, budget, policy gate]
    T --> O
    K[(Knowledge packs<br/>SQLite FTS5)] --> O
    O -->|frames + facts + retrieved knowledge| M[Vision model provider<br/>OpenAI / Claude / Gemini / Muse]
    M -->|structured JSON| V[Stale-tip validator<br/>valid_while checks]
    V --> D[Delivery<br/>now or next lull]
    D -->|local WebSocket| UI[Electron overlay + dashboard]
    UI -->|useful / not useful hotkeys| FB[(Feedback log, becomes new eval cases)]
```

- **Engine:** Python 3.12, asyncio and FastAPI, running as a local sidecar. Capture, perception, coaching, knowledge retrieval and the provider layer all live here.
- **Desktop:** Electron, React, TypeScript, Tailwind and shadcn/ui. The overlay is transparent, click-through and always on top. React never imports Electron: everything goes through one preload bridge, so swapping the shell for Tauri only touches that file.
- **Contracts:** Pydantic models are the single source of truth. JSON Schema and TypeScript types are generated from them, and CI fails if they drift.
- **Providers:** one interface with adapters for OpenAI, Anthropic, Google and Meta Muse, plus a free mock provider for exercising the whole pipeline offline.

More detail in [docs/architecture.md](docs/architecture.md) and the decision records in [docs/decisions.md](docs/decisions.md).

## Results so far

First model bake-off on 16 hand-labeled Minecraft moments from real play (13 where a tip is warranted, 3 where a good coach stays quiet), judged 1 to 5 for usefulness by an LLM judge that sees the frames:

| Model | Useful (1-5) | Grounded | Est. cost per hour of play |
| --- | --- | --- | --- |
| OpenAI GPT-5.6 Luna | **3.21** | **79%** | $0.68 |
| Gemini 3.1 Flash-Lite | 2.91 | 64% | $0.87 |
| Claude Haiku 5.5 | 2.86 | 43% | $0.29 |
| Meta Muse Spark 1.1 | 2.69 | 25% | $3.88 |

A prompt revision (read the HUD first, be specific to what is new on screen, never send a weak player into a fight) raised every model's score, for example Luna from 2.92 to 3.21 and from 67% to 79% grounded. Luna is the provisional live model. The main remaining failure is small objects (a pig, a stonecutter), which is what the next round of work targets. Full method in [docs/model-selection.md](docs/model-selection.md).

## What works today

| Area | Status |
| --- | --- |
| Live capture of a game window on Windows, replay of recorded clips anywhere | Working |
| Overlay tips with priorities, countdown, dismiss / rate / pause hotkeys | Working |
| Stale-tip validator, lull-aware delivery, cooldowns, spend cap, fallback mode | Working |
| CS2 Game State Integration receiver, rule tips, record and replay of real payloads | Working (in-game check on Windows still to do) |
| Curated knowledge packs for CS2, the RPG and Minecraft with FTS5 retrieval | Working |
| Eval harness, LLM judge, Minecraft dataset and 4-model bake-off | Working |
| CS2 and RPG eval datasets | Next, needs recorded gameplay |
| Session memory, habit tracking and post-game reviews | Planned ([milestones](docs/milestones.md)) |
| Installer, accounts and subscription billing | Planned |

The engine has 144 tests (pytest, strict mypy, ruff), and CI runs them on Windows, macOS and Linux along with the desktop typecheck and tests.

## Try it

You need [uv](https://docs.astral.sh/uv/) and Node.js 22.

```bash
git clone https://github.com/AJChaikovsky/gamesense-ai.git
cd gamesense-ai
uv sync && npm install
npm run sample-clip   # synthetic test footage
npm run dev           # dashboard + overlay, using the free mock coach
```

To use a real model, copy `.env.example` to `.env` and set `GAMESENSE_PROVIDER` and its API key. Live game capture needs Windows; everything else runs on macOS against recorded clips. Full setup, CS2 live data and the eval workflow are in [CONTRIBUTING.md](CONTRIBUTING.md).

## Documents

| Doc | What it covers |
| --- | --- |
| [Architecture](docs/architecture.md) | Subsystems, data contracts, real-time pipeline, memory, game adapters |
| [Tech stack decisions](docs/decisions.md) | Language, desktop shell, UI, database, AI providers, and why each was chosen |
| [Model selection](docs/model-selection.md) | Pricing, cost-per-hour estimates, the benchmark method and results |
| [UI design](docs/ui-design.md) | Overlay and dashboard design principles |
| [Milestones](docs/milestones.md) | The build plan, from first live tip to a paid subscription |
| [Evals](evals/README.md) | Recording, labeling and scoring gameplay moments |

## Repository layout

```
apps/desktop/         Electron + React overlay and dashboard
services/engine/      Python engine: capture, perception, coaching, knowledge, telemetry, evals, API
packages/contracts/   Shared data contracts (Pydantic, generated JSON Schema and TS types)
knowledge/            Curated per-game knowledge packs
evals/                Labeled eval datasets (footage itself is never committed)
docs/                 Architecture and planning docs
```

## Privacy

Frames go to a cloud model only when you turn on a real provider. Nothing is saved by default. Tip ratings store the tip's text, never frames, and can be turned off. API keys stay in a local `.env` that only the engine reads.
