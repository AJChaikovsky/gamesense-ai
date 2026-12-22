# CS2 buy plans: tips prepared before the buy phase

Model tips take 3 to 5 seconds, which is a big part of a 15-second freeze time. Buy
advice doesn't need a model at all: CS2's Game State Integration (GSI) reports the
player's money, both teams' loss counters and the score, and the economy follows
fixed rules. So the buy plan is worked out ahead of time and checked when the real
numbers arrive, like speculative execution in a CPU.

## How it works

1. **During the round**, the planner remembers the player's money, team, loss
   counter and whether the bomb was planted. When the player dies, GSI switches to
   the teammate being spectated, so the planner keeps what it saw while the player
   was alive (money doesn't change after death).
2. **At round end**, GSI says who won. The planner predicts next round's money:
   kill rewards are already in the balance, and the round reward is fixed ($3,250
   for a win, $3,500 for an objective win, the loss bonus ladder from $1,400 to
   $3,400, $800 for a T plant in a lost round, nothing for a T who survives the
   timer). It then picks the plan for that branch. If the plan is worth saying
   (save, force, eco, anti-eco, their match point), it shows on the round-end
   screen as a heads-up, seconds before the buy menu opens.
3. **When freeze time starts**, GSI reports the real money. If it leads to the same
   plan within $300 of the prediction, the heads-up was right and nothing more is
   shown. If not, the prediction is thrown away and the corrected plan shows on the
   first freeze-time update. Each buy tip goes stale (and is dropped) once the
   player's money drops, because by then they have already bought.

No model call is involved, so this costs nothing and works when the model is
down or the budget is spent.

## The plans

| Situation | Tip |
| --- | --- |
| Money covers a full buy with little to spare | "Just enough for a full buy", with the exact kit |
| Rich after a loss (full buy plus a rifle) | "Spare $X: buy a rifle to drop" |
| Can't full buy, but saving funds one next round | "Save: $X next round for a full buy" |
| Can't full buy even after saving, can afford SMG and armor | "Force buy" |
| Can't afford anything useful | "Eco" |
| The round after winning the pistol round | "Enemy likely on eco: SMG and armor" |
| Losing this round ends the match | "Their match point: buy everything" |

Comfortable full buys get no tip. Pistol rounds and the last round of each half are
left to the existing rules ("spend it all"), and the "buy armor" reminder is muted
on rounds where the plan is to save.

## Checking it against real matches

Record a match with `--gsi-record ~/gsi/match.jsonl`, then run

    uv run gamesense-gsi econ ~/gsi/match.jsonl

It lists every tip the recording triggers and each money prediction next to what
the game actually paid. Misses point at numbers in
`services/engine/src/gamesense/telemetry/cs2/economy.py` to fix. Two assumptions
matter most and need a real recording to confirm: that GSI's
`consecutive_round_losses` is CS2's loss-bonus counter (which drops by one after a
win and starts each half at 1), and that round rewards are paid when the next
freeze time starts rather than at round end.

## Limits

GSI's player view shows only your own money, so the planner can't see whether your
teammates can buy. The tips say to follow the team's call. Casual and other modes
without the competitive economy get no buy plans.
