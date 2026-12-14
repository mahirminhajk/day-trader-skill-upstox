---
name: trader-scanner
description: >-
  Chart Scanner for the Indian market. Scans NSE cash stocks with Upstox data
  for setups: opening-range breakouts, flags, oversold bounces. Keeps the most
  traded NSE shares, runs a scan of daily closes (20-day closing-high breakout,
  bull flag, reclaimed the 20-day average, oversold, oversold bounce) and an
  intraday opening-range breakout scan on 5-minute bars, then writes
  trader/watchlist.json for trader-news and trader-entry. Use when the user
  says "scan the market", "find me setups", "what is breaking out", "opening
  range breakouts", "scan for bull flags", "oversold stocks", "build my
  watchlist" or "what should I look at today".
argument-hint: "[universe | daily | orb] [--at HH:MM]"
---

# trader-scanner

The first step of a day trade: read many NSE charts and list the ones that
match a rule. A scan is a list of charts that match a rule, not a list of
stocks to buy. Most people who day trade lose money; the scanner does not
change that.

`${CLAUDE_SKILL_DIR}` below is this skill's folder. It needs `../trader-common`.

```bash
python3 "${CLAUDE_SKILL_DIR}/scan.py" universe                # weekly, during or after a session
python3 "${CLAUDE_SKILL_DIR}/scan.py" daily                   # before the open or after the close
python3 "${CLAUDE_SKILL_DIR}/scan.py" daily --symbols RELIANCE,TCS,INFY
python3 "${CLAUDE_SKILL_DIR}/scan.py" orb                     # after 9:35 AM IST
python3 "${CLAUDE_SKILL_DIR}/scan.py" orb --at 10:15
python3 "${CLAUDE_SKILL_DIR}/scan.py" orb --holding           # only those still above the range now
python3 "${CLAUDE_SKILL_DIR}/rank.py"                        # after orb: order the list by fixed rules
python3 "${CLAUDE_SKILL_DIR}/scan.py" orb --now "2026-12-11 10:15"   # replay a past session
```

Flags: `--min-price` (Rs 20), `--min-volume` (daily, 100,000), `--size`
(universe, 500), `--max-symbols` (orb, 200), `--or-minutes` (15), `--until`
(14:45, or `no_entries_after` in `trader/config.json`), `--symbols`,
`--watchlist`, `--limit`, `--no-write`, `--show`, `--json`.

## Token

Data needs an Upstox token. The scanner uses, in order, the upstox MCP
server's login (`upstox_login`), `UPSTOX_ACCESS_TOKEN`, then
`UPSTOX_ANALYTICS_TOKEN`, read from the environment or from the file named by
`UPSTOX_ENV_FILE` (point it at the MCP server's `.env`). Never print a token or
ask the user to paste one into the chat.

## What it reads and writes

| file | what |
| --- | --- |
| `trader/universe.txt` | written by `universe`: `SYMBOL\|Name`, most traded first |
| `trader/watchlist.json` | written by `daily` and `orb`: `hits[].symbol` are NSE trading symbols |
| `trader/cache/` | instrument list, holidays and daily candles |

## Data and limits

- Upstox allows 2,000 requests per 30 minutes and charts cost one request a
  symbol, so the scanner reads the 500 most traded shares (orb: the top 200),
  not all of NSE. Say that when you report results.
- `universe` ranks by the turnover of the current or last session.
- Daily setups use closes only. Today's bar counts after 3:30 PM IST.
- A chart is usable for orb only when every 5-minute bar from 9:15 to the
  cutoff is there.
- Holidays come from Upstox. Special sessions such as Muhurat trading are not
  handled.

## Steps

1. About once a week: `scan.py universe`.
2. Before the open: `scan.py daily`. Report the counts and the top few.
3. After 9:35 AM IST (10:15 is the classic): `scan.py orb`.
4. The user picks one chart. Hand it on to `/trader-news`, then
   `/trader-entry`. Never pick for them.

## Rules

- Say what was scanned: how many symbols, how many were usable, and the time of
  the data.
- Say "matched a rule", never "a buy" or "a good trade".
- Never print a P&L, a return or a profit figure.
- It never places, sizes or checks an order.

## Ranking the list

When the user asks which share to look at, run `scan.py orb`, then `rank.py`.
Present its order with the rules it used. The first one is the top of a rule
ranking, not a recommendation: say that, and that the rules are not proven.
If nothing passes, say so and do not pick one anyway.

## Daily journal

`journal.py record` saves the top 10 (and top 3) at 9:45, 10:15 and 11:00,
`journal.py review` measures them after 3:30 PM with the missed winners and a
rule comparison, and `journal.py week` adds up the last 7 days. It sends
nothing. Do not change a rule from a few days of results; say how many trades
the figure comes from.

`backtest.py --days 30` replays the same rules on past sessions and writes
journal/backtest-DATE-Nd/report.md. It runs every version in `versions.py`
on the same candles. Never edit a tested version; add a new one. Report net after charges, not only R, and say
that past results do not show what comes next.

## Safety

- Education and tooling, not financial advice. A PASS is a rules check, not a recommendation.
- Paper trading by default (`"paper": true`). Going live is the user's own decision, in their own config.
- Nothing in this pack places an order except trader-broker, and only when all three hold: trader-risk
  passed that exact order today, the user typed an explicit yes for that one order in the chat, and the
  user clicked Allow once on Claude's own card because the order tool is set to "Needs approval"
  (Customize > Connectors > tool permissions). Never set an order tool to "Always allow".
- No options, margin, short selling or leverage unless the config allows it and the user confirms.
- Broker keys live in environment variables or the Claude Desktop config, never in the chat.
