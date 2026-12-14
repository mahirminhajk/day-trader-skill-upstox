---
name: trader-fiidii
description: >-
  FII / DII Flow Tracker. Shows what foreign and domestic institutions bought
  and sold in the NSE cash market each session, the running totals, and how
  long or short FIIs are in index futures, from Upstox. Use when the user says
  "FII DII data", "what did FIIs do", "are institutions buying", "market
  mood", or in the morning briefing before trading.
argument-hint: "[days]"
---

# trader-fiidii

Big institutional money is public after the close. This skill shows it
plainly, as background for the day, not as a signal.

```bash
python3 "${CLAUDE_SKILL_DIR}/flows.py"              # last 10 sessions
python3 "${CLAUDE_SKILL_DIR}/flows.py" --days 30
python3 "${CLAUDE_SKILL_DIR}/flows.py" --monthly
python3 "${CLAUDE_SKILL_DIR}/flows.py" --json
```

It needs an Upstox token (log in with `upstox_login`).

## What it shows

| column | meaning |
| --- | --- |
| FII net | foreign institutions' cash buys minus sells, Rs crore |
| DII net | domestic institutions' cash buys minus sells, Rs crore |
| FII index long | share of FII index futures contracts that are long; under 50% is net short |
| last 5 / 10 / 20 | running totals over those sessions |

## Read with care

- It is the whole market, not one share. For one company's FII holding by
  quarter use `/trader-analyst`.
- It is published after the close, so it is always at least one session old
  while you trade.
- Upstox has it from 1 April 2026, 30 sessions a request.
- Flows follow price as often as they lead it. Do not present a selling streak
  as a forecast.

## Steps

1. Run `flows.py`. Note the latest date; if it is not the last session, say so.
2. Say in two or three lines who bought, who sold, over how long, and whether
   FIIs are net long or short in index futures.
3. Leave the trade decision to the plan and the risk rules.

## Example reading

"FIIs sold Rs 4,200 crore over five sessions while DIIs bought Rs 5,100 crore;
FIIs are 27% long in index futures, so still net short. That is context for
today, not a reason to enter or skip a trade." (Illustrative numbers.)

## Rules

- Quote the numbers with their dates and the unit.
- Never turn a flow into a buy or sell call.

## What it never does

It never predicts the index, never acts on a flow and never places an order.

## Safety

Education and tooling, not financial advice. Past flows do not predict prices: a yes from the user is still needed for any trade. Nothing places an order
except `/trader-broker`, after `/trader-risk` passes and the user types an
explicit yes for that order.
