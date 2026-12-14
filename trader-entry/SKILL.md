---
name: trader-entry
description: >-
  Entry Timer for NSE shares. Watches a setup bar by bar and says the moment to
  get in: an opening-range breakout or a close above a level, on 5-minute or
  1-minute Upstox bars. Use when the user says "tell me when to buy", "has it
  triggered", "watch this breakout" or "when do I get in". It never places an order.
argument-hint: "[check | watch | watchlist] SYMBOL"
---

# trader-entry

`${CLAUDE_SKILL_DIR}` is this skill's folder. It needs `../trader-common`. Data comes
from Upstox: the upstox MCP server's login, `UPSTOX_ACCESS_TOKEN` or
`UPSTOX_ANALYTICS_TOKEN` (also read from the file named by `UPSTOX_ENV_FILE`).
Never print a token or ask for one in the chat. All times are India time.

```bash
python3 "${CLAUDE_SKILL_DIR}/entry.py" check INFY --write      # status now -> trader/entry.json
python3 "${CLAUDE_SKILL_DIR}/entry.py" watch INFY --until 14:45
python3 "${CLAUDE_SKILL_DIR}/entry.py" watchlist               # every hit in trader/watchlist.json
python3 "${CLAUDE_SKILL_DIR}/entry.py" check INFY --setup level --level 1210
```

Flags: `--or-minutes` (15), `--interval 5m|1m`, `--level`, `--min-volume-x`,
`--now "2026-12-11 10:15"` to replay, `--offline`, `--json`.

## What it reads and writes

| file | what |
| --- | --- |
| `trader/watchlist.json` | read by `watchlist`: the scanner's `hits[].symbol` |
| `trader/entry.json` | written by `check --write` and `watch`: status, time, price, range |
| `trader/config.json` | `no_entries_before`, `no_entries_after` |

## Steps

1. The user names one share (from the scanner or their own list).
2. Run `check SYMBOL --write` and read the status back in plain words.
3. If it is waiting and the user wants it watched, run `watch SYMBOL`.
4. On a trigger, go to `/trader-exit` before anything is bought.

## Rules

- orb: the first completed bar after the range (from 9:15) that CLOSES above its
  high. A wick is not a trigger.
- No entries before 9:30 or after 14:45 (`no_entries_before` and
  `no_entries_after` in `trader/config.json`).
- A trigger that is some minutes old is a different trade: say how old it is
  and where the price is now.
- Next step after a trigger: `/trader-exit`, before buying.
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
