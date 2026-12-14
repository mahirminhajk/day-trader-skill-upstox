---
name: trader-analyst
description: >-
  Results Analyst for NSE companies. Lays out what a company reported: the
  last four quarters and years of revenue, operating and net profit with
  margins and growth, key ratios against the sector, and the shareholding
  pattern, from Upstox fundamentals. Use when the user says "how were INFY's
  results", "analyse the earnings", "is revenue growing", "what's the P/E",
  "who owns it", or "compare these companies".
argument-hint: "[symbols]"
---

# trader-analyst

Turns reported numbers into a short, honest summary. It does not say whether
a share is a buy.

```bash
python3 "${CLAUDE_SKILL_DIR}/facts.py" INFY
python3 "${CLAUDE_SKILL_DIR}/facts.py" INFY TCS --standalone
python3 "${CLAUDE_SKILL_DIR}/facts.py" INFY TCS --metrics trader/metrics.json
python3 "${CLAUDE_SKILL_DIR}/facts.py" INFY --json
```

It needs an Upstox token (log in with `upstox_login`). Amounts are Rs crore,
consolidated unless you ask for standalone.

## What the numbers mean

| column | meaning |
| --- | --- |
| revenue, net profit | as Upstox reports them for the period |
| growth | quarters: against the quarter before. Years: against the year before |
| op mgn, net mgn | operating and net profit as a share of revenue |
| ratios | P/E, P/B, ROE, ROCE and others, company against sector |
| holdings | promoters, FII, DII, mutual funds, public, by quarter |

## Read with care

- Upstox gives four periods, so **quarterly growth is quarter on quarter**,
  not the same quarter last year. Seasonal businesses swing for that reason.
- Banks and insurers report differently; a margin can be blank or odd.
- Sector ratios can look strange (a negative or tiny sector average). Say so
  instead of building a conclusion on it.
- Upstox does not supply the results press release or call transcript. For
  the reasons behind a number, point to the company's investor page.

## Steps

1. Run `facts.py` for the symbols.
2. Summarise in a few lines: revenue and profit direction, margin change, one
   or two ratios against the sector, and any change in promoter or FII
   holding. Name the period for every number.
3. Say what the numbers do not show.

## Rules

- Only numbers that the tool printed. No estimates, no price targets.
- No buy, sell or hold call.

## What it never does

It never fills a gap with a guess, never forecasts and never places an order.

## Safety

Education and tooling, not financial advice. Reported numbers describe the past. Nothing places an order
except `/trader-broker`, after `/trader-risk` passes and the user types an
explicit yes for that order.
