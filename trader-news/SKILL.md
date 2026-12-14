---
name: trader-news
description: >-
  News Monitor for NSE shares. Shows only what is new from Upstox News for
  the shares you watch or hold, with today's move and any dividend, bonus,
  split or rights ex date in the next week. Use when the user says "any news
  on INFY", "why is this moving", "what's the news on my watchlist", "morning
  briefing", "monitor the news", or after /trader-scanner finds setups.
argument-hint: "[symbols]"
---

# trader-news

A chart can look perfect while the company is about to report or go ex
dividend. This skill checks that for every share on the watchlist and tells
you only what is new.

```bash
python3 "${CLAUDE_SKILL_DIR}/news.py"                        # watchlist + plan + portfolio
python3 "${CLAUDE_SKILL_DIR}/news.py" --tickers INFY TCS --hours 12
python3 "${CLAUDE_SKILL_DIR}/news.py" --all --json
```

It needs an Upstox token (log in with `upstox_login`).

## What it reads and writes

| file / feed | what |
| --- | --- |
| `--tickers`, else `trader/watchlist.json` | the scanner's hits |
| `trader/plan.json` | the trade you are planning |
| `trader/portfolio.json` | what you hold |
| Upstox `/v2/news` | headlines, up to 30 symbols a request |
| Upstox corporate actions | ex dates from today to 7 days ahead, marked `!` |
| Upstox full quote | today's move against the previous close |
| `trader/state/news.json` | what has been shown, kept 30 days |

## The rules

- **Headlines are leads, not facts.** Open the story before saying something
  happened. Link it. If you cannot read it, say so.
- **Say what it touches.** Each item lists its symbols and keyword tags:
  results, analyst, regulatory, deal, capital, people, risk. The tags are a
  rough guess from the words, not a judgement.
- **MOVING** marks 3% or more from yesterday's close (`--move-pct`). A move
  with no headline is worth saying too.
- Exchange filings are not included. For anything that matters, check the
  company's announcements on nseindia.com.

## Steps

1. Run `news.py`. Exit code 1 means nothing new. `--dry-run` leaves the state
   alone.
2. Read what matters first: `!` lines, results, regulatory and risk items,
   and MOVING symbols.
3. Write a short brief per symbol: what happened, source and link, the move,
   and why it matters to the setup.
4. If it changes the picture (results today, an ex date inside the trade), say
   so before `/trader-entry` and `/trader-exit`.

## What it never does

- Never invents a story, quote or number.
- Never trades on news or tells the user to buy or sell because of it.
- Never predicts what the share will do.

## Safety

Education and tooling, not financial advice. This skill only reads and reports. Nothing places an order
except `/trader-broker`, after `/trader-risk` passes and the user types an
explicit yes for that order.
