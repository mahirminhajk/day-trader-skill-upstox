---
name: trader-budget
description: >-
  Budget Manager for NSE intraday cash trades. Sizes every position to your
  budget and max loss per trade, including Upstox brokerage and taxes. Reads
  the plan from trader-exit, says which limit decided the share count, and
  writes ONE proposed bracket order to trader/orders.json. Nothing is placed.
  Use when the user says "how many shares", "size this trade", "how much
  should I buy", "I have Rs 50,000", "I only want to risk Rs 500 a trade",
  "set my rules", or after /trader-exit writes a plan.
argument-hint: "[budget in rupees]"
---

# trader-budget

Turns a plan (buy at 1200.40, stop 1194.80) into an exact share count inside
rules the user sets once. The further the stop, the fewer shares. It writes a
proposal only. Day trading loses most people money; sizing keeps each loss
small, it does not make a trade win.

`${CLAUDE_SKILL_DIR}` below is this skill's folder.

```bash
python3 "${CLAUDE_SKILL_DIR}/size.py"                    # trader/plan.json + trader/config.json
python3 "${CLAUDE_SKILL_DIR}/size.py" --write            # write trader/orders.json
python3 "${CLAUDE_SKILL_DIR}/size.py" --limit --write    # a limit order at the plan's entry
python3 "${CLAUDE_SKILL_DIR}/size.py" --no-charges       # offline: no brokerage lookup
```

`--now "2026-10-19 10:15"` pins the clock (India time). A plan for another
day is refused.

## Step 1: set the rules once

If `trader/config.json` does not exist, copy `config.example.json` there and
ask the user for each value:

- **budget**: `"upstox"` reads the cash available to trade in the Upstox
  account on every run, or give a fixed rupee number.
- **max_loss_per_trade_pct** / **max_daily_loss_pct**: the loss limits as a
  percentage of the budget (example 1 and 3). When set, they replace the
  `_inr` values below.
- **cash_buffer_pct**: how much stays in cash (10).
- **max_loss_per_trade_inr**: most one trade may lose, charges included (500).
- **max_position_pct**, **max_order_inr**, **min_order_inr**: 75, 40000, 500.
- **max_daily_loss_inr** (1500), **max_trades_per_day** (3), **min_reward_risk** (1.0),
  **require_stop** (true), **no_entries_before** / **no_entries_after**
  ("09:30" / "14:45") and **flat_by** ("15:10"), all India time.
- **blocked**: symbols they never want to trade.
- Keep **paper** true until they have watched it work in sandbox.

## Step 2: size the trade

Whole shares. The size is the smallest of:

| limit | shares |
| --- | --- |
| max loss | `max_loss_per_trade_inr` / risk a share (entry minus stop) |
| position cap | budget x `max_position_pct` / entry |
| max order | `max_order_inr` / entry |
| cash | (budget minus buffer) / entry, never more than the cash in `trader/portfolio.json` |

Then the charges for buying at the entry and selling at the stop (brokerage,
STT, exchange fees, GST, stamp duty, from Upstox) are added, and shares come
off until loss plus charges fits the max loss. If Upstox cannot be reached
the report says charges are not included; trader-risk will then block.
Margin is off unless `allow_margin` is true. Then the cash and position
limits are multiplied by `max_leverage` (default 2), never more than Upstox
gives that share; the loss limits do not change. A gap past the stop loses
on the whole position, so tell the user when a size uses margin. The report
shows what Upstox would block for the position. To check shares before
choosing:

```bash
python3 "${CLAUDE_SKILL_DIR}/margin.py" BSE MANKIND
```

Say plainly that leverage does not shrink a loss: it applies to the full
position value.

It refuses, and writes no order, when the size is zero, the order is under
the minimum, reward:risk is under the minimum, the stop or target is on the
wrong side, the plan is old, the symbol is blocked or the plan is a short.
Say the reason in one line.

## Step 3: show the user

Show the limits, which one decided the size, the shares, the rupees, the
charges and the max loss. A stop is an order, not a promise. Then hand over
to `/trader-risk`.

## Weights mode

`--weights RELIANCE=50,INFY=50` or `--targets FILE` splits a budget by weight
(`--prices trader/prices.json` for whole shares). These plain buys have no
stop, so trader-risk blocks them while `require_stop` is true. Charges are not
included here.

## Rules

- Proposals only. This skill never calls an order tool.
- Never size money the user has not said is for this.
- Every number comes from the config, the plan, the prices or Upstox.
- Never say what a trade will make.

## What it never does

It never places or schedules an order, raises a limit, shrinks a stop to fit
more shares, or sizes options, margin or short positions.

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
