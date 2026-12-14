---
name: trader-timemachine
description: >-
  Time Machine for NSE trades. Before you risk a rupee, replays the rest of the
  session 10,000 times from the share's own 5-minute bars, plus every past day
  the same opening-range setup fired. Use when the user says "what are the odds",
  "replay this trade", "run the time machine" or after trader-exit.
argument-hint: "[run | chart]"
---

# trader-timemachine

`${CLAUDE_SKILL_DIR}` is this skill's folder. It needs `../trader-common`. Data comes
from Upstox: the upstox MCP server's login, `UPSTOX_ACCESS_TOKEN` or
`UPSTOX_ANALYTICS_TOKEN` (also read from the file named by `UPSTOX_ENV_FILE`).
Never print a token or ask for one in the chat. All times are India time.

```bash
python3 "${CLAUDE_SKILL_DIR}/timemachine.py" run --until 15:10 --write   # reads trader/plan.json
python3 "${CLAUDE_SKILL_DIR}/timemachine.py" chart --from
```

It reads about 60 sessions (90 calendar days) of 5-minute bars and uses only
full 75-bar sessions before the plan's date. Flags: `--replays`, `--seed`,
`--window`, `--until`, `--offline`, `--json`, or give the plan as flags
(`--symbol --date --entry --stop --target --entry-time`).

## What it reads and writes

| file | what |
| --- | --- |
| `trader/plan.json` | read: the plan to replay |
| `trader/timemachine.json` | written by `run --write`: odds, price bands, history trades |
| `trader/cache/` | the instrument list |

## Steps

1. Run `run --until 15:10 --write` on the current plan.
2. Give the user the three odds, the history replay and the verdict line.
3. Say how many sessions it used.
4. Next: `/trader-budget`. The decision to trade is the user's.

## Rules

- Report target first, stop first and neither together, with the history replay.
  Never only the favourable number.
- It is a simulation, not a prediction: results, news and halts can do things
  those sessions never did. Charges and slippage are not included.
- An average R near zero means the rule showed no edge before costs: say so.
- It never places an order.

## Safety

- Education and tooling, not financial advice. A PASS is a rules check, not a recommendation.
- Paper trading by default (`"paper": true`). Going live is the user's own decision, in their own config.
- Nothing in this pack places an order except trader-broker, and only when all three hold: trader-risk
  passed that exact order today, the user typed an explicit yes for that one order in the chat, and the
  user clicked Allow once on Claude's own card because the order tool is set to "Needs approval"
  (Customize > Connectors > tool permissions). Never set an order tool to "Always allow".
- No options, margin, short selling or leverage unless the config allows it and the user confirms.
- Broker keys live in environment variables or the Claude Desktop config, never in the chat.
