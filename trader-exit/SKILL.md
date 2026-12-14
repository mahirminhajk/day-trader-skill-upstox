---
name: trader-exit
description: >-
  Exit Planner for NSE intraday trades. Sets the stop and the target before the
  entry, rounded to the share's tick size, with a flat-by time of 15:10. Use when
  the user says "where is my stop", "set a target", "plan the exit" or after
  trader-entry triggers. It never places an order.
argument-hint: "[plan | show]"
---

# trader-exit

`${CLAUDE_SKILL_DIR}` is this skill's folder. It needs `../trader-common`. Data comes
from Upstox: the upstox MCP server's login, `UPSTOX_ACCESS_TOKEN` or
`UPSTOX_ANALYTICS_TOKEN` (also read from the file named by `UPSTOX_ENV_FILE`).
Never print a token or ask for one in the chat. All times are India time.

```bash
python3 "${CLAUDE_SKILL_DIR}/exit.py" plan --write                       # from trader/entry.json
python3 "${CLAUDE_SKILL_DIR}/exit.py" plan --stop or-low --target 1R --write
python3 "${CLAUDE_SKILL_DIR}/exit.py" plan --symbol INFY --entry 1200.4 --stop pct:0.5 --write
python3 "${CLAUDE_SKILL_DIR}/exit.py" show
```

Stops: `or-mid` (orb default), `or-low`, `price:X`, `pct:X`, `atr:K`.
Targets: `2R` (default), `1R`, `price:X`. Tick size is looked up from Upstox
(`--tick` overrides, `--no-tick-lookup` uses 0.05).

## What it reads and writes

| file | what |
| --- | --- |
| `trader/entry.json` | read: the triggered entry and its opening range |
| `trader/plan.json` | written by `plan --write`: entry, stop, target, risk, tick, flat_by |
| `trader/config.json` | `flat_by`, `min_reward_risk` |

## Steps

1. Run `plan --write` after a trigger (or with `--entry` to plan ahead).
2. Read the user the entry, stop, target, risk a share and flat-by time.
3. If it refuses, say why in its own words and do not work around it.
4. Next: `/trader-timemachine`, then `/trader-budget`.

## Rules

- The stop is set before the entry and is never moved further away.
- Out by 15:10 (`flat_by` in `trader/config.json`), before the broker's own
  intraday square-off.
- A stop is a plan, not a guarantee: a gap or a fast market can fill past it.
- It never places an order. Long side only.

## Safety

- Education and tooling, not financial advice. A PASS is a rules check, not a recommendation.
- Paper trading by default (`"paper": true`). Going live is the user's own decision, in their own config.
- Nothing in this pack places an order except trader-broker, and only when all three hold: trader-risk
  passed that exact order today, the user typed an explicit yes for that one order in the chat, and the
  user clicked Allow once on Claude's own card because the order tool is set to "Needs approval"
  (Customize > Connectors > tool permissions). Never set an order tool to "Always allow".
- No options, margin, short selling or leverage unless the config allows it and the user confirms.
- Broker keys live in environment variables or the Claude Desktop config, never in the chat.
