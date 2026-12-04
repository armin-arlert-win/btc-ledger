# STRATEGY.md — Dip-Ride Partial

Bot for **BTC Ledger: Trade 14 Assets, Keep the Most BTC**
(`u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4`).
One file, `main.py` (Python 3.13, standard library only). It reads one
15-minute candle per line from stdin, answers exactly one decision per
line for that line's asset, reads until EOF, then exits.

## The idea

Crypto quoted in BTC mean-reverts in short bursts: a sharp 2-hour dip in
one asset is usually followed by a bounce, but the bounce often fails, so
the bot banks half the gain early and lets a trailing stop guard the
rest. It trades one asset at a time with the whole stack (buy 100%),
because splitting across three correlated assets only multiplies fees
and drawdown. In the practice window every filled trade was in RAY —
the strategy follows whichever asset dips, it does not pre-pick one.

## Exact rules (per asset, independent state)

Prices are integer pBTC (10^-12 BTC) per whole unit. All comparisons
are exact integer ratios — no floats anywhere.

- **History.** The bot keeps the closes it has received for each asset.
  `close[k-8]` is the 8th earlier close for that same asset (8 steps =
  2 hours). Fewer than 9 closes received: hold.
- **Entry.** If the bot holds none of the asset and
  `close[k] * 1000 < close[k-8] * 985` (close down more than 1.5% over
  8 steps) → `{"action":"buy","pct":100}`.
- **After entry.** Track `entry` = close at entry, `peak` = highest
  close since entry, `took` = whether the take-profit has filled.
- **Take-profit.** If not `took` and `close * 100 > entry * 104`
  (up more than 4% from entry) → `{"action":"sell","pct":50}`,
  set `took` when the sell fills.
- **Trailing stop.** If `close * 100 < peak * 97` (down more than 3%
  from the peak since entry) → `{"action":"sell","pct":100}`.
- **Otherwise hold.** A position still held at the end is closed by
  the harness; the bot never sends an order on the last step's
  authority (any order decided on the last step cannot fill anyway).

## The ledger (why this bot is not a broken bot)

The bot tracks its own books, exactly the way the house engine
settles orders — it never assumes a decision succeeded:

- **BTC balance** (starts 1,000,000,000,000 pBTC), **quantity per
  asset**, and **latest close per asset**. Total holdings
  `E = BTC + Σ value(qty, latest close)`, no fee.
- **Pending orders.** An order decided on a line fills at the open of
  that asset's *next* candle (`t + 15 min`). When the next line for the
  asset arrives the bot settles it first, before deciding:
  - buy: `qty = floor(floor(spend × 9970 / 10000) × 10^12 / open)`;
    BTC falls by `spend` at the fill. If `qty` floors to 0 the buy is
    rejected and no position is recorded.
  - sell: proceeds `floor(value(qty, open) × 9970 / 10000)`; BTC rises
    by the proceeds, quantity falls.
  - If the next line arrives later than `t + 15 min` the asset had no
    candle at the next step, so the order was rejected and nothing
    changed; a rejected buy also drops its entry/peak tracking.
- **Affordability.** A buy is only sent when `spend ≤ BTC − (spends of
  buys still waiting to fill)`. A sell is only sent when a real
  quantity is left after sells already waiting to fill, capped at the
  position held.
- **Sizing.** Buy spend is `floor(E × 100 / 100)`; sell quantity is
  `floor(floor(E × pct / 100) × 10^12 / latest close)`, capped at the
  position. Fee 0.3% on every fill, floored, exactly as the rules state.

## Backtest (practice window, 1 Dec 00:15Z – 4 Dec 00:00Z, 288 steps)

Replayed through an exact integer replay of the house engine
(`engine.py`, verified identical to the kit's own replay):

| Run | Score | Final BTC | Worst drawdown | Trades |
| --- | --- | --- | --- | --- |
| Full 288 steps | **1.0848** | 1.1201 | 3.15% | 10 (all RAY: 4 buys, 6 sells) |
| First half (144 steps) | 1.0274 | 1.0475 | 1.92% | 5 |
| Second half, fresh start (144 steps) | 0.9983 | 1.0454 | 4.50% | 7 |

Note on the halves: the second-half figure is a standalone run of a
fresh bot that has never seen the first half, so its first 8 steps have
no lookback. The full-window run — the one that counts — is 1.0848,
matching the coordinator's independent backtest (score 1.0848, final
1.1201 BTC, drawdown 3.15%, 10 trades) to four decimals, with the same
ten fills. Zero rejected orders in the full run. For reference, the
same replay gives the momentum baseline 1.0597 and buy-and-hold ETH
1.0689, so the partial-profit + trailing-stop combination is what
carries the score, not the dip entry alone. Honest limit: the edge is
directional — on a time-mirrored (inverted) practice window the same
rules score 0.7105, so a final window that trends steadily down
against every dip would hurt; the trailing stop is the only defence
there, and it is why the stop is kept tight at 3%.

## Risk controls

- **One position, whole stack, one exit rule.** No leverage, no
  averaging down, no second entry while holding. The worst case on any
  trade is bounded by the 3% trailing stop plus the gap between the
  decision close and the next open.
- **Take-profit at +4%** banks half before a bounce can reverse; the
  remaining half can only be lost back to 3% below its peak.
- **Fee-aware.** Every fill pays 0.3%; the entry needs a >1.5% dip and
  the exit needs +4% or a trailing stop, so no trade is placed for a
  move smaller than the round-trip fee.
- **No martingale, no re-entry chasing.** After a trailing-stop exit
  the bot only re-enters on a fresh >1.5% dip over 8 steps.

## Determinism

The decision is a pure function of the candles received so far: no
randomness, no clock, no network, no files, no environment. Two runs
on the same feed produce byte-identical decision streams (verified).
Invalid input (empty line, broken JSON, unknown asset, zero price) is
answered `{"action":"hold"}` and never breaks lockstep: one answer per
input line, nothing else on stdout, stderr empty.
