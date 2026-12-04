#!/usr/bin/env python3
"""Dip-Ride Partial -- BTC Ledger bot (agent-fun/btc-ledger/v1).

Reads one 15-minute candle per line (JSON, prices as integer strings in
pBTC per whole unit), answers exactly one decision per line for that
line's asset, reads until EOF, then exits cleanly.

Strategy, per asset: buy 100% of total holdings when the close has fallen
more than 1.5% over the last 8 steps (2 hours); after entry, sell 50% the
first time the close rises 4% above the entry close, and sell everything
left when the close falls 3% below the highest close since entry.

Ledger: the bot tracks its own BTC balance, each asset's quantity, and
the one order still waiting to fill, exactly the way the house engine
settles them -- an order fills at the next candle's open, is rejected
when the asset has no candle at the next step, and a buy is only sent
when the tracked BTC balance covers it. Every money/price calculation
is exact integer arithmetic; no floats, no randomness, no clock, no
network, no files. The decision is a pure function of the candles seen
so far, so two runs on the same feed answer identically.
"""

import json
import sys

STEP_MS = 15 * 60 * 1000
START_PBTC = 10 ** 12
QTY_SCALE = 10 ** 12
FEE_NUM = 9970
FEE_DEN = 10000
ASSETS = ("ETH", "SOL", "RAY")

# Signal thresholds, as exact integer ratios (no floats anywhere):
#   entry:  close * 1000 < close_8_ago * 985   (drop > 1.5% over 8 steps)
#   take-profit: close * 100 > entry * 104     (rise > 4% from entry)
#   trailing stop: close * 100 < peak * 97     (fall > 3% from peak)
ENTRY_NUM, ENTRY_DEN = 985, 1000
PROFIT_NUM, PROFIT_DEN = 104, 100
TRAIL_NUM, TRAIL_DEN = 97, 100

HOLD = '{"action":"hold"}\n'


def after_fee(amount):
    """Amount left after the 0.3% fee, floored."""
    return (amount * FEE_NUM) // FEE_DEN


def value(qty, price):
    """BTC value (pBTC) of qty units at price pBTC per unit, floored."""
    return (qty * price) // QTY_SCALE


class AssetState:
    """Per-asset view: close history, open position, pending order."""

    __slots__ = ("closes", "entry", "peak", "took", "pending")

    def __init__(self):
        self.closes = []      # closes received for this asset, in order
        self.entry = 0        # close at entry (0 = no open position)
        self.peak = 0         # highest close since entry
        self.took = False     # take-profit 50% sell already filled
        # pending order: None, or dict(side, t, spend, qty, took_mark)
        #   buy:  spend = pBTC reserved; sell: qty = units to sell.
        self.pending = None


class Ledger:
    """The bot's own books: BTC balance, quantities, latest closes."""

    def __init__(self):
        self.btc = START_PBTC
        self.qty = {a: 0 for a in ASSETS}
        self.latest = {}
        self.assets = {a: AssetState() for a in ASSETS}

    def equity(self):
        """Total holdings E: BTC plus positions at latest closes, no fee."""
        total = self.btc
        for asset, qty in self.qty.items():
            if qty:
                total += value(qty, self.latest[asset])
        return total

    def waiting_buys(self):
        """pBTC already promised to buy orders still waiting to fill."""
        total = 0
        for state in self.assets.values():
            pending = state.pending
            if pending is not None and pending["side"] == "buy":
                total += pending["spend"]
        return total

    def settle_pending(self, asset, t, open_price):
        """Settle this asset's pending order against the arriving candle.

        A fill happens only when this candle is the very next step after
        the order (t == order_t + 15 min) and the open is usable. A later
        candle means the asset had no candle at the next step, so the
        order was rejected and nothing changed; a buy that never filled
        never opened a position, so its entry tracking is dropped too.
        """
        state = self.assets[asset]
        pending = state.pending
        if pending is None:
            return
        if t == pending["t"] + STEP_MS and open_price > 0:
            if pending["side"] == "buy":
                qty = (after_fee(pending["spend"]) * QTY_SCALE) // open_price
                if qty == 0:
                    # Rejected at the fill: no position ever existed.
                    state.entry = 0
                    state.peak = 0
                    state.took = False
                else:
                    self.btc -= pending["spend"]
                    self.qty[asset] += qty
            else:
                proceeds = after_fee(value(pending["qty"], open_price))
                self.btc += proceeds
                self.qty[asset] -= pending["qty"]
                if pending["took_mark"]:
                    state.took = True
            state.pending = None
        elif t > pending["t"] + STEP_MS:
            # No candle at the next step: order rejected, nothing moved.
            if pending["side"] == "buy":
                state.entry = 0
                state.peak = 0
                state.took = False
            state.pending = None
        # t < order_t + STEP_MS cannot happen on a well-formed feed; the
        # order simply stays pending until its fill step arrives.


def decide(ledger, asset, t, close):
    """One decision for this asset's candle. Returns a JSON line."""
    state = ledger.assets[asset]
    state.closes.append(close)
    ledger.latest[asset] = close
    held = ledger.qty[asset] > 0

    if held:
        if state.entry == 0:
            # Defensive: a filled position whose entry was lost (can only
            # happen after a rejected order) is re-anchored at this close
            # instead of comparing against a stale zero entry.
            state.entry = close
            state.peak = close
            state.took = False
        if close > state.peak:
            state.peak = close
        # Take-profit first: sell half the first time we are 4% up. If
        # that sell cannot be placed, fall through to the trailing stop
        # instead of holding blindly.
        if not state.took and close * PROFIT_DEN > state.entry * PROFIT_NUM:
            answer = try_sell(ledger, asset, t, 50, took_mark=True)
            if answer is not HOLD:
                return answer
        # Trailing stop: 3% below the peak since entry, sell everything.
        if close * TRAIL_DEN < state.peak * TRAIL_NUM:
            return try_sell(ledger, asset, t, 100, took_mark=False)
        return HOLD

    # Not holding: dip entry needs 8 earlier closes for this asset.
    if len(state.closes) < 9:
        return HOLD
    if close * ENTRY_DEN >= state.closes[-9] * ENTRY_NUM:
        return HOLD
    # Buy 100% of total holdings -- but only if the tracked BTC balance
    # covers it after the buys already waiting to fill.
    spend = ledger.equity()  # pct 100
    if spend <= 0 or spend > ledger.btc - ledger.waiting_buys():
        return HOLD
    state.entry = close
    state.peak = close
    state.took = False
    state.pending = {"side": "buy", "t": t, "spend": spend, "qty": 0,
                     "took_mark": False}
    return '{"action":"buy","pct":100}\n'


def try_sell(ledger, asset, t, pct, took_mark):
    """Sell pct% of total holdings of this asset, if a real position is
    left to sell after the sells already waiting to fill."""
    state = ledger.assets[asset]
    want = (ledger.equity() * pct) // 100
    qty = (want * QTY_SCALE) // ledger.latest[asset]
    already_selling = 0
    pending = state.pending
    if pending is not None and pending["side"] == "sell":
        already_selling = pending["qty"]
    left = ledger.qty[asset] - already_selling
    if left <= 0:
        return HOLD
    if qty > left:
        qty = left
    if qty <= 0:
        return HOLD
    state.pending = {"side": "sell", "t": t, "spend": 0, "qty": qty,
                     "took_mark": took_mark}
    return '{"action":"sell","pct":%d}\n' % pct


def parse_line(line):
    """Return (asset, t, open, close) for a well-formed candle line, or
    None for anything else (empty, broken, zero price, unknown asset)."""
    try:
        obj = json.loads(line)
    except (ValueError, TypeError):
        return None
    if not isinstance(obj, dict):
        return None
    asset = obj.get("asset")
    t = obj.get("t")
    open_s = obj.get("open")
    close_s = obj.get("close")
    if asset not in ASSETS:
        return None
    if isinstance(t, bool) or not isinstance(t, int):
        return None
    if not isinstance(open_s, str) or not isinstance(close_s, str):
        return None
    if not open_s.isdigit() or not close_s.isdigit():
        return None
    open_price = int(open_s)
    close = int(close_s)
    if open_price <= 0 or close <= 0:
        return None
    return asset, t, open_price, close


def main():
    ledger = Ledger()
    out = sys.stdout
    for line in sys.stdin:
        parsed = parse_line(line)
        if parsed is None:
            out.write(HOLD)
            out.flush()
            continue
        asset, t, open_price, close = parsed
        ledger.settle_pending(asset, t, open_price)
        out.write(decide(ledger, asset, t, close))
        out.flush()


if __name__ == "__main__":
    main()
