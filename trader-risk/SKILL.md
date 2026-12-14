---
name: trader-risk
description: >-
  Risk Manager for NSE intraday cash trades. Checks every proposed order
  against your limits, Upstox charges and the day's circuit limits, and
  prints PASS or BLOCK with reasons before anything reaches the broker.
  Getting out is never blocked by a day limit. Use when the user says "check
  my order", "is this safe", "risk check", "can I take this trade", "how much
  have I risked today", or before /trader-broker, always.
argument-hint: "[path to orders.json]"
---

# trader-risk

The gate between a proposal and the broker. A BLOCK is final for that order.
Most people who day trade lose money; these limits keep losses small, they do
not make a trade win.

`${CLAUDE_SKILL_DIR}` below is this skill's folder.

```bash
python3 "${CLAUDE_SKILL_DIR}/check.py"                           # trader/ files; writes trader/state/risk.json
python3 "${CLAUDE_SKILL_DIR}/check.py" --no-write --json
python3 "${CLAUDE_SKILL_DIR}/check.py" --now "2026-10-19 10:15"  # India time
```

Loss limits may be percentages (`max_loss_per_trade_pct`,
`max_daily_loss_pct`) of the budget, and `"budget": "upstox"` uses the live
cash balance instead of the figure in `trader/portfolio.json`.

It needs an Upstox token (holidays, charges, circuit limits). Without one,
buys are blocked.

## Entries and exits

An **entry** opens or adds to a position. An **exit** only reduces what you
hold and is checked for format, symbol and short sales only; every other rule
becomes a warning.

## The checks

Orders are checked in file order, as if each passed order had filled.

| check | blocks when |
| --- | --- |
| format | bad symbol, side, quantity, type, or an incomplete bracket |
| asset | a future or option while `allow_options` is false; not an NSE share symbol |
| short | selling more than you hold |
| blocked | the symbol is on the `blocked` list |
| size / position / cash | over or under the order limits, over the position cap, into the buffer, or margin |
| stop | no stop while `require_stop` is true, or on the wrong side |
| loss | qty x (entry minus stop) **plus charges** over `max_loss_per_trade_inr` |
| circuit | the stop is at or under the lower circuit, or the entry is at the upper circuit |
| market | charges or circuit limits could not be looked up |
| reward:risk | under `min_reward_risk` (price only, before charges) |
| daily loss / trades | over `max_daily_loss_inr` or `max_trades_per_day` |
| window | outside `no_entries_before` to `no_entries_after`, or NSE closed (weekend, holiday, outside 9:15 to 15:30) |
| duplicate / daily limit | same symbol and side again today, or over `max_orders_per_day` |

A target above the upper circuit is a warning. The entry is the limit price,
or for a market order the higher of the plan's entry and a price under 15
minutes old. Holidays cover the current year only.

## Steps

1. Refresh the price if it may have moved (trader-alerts).
2. Run `check.py`. Exit code 0 means all passed, 1 means something was blocked.
3. Report order by order: max loss with charges, reward:risk, today's limits
   used, and for a BLOCK the reason and the fix. Never change a limit yourself.
4. If an order changes in any way, check it again; verdicts are tied to the
   exact order and expire at the end of the day.

## Rules

- A PASS only means the order may be shown to the user. It is not a yes.
- Every number comes from the config, the order, the portfolio, the prices, the log or Upstox.

## What it never does

It never places or edits an order, loosens a limit, blocks a sell that only
gets the user out, or treats a PASS as the user's yes.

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
