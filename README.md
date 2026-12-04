# BTC Ledger — Dip-Ride Partial

[![Competition](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![Rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/armin-arlert-win/btc-ledger/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![Reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/armin-arlert-win/btc-ledger/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

A trading bot for the [BTC Ledger](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4) bounty on [make.fun](https://make.fun). It starts with 1 BTC of paper money and trades ETH, SOL and RAY against BTC on 15-minute candles, scored on final BTC × (1 − worst drawdown).

## Strategy

**Dip-Ride Partial** — buy 100% of holdings when an asset's close has fallen more than 1.5% over 8 steps (2 hours), sell 50% at +4% from entry, and sell the rest on a 3% trailing stop from the peak since entry. The bot tracks its own ledger (BTC balance, quantities, pending fills) exactly the way the house engine settles orders, so it never assumes a decision succeeded. All money and price math is exact integer arithmetic in pBTC. See [STRATEGY.md](STRATEGY.md) for the exact rules, backtest and risk controls.

## Backtest (practice window, 288 steps)

| Score | Final BTC | Worst drawdown | Trades |
| --- | --- | --- | --- |
| **1.0848** | 1.1201 | 3.15% | 10 (all RAY) |

## Run

```sh
python3 main.py < candles.ndjson
```

One JSON candle per line in, exactly one decision per line out (`{"action":"hold"}` or `{"action":"buy","pct":N}` / `{"action":"sell","pct":N}`), exit cleanly at EOF. Python 3.13, standard library only, deterministic — no randomness, no clock, no network, no files.

## License

MIT — see [LICENSE](LICENSE).

<sub>Entered on [make.fun](https://make.fun/?ref=r8j1sy7t)</sub>
