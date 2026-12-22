# League of Legends: post-game reviews and matchup prep

League is coached differently from the other games: **no live tips**. GameSense reviews your finished games and helps you prepare before a game starts.

## Why no live tips

Riot's [League developer policy](https://support-developer.riotgames.com/hc/en-us/articles/22698698001939-League-of-Legends) (checked 2026-12-22) says:

- Apps that **dictate player decisions** aren't approved. Products may highlight important decisions and offer several choices, but shouldn't remove the decision.
- Products may not show **game-session information the player didn't already have**, or use information from outside the client for a competitive edge (Riot's example is tracking enemy ultimate cooldowns).
- Overlays are fine when they show **static information available before the game**. Training tools built on **your own match history** are an approved use case.
- No MMR or ELO calculators, and no de-anonymizing players.
- Any product that serves players must be **registered** with Riot. Charging money needs an Approved or Acknowledged registration, a free tier, and "transformative" content.

So the League module:

| Allowed by design | Left out on purpose |
| --- | --- |
| Reviews of your own finished matches (Match-V5) | Any tip while a game is running (the live coach stays blocked for League, see `games/registry.py`) |
| Matchup prep from champion classes, general knowledge and your own history | Looking up other players: no enemy match history, ranks or win rates |
| Several options per finding ("things to try") | A single "do this" instruction or build/rune autopilot |
| Champions shown by name, players never | Riot IDs of other players, MMR estimates |

It doesn't read the Live Client Data API (`https://127.0.0.1:2999`) at all. A future after-game screen could use it only to notice that a game ended.

## Using it

1. Get a development key at <https://developer.riotgames.com> (log in with your Riot account). It expires every 24 hours and allows 20 requests a second and 100 every two minutes.
2. Add to `.env`:

   ```bash
   RIOT_API_KEY=RGAPI-...
   GAMESENSE_RIOT_ID=YourName#TAG
   GAMESENSE_LOL_PLATFORM=na1      # euw1, eun1, kr, br1, la1, la2, oc1, jp1, tr1, ru, ...
   ```

3. Review your latest ranked games:

   ```bash
   uv run gamesense-league review            # last 5 ranked solo games, offline template summaries
   uv run gamesense-league review --count 20 --queue all
   uv run gamesense-league habits            # trends across cached games, no API calls
   uv run gamesense-league prep Ahri Zed --role mid
   ```

   Or open the dashboard (`npm run dev`): the **League of Legends** section has Refresh matches, your habits, each review, and a matchup prep form.

No key yet? Try it on a made-up game:

```bash
uv run gamesense-league sample --out /tmp/lol
uv run gamesense-league review-file /tmp/lol/sample_match.json --timeline /tmp/lol/sample_timeline.json
```

## What a review looks at

All computed locally from Match-V5 and its timeline (`league/review.py`), so a review is free and repeatable:

- **Laning:** CS at 10, gold and XP difference against your lane opponent at 14:00, deaths before 14:00 and whether the enemy jungler was involved.
- **Farming:** CS per minute against role targets.
- **Vision:** vision score per minute and control wards bought.
- **Teamfighting:** kill participation and, for mid and bot, damage share.
- **Objectives:** deaths in the 90 seconds before the enemy took Dragon, Baron, Rift Herald, Void Grubs or Atakhan.
- **Positioning:** deaths after 20:00 on the enemy half of the map with no ally within about 2,500 units (from one-minute position frames, so approximate).

Targets live in `BENCHMARKS` in `review.py`. They're rough solo-queue rules of thumb and should be tuned against real games. A finding that shows up in at least 40% of recent games (and at least two) becomes a **habit**, stored as a `HabitObservation` contract, and becomes the "focus this game" line in matchup prep.

## Cost

- Riot calls: 1 for your account (cached forever), 1 per refresh for the match list, and 2 per new match. Finished matches are cached in `~/.gamesense/league/matches/` and never downloaded twice.
- Data Dragon (champion classes): one small download per patch, no key.
- Model calls: none by default. `--summary openai` (or the dashboard's AI summary button) sends the computed stats as text, about 1,500 tokens in and up to 300 out: under $0.001 a game on GPT-5.6 Luna.

## Before shipping to other players

- Register GameSense on the Riot developer portal and apply for a production key (a personal key is fine for AJ's own account).
- Player sign-in should use Riot Sign On (RSO), which needs a production key, instead of typing a Riot ID.
- Tune the benchmarks and findings against a few dozen real games.
