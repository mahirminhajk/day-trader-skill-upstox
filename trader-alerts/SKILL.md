---
name: trader-alerts
description: >-
  Price Alerts for NSE shares. Rings when a price, stop, target, percent move,
  time or the opening bell hits. Turns the trade plan into a stop, a target
  and a "flat by close" alert, using Upstox quotes and the NSE calendar, and
  writes trader/prices.json for sizing and the risk check. Use when the user
  says "alert me when", "tell me if INFY hits", "watch my stop", "is the market
  open", "get me a price", or right after /trader-exit writes a plan.
argument-hint: "[symbol] [price]"
---

# trader-alerts

An alert is information, never an order: nothing is sold by this skill. In
live mode the GTT order holds the stop and target at the broker; in sandbox
only the stop-loss order does, and the target is just an alert.

`${CLAUDE_SKILL_DIR}` below is this skill's folder.

```bash
python3 "${CLAUDE_SKILL_DIR}/alerts.py" clock                          # NSE open or closed
python3 "${CLAUDE_SKILL_DIR}/alerts.py" add --from-plan                # stop, target, flat by close
python3 "${CLAUDE_SKILL_DIR}/alerts.py" add --opening-bell
python3 "${CLAUDE_SKILL_DIR}/alerts.py" add --symbol INFY --stop 1194.80
python3 "${CLAUDE_SKILL_DIR}/alerts.py" add --symbol INFY --target 1211.60
python3 "${CLAUDE_SKILL_DIR}/alerts.py" add --at 15:10 --label "flat by close"
python3 "${CLAUDE_SKILL_DIR}/alerts.py" add --symbol TCS --pct 3
python3 "${CLAUDE_SKILL_DIR}/alerts.py" check                          # exit 0 = something rang
python3 "${CLAUDE_SKILL_DIR}/alerts.py" quote INFY --write             # -> trader/prices.json
python3 "${CLAUDE_SKILL_DIR}/alerts.py" quote --holdings --write
python3 "${CLAUDE_SKILL_DIR}/alerts.py" list
python3 "${CLAUDE_SKILL_DIR}/alerts.py" reset infy-plan-stop
```

`--now "2026-10-19 15:10"` pins the clock (India time). It needs an Upstox
token; holidays cover the current year. NSE hours are 9:15 to 15:30.
Special sessions such as Muhurat trading are not handled.

## What it reads and writes

| file | what |
| --- | --- |
| `trader/plan.json` | the trade, for `add --from-plan` |
| `trader/alerts.json` | the rules (`alerts.example.json` here) |
| `trader/state/alerts.json` | which rules rang, so each rings once |
| `trader/prices.json` | latest quotes, for trader-budget and trader-risk |
| `trader/portfolio.json` | symbols held, for `quote --holdings` |

## Rule types

| type | rings when | rings again |
| --- | --- | --- |
| `above` / `target` | price at or above `price` | after `reset`, or on its own if `"rearm": true` and the price fell back |
| `below` / `stop` | price at or below `price` | same |
| `pct_move` | moved `pct` percent from the previous close (or `ref`), optional `direction` up or down | once per day at most |
| `time` | the India clock passed `at` ("15:10") on a trading day | once per trading day |
| `opening_bell` | the NSE is open | once per trading day |

A rule with `"date"` is watched on that India date only; `--from-plan` rules
carry the plan's date, so yesterday's stop never rings today.

## Quotes

Quotes come from Upstox, one request for all symbols. Each price in
`trader/prices.json` keeps its trade time, and trader-risk only uses one under
15 minutes old. A price can pass a level between two checks. If the token has
expired, log in again with `upstox_login`.

## Steps

1. After trader-exit writes the plan, run `add --from-plan` and confirm the
   stop, the target and the flat-by time back to the user.
2. Run `check` every few minutes while the trade is open (a scheduled task or
   `/loop`).
3. Say what rang in one line each. On a stop or target ring, check
   `get_order_book` and record any fill with trader-broker. In sandbox, a
   target ring means: cancel the stop-loss order, then `flatten`. Never act
   for the user.

## Rules

- An alert is a fact about a price or the clock. Say it as a fact.
- Never present a quote as live. The fill price may differ.
- Confirm every new rule back to the user: symbol, type, level, day.

## What it never does

It never places, cancels or changes an order, never claims a quote is
live, and never predicts where a price is going.

## Safety

- Education and tooling, not financial advice. A PASS is a rules check, not a recommendation.
- Paper trading by default (`"paper": true`), and the upstox MCP server starts in sandbox mode. Going live
  is the user's own decision, in their own config.
- Nothing in this pack places an order except trader-broker, and only when all three hold: trader-risk
  passed that exact order today, the user typed an explicit yes for that one order in the chat, and the
  user clicked Allow once on Claude's own card because the order tool is set to "Needs approval".
  Never set an order tool to "Always allow".
- No options, margin, short selling or leverage unless the config allows it and the user confirms.
- Upstox keys live in the MCP server's `.env` or environment variables, never in the chat.
