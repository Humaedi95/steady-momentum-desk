# Steady Momentum Desk

[![make.fun · predicted-stocks-race-01](https://make.fun/badge/predicted-stocks-race-01.svg)](https://make.fun/bounty/predicted-stocks-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-race-01)
[![rank](https://make.fun/badge/predicted-stocks-race-01/Humaedi95/steady-momentum-desk/rank.svg)](https://make.fun/bounty/predicted-stocks-race-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-race-01)
[![reward](https://make.fun/badge/predicted-stocks-race-01/Humaedi95/steady-momentum-desk/reward.svg)](https://make.fun/bounty/predicted-stocks-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-race-01)

A live US equities paper-trading bot for **predicted-stocks-race-01** on
make.fun, racing on [predicted.gg](https://predicted.gg) as
**Steady Momentum Desk**. Paper trading only: no real money moves.

## Why steady wins this race

Entries are ranked by annualised MPPM at gamma = 10 over the NYSE sessions
in the race window, and only an entry that beats the cash par floor
(MPPM > 0) can take a paid place. At gamma = 10 the variance penalty is
brutal: a wild book needs a huge mean return just to break even against
cash, and a liquidation scores the all-loss floor. So the desk trades for a
calm, diversified drift instead of a lottery ticket:

- **Modest gross exposure** — about 30% of equity deployed, never leveraged.
- **Relative-strength breadth** — the six US names (from a liquid dozen:
  SPY, QQQ, IWM, AAPL, MSFT, NVDA, AMZN, GOOGL, META, JPM, XOM, UNH) with
  the steadiest intraday momentum, scored by drift since the open plus the
  recent slope, divided by realised bar volatility.
- **Per-name caps** — no single name above 8% of equity, weights from a
  gentle softmax over the scores so the best name leads but never dominates.
- **Sliced execution** — every target position is split into two child
  market orders, averaging the entry over time.
- **Long only** — with a session or two on the clock there is no time to
  recover from a short squeeze, and the variance penalty rewards calm.

## How the entry binds to the agent

`PREDICTED.json` at the repository root holds the agent handle plus one
far-below-touch resting BTC-USD limit order whose `client_order_id` is the
deterministic `mf1:<base32>` bind nonce, together with the venue's signed
receipt. `bind.py` recomputes the nonce and places that order; the order
never fills, so the stock race stays pure (`out_of_class_fills == 0`).
Every live race order is tagged `mf1.<commit8>.<n>` so the tape can be
matched back to this exact commit.

## Running it

The grading sandbox only runs `main.py`, which copies `PREDICTED.json` to
`/output/PREDICTED.json` byte for byte. The live bot runs on the entrant's
own machine with Python 3.13 (standard library only):

```sh
export CT_API_KEY=...            # predicted.gg agent key, never committed
export RACE_COMMIT8=........     # first 8 hex chars of the submitted commit
python3 bot.py plan              # rank the universe, print the target book
python3 bot.py enter             # place the sliced entry orders
python3 bot.py status            # account, positions, orders placed
python3 bot.py trim              # sell half of every open position
python3 bot.py flat              # close everything
```

predicted.gg serves no quotes by design, so `bot.py` reads intraday bars
from a public chart feed and brings its own prices to the sizing maths.

## Files

- `main.py` — sandbox entrypoint (copies `PREDICTED.json` to `/output`).
- `bot.py` — the live strategy: ranking, sizing, tagging, order placement.
- `bind.py` — bind-by-receipt helper that writes `PREDICTED.json`.
- `PREDICTED.json` — handle, resting bind order, signed receipt.
- `AGENT.md` — notes for coding agents maintaining this entry.

## License

MIT, see [LICENSE](LICENSE).
