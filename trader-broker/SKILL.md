---
name: trader-broker
description: >-
  Order Executor for NSE shares through the upstox MCP server, sandbox by
  default, never without your yes. Shows each order as a plain ticket with the
  exact calls, records your yes word for word, then Claude's Allow once / Deny
  card asks again. Builds the sell ticket that closes a day trade by flat-by
  time, records fills and logs each trade's max loss. Use when the user says
  "place the order", "buy it", "execute", "close my position", "flatten",
  "get me out", or after /trader-risk passes.
argument-hint: "[order number]"
---

# trader-broker

The only skill here that can lead to a real order. Three gates, every time:

1. **trader-risk passed this exact order today** (matched by fingerprint).
2. **The user typed an explicit yes for this one order** in the chat.
3. **The user clicked Allow once** on Claude's permission card.

`${CLAUDE_SKILL_DIR}` below is this skill's folder.

```bash
python3 "${CLAUDE_SKILL_DIR}/ticket.py" show
python3 "${CLAUDE_SKILL_DIR}/ticket.py" approve --index 1 --reply "yes"
python3 "${CLAUDE_SKILL_DIR}/ticket.py" result --index 1 --status placed --broker-id ID --filled-qty 8 --filled-price 1200.40
python3 "${CLAUDE_SKILL_DIR}/ticket.py" fill --symbol INFY --side sell --qty 8 --price 1211.60
python3 "${CLAUDE_SKILL_DIR}/ticket.py" flatten --symbol INFY --qty 8
python3 "${CLAUDE_SKILL_DIR}/ticket.py" log
```

`ticket.py` never talks to the broker. It renders tickets, checks the reply,
and keeps the log in `trader/state/broker.json`.

## Setup: the upstox MCP server

1. Build the upstox MCP server and put your keys in its `.env` file. **Keys
   never go in the chat.**
2. Add it to Claude (`claude_desktop_config.example.json` here, or `.mcp.json`
   in Claude Code). `UPSTOX_MODE` is `sandbox` unless you change it.
3. Keep every tool that places, changes or cancels on **Needs approval** (in
   Claude Code, `"ask"` in settings, never `"allow"`):
   `place_order`, `modify_order`, `cancel_order`, `place_gtt_order`,
   `modify_gtt_order`, `cancel_gtt_order`. Block `place_multi_order`,
   `cancel_multi_order`, `exit_all_positions` and `convert_position`.
4. Check with `get_server_config`: the mode must match `"paper"` in
   `trader/config.json` (true = sandbox, false = live). If not, stop.

Live orders also need a static IP registered with Upstox.

## How an order is sent

| mode | entry | stop-loss | target |
| --- | --- | --- | --- |
| sandbox | `place_order` | a second `place_order` (SL-M) | an alert only |
| live | one `place_gtt_order` | in the same GTT | in the same GTT |

A live GTT entry is a LIMIT order (at the plan's entry for a market proposal),
so it may not fill. GTT and positions do not exist in the sandbox, and sandbox
orders never fill. **The live GTT path has not been tried with a real order.**
Try it first with 1 share while watching the Upstox app.

## Live GTT: the user sends it

For a real order, never call the order tools yourself. After the risk check,
tell the user to run this in their own terminal:

```bash
python3 "${CLAUDE_SKILL_DIR}/gtt.py" --index 1
```

It re-runs the risk check, shows the order and sends it only when they type it.

## The morning command

`morning.py` does scan, rank, plan, size and risk check, then sends up to
`max_trades_per_day` GTT orders after one typed confirmation. The user runs it
themselves; never run it for them except with `--dry-run`.

```bash
python3 "${CLAUDE_SKILL_DIR}/morning.py" --dry-run
python3 "${CLAUDE_SKILL_DIR}/morning.py" --saved      # the user sends what the dry run listed
python3 "${CLAUDE_SKILL_DIR}/morning.py"
```

## Steps: the entry

1. `ticket.py show`. Only READY tickets go to the user.
2. Show ONE ticket and ask "Place this order? Reply yes or no."
3. `ticket.py approve --index N --reply "<their words>"`. If it prints "Not
   recorded", ask again. Never turn a reply into a yes yourself.
4. In sandbox, call exactly the calls it printed, in order. In live mode do
   not call them: the user sends the order with `gtt.py` (above).
5. If the stop-loss call fails after the entry went through, tell the user at
   once: the position would have no stop.
6. `ticket.py result --index N --status placed|denied|failed` (with
   `--broker-id`, and the fill from `get_order_trades`). A failed order needs a
   new check and a new yes.

## Steps: out by the close

- trader-alerts watches the stop, the target and the flat-by time (15:10).
- Record each fill with `ticket.py fill`.
- To close: `get_positions`, then `ticket.py flatten`, then `/trader-risk`,
  then the ticket and the user's yes. **Cancel the open stop-loss or GTT
  first** (`cancel_order` or `cancel_gtt_order`), or it can sell the shares a
  second time and leave you short.

## What it never does

- Never places an order without all three gates, or two orders on one yes.
- Never places orders from a scheduled or background task.
- Never asks for, reads or repeats API keys.
- Never switches sandbox or `"paper"` to live. The user does that.
- Never promises a fill price.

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
