# The Day Trader skill

11 Claude skills for day trading: scan thousands of charts, track breaking news, time every entry and exit, and replay every outcome before you risk a dollar.

This fork is for the **Indian market**: NSE intraday cash shares, rupees, India
time, with data from Upstox and orders through an Upstox MCP server. It is
adapted from [Jakeschincariol/day-trader-skill](https://github.com/Jakeschincariol/day-trader-skill)
(MIT). Long trades only for now; no futures or options.

No trade goes through until you say yes. Paper (Upstox sandbox) is the default.

## Install

Paste this into Claude:

```
https://github.com/mahirminhajk/day-trader-skill-upstox

install skill
```

Or as a plugin, in Claude Code:

```
/plugin marketplace add mahirminhajk/day-trader-skill-upstox
/plugin install day-trader-skill@day-trader-skill
```

Or copy the folders. Keep `trader-common` beside the others:

```bash
cp -r trader-* ~/.claude/skills/
```

The tools need Python 3.8 or newer. Nothing to pip install.

## Set up Upstox

1. You need an Upstox account, a developer app and the upstox MCP server
   (it places orders; these skills only read market data themselves).
2. Point the tools at the server's `.env`, or log in with `upstox_login`:

```bash
export UPSTOX_ENV_FILE=/path/to/upstock-mcp-server/.env
```

3. The MCP server starts in sandbox mode. Keys live in `.env`, never in the chat.
4. Live orders need a static IP registered with Upstox.

## The eleven

| command | what it does |
| --- | --- |
| `/trader-scanner` | Scans the most traded NSE shares for opening-range breakouts, flags and bounces. |
| `/trader-news` | New headlines and near corporate actions for your shares. |
| `/trader-entry` | Watches a setup bar by bar and says when it triggers. |
| `/trader-exit` | Sets the stop and target before you enter, on the tick size. |
| `/trader-timemachine` | Replays the rest of the session 10,000 times from the share's own bars. |
| `/trader-risk` | Checks each order against your limits, charges and circuit limits. |
| `/trader-budget` | Sizes the position to your budget and max loss, charges included. |
| `/trader-broker` | Turns an approved order into Upstox calls, never without your yes. |
| `/trader-alerts` | Rings on a price, a stop, the flat-by time or the open. |
| `/trader-analyst` | Quarterly and yearly results, ratios and shareholding. |
| `/trader-fiidii` | FII and DII buying and selling, and FII index futures positions. |

## How to use it

Everything lands in a `trader/` folder, and each skill reads what the last one
wrote:

```
scanner -> news -> entry -> exit -> timemachine -> budget -> risk -> broker
```

```bash
python3 trader-scanner/scan.py universe                  # top NSE shares by turnover
python3 trader-scanner/scan.py orb --at 10:15
python3 trader-entry/entry.py check INFY --setup orb
python3 trader-exit/exit.py plan --stop or-mid --target 2R --write
python3 trader-timemachine/timemachine.py run --write
python3 trader-budget/size.py --write
python3 trader-risk/check.py
python3 trader-broker/ticket.py show
python3 trader-alerts/alerts.py add --from-plan
python3 trader-news/news.py --tickers INFY
python3 trader-analyst/facts.py INFY
python3 trader-fiidii/flows.py
```

Default limits (edit `trader/config.json`): Rs 50,000 budget, Rs 500 max loss
per trade, Rs 1,500 a day, 3 trades a day, no new entries before 9:30 or after
14:45, flat by 15:10.

```bash
python3 -m unittest discover -s tests
```

The tests run offline on small made-up data. They check the arithmetic and the
rules, not that any setup makes money.

## Fine print

**Not financial advice.** Most people who day trade lose money. You can lose
money.

**No trade goes through until you say yes.** Keep the order tools on "Needs
approval", never "Always allow".

**Sandbox has no bracket orders**, no positions, and its orders never fill. The
target is only an alert there. The live GTT bracket has not been tried with a
real order: start with one share.

**A stop is a plan, not a guarantee.** It can fill worse than its price.

**The Time Machine is a simulation, not a prediction.**

**Limits.** Upstox allows about 2,000 requests in 30 minutes, so the scanner
covers the top 500 shares (200 for opening-range scans). Special sessions such
as Muhurat trading are not handled. Taxes are not computed.

## Files

```
trader-common/      shared Upstox client, NSE clock, charts, charges
trader-*/           one folder per skill: SKILL.md and its tool
tests/              unittest suite and offline fixtures
```

MIT. Original skill pack by [Jake Schincariol](https://opusjake.ai).
