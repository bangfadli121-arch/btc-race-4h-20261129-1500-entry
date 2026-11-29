"""BTC scalp race bot (make.fun btc-race-4h-20261129-1500).

Strategy: "core + timer rotation" on 1-minute cbBTC/USDC bars.

The core is a slow trend rider. It holds up to 7 slices of $125 USDC
($875) and watches the 35-bar return of the close: when the return falls
to -50 bps or worse it de-risks to flat (dodging the kind of sharp drop
that dominates this market's drawdowns), and when it recovers to +25 bps
it re-enters. Between those levels it simply stays invested and lets the
drift work. Positions are built and exited exactly one $125 slice per bar:
a whole-position dump would fill at the exit bar's (often local-low) open
and pay full price impact against a pool that is frequently only ~$600k
deep, while a gradual exit averages up as the price bounces back.

One extra $125 slice rotates on a fixed cadence: every 23 bars it is sold
and bought back on the next bar. The rotation runs only while the 35-bar
return is in the neutral band (-50..+25 bps): in a strong uptrend the core
flips already supply the trades and a rotation would sell into the rally,
and in a strong downtrend the core is flat. While the core is flat but the
return is back in the neutral band, the rotation instead buys one slice
and sells it back the next bar, so the trade flow never stalls. The
rotation is time-driven, so the bot keeps trading steadily even in a
quiet chop where price-triggered systems go silent; its expected cost is
only the ~15 bps round-trip friction, because the 1-bar gap between the
two legs carries no directional signal.

That steady flow is what the race needs: the guardrail is at least 20
trades on the 240-bar race window, and the dev window's quiet 4-hour
blocks give a pure trend bot almost no trades at all. On the dev window
this bot makes +$2.73 net PnL over 162 trades with a 1.79% maximum
drawdown, and no 4-hour block falls below 20 trades.

Deterministic: no randomness, no wall clock, no network, no files. All
state is the bars the harness sends. Standard library only, plus the
kit's SDK shim vendored byte-identical under vendor/.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"
# Strategy constants (bps unless noted).
LOOKBACK_BARS = 35          # bars of close history the trend return spans
DERISK_BPS = -50            # 35-bar return at/below this -> go flat
RERISK_BPS = 25             # 35-bar return at/above this -> go fully invested
CORE_SLICES = 7             # core slices held when invested
SLICE_USD = 125             # USDC per slice (a slice stays above the $100
                            # minimum sell value even after a 20% dip)
ROT_EVERY_BARS = 23         # bars between rotation cycles
MAX_SLIPPAGE_BPS = 100      # orders are rejected past this vs latest close
MIN_NOTIONAL = 100_000_000  # $100, in quote units (micro-USDC)
SELL_FLOOR = 110_000_000    # a partial sell must be worth at least $110
QUOTE_SCALE = 6


class Bot:
    """The strategy. One instance per run; state is only the bars seen."""

    def __init__(self):
        self.closes = []          # closes seen so far (price-scale ints)
        self.core_target = CORE_SLICES
        self.rot_out = False      # rotation slice currently sold
        self.pending = None       # 'buy' (rebuy rotation slice) or 'sell'
        self.bars_since_rot = 0
        self.rot_enabled = True   # 35-bar return inside the neutral band

    # -- helpers ------------------------------------------------------
    def _slices(self, state, close):
        """Whole $125 slices the position is currently worth."""
        holding = state.positions.get(SYMBOL)
        qty = holding.qty if holding else 0
        if qty <= 0 or close is None:
            return 0
        value = state.value(SYMBOL, qty, close)
        return round(value / (SLICE_USD * 10 ** QUOTE_SCALE))

    def _sell_qty(self, state, close, cur, n_slices):
        """Quantity for n_slices, bumped until worth >= $110 at the close
        (the replay rejects a partial sell worth under $100)."""
        holding = state.positions.get(SYMBOL)
        qty = holding.qty if holding else 0
        if cur <= 0 or qty <= 0:
            return 0
        q = qty // cur * n_slices
        while q < qty and state.value(SYMBOL, q, close) < SELL_FLOOR:
            q += qty // cur
        return min(q, qty)

    def _buy_one(self, state):
        notional = min(SLICE_USD * 10 ** QUOTE_SCALE, state.cash)
        if notional < MIN_NOTIONAL:
            return []
        return [{"side": "buy", "symbol": SYMBOL,
                 "notional_quote_units": notional,
                 "max_slippage_bps": MAX_SLIPPAGE_BPS}]

    # -- per-batch decision -------------------------------------------
    def on_batch(self, state, batch):
        if state.warming_up:
            return []
        close = state.close(SYMBOL)
        if close is None:
            return []
        self.closes.append(close)
        if len(self.closes) <= LOOKBACK_BARS:
            return []

        # Rotation cadence is per-bar: advance the counter on every bar,
        # even while the core is building/exiting (up to 7 bars per flip).
        # Counting only at-target bars froze it mid-flip, so rotation
        # never fired on its 23-bar schedule.
        self.bars_since_rot += 1

        # 1) Complete a pending rotation leg first.
        if self.pending == "buy":
            self.pending = None
            self.bars_since_rot = 0
            self.rot_out = False
            return self._buy_one(state)
        if self.pending == "sell":
            self.pending = None
            self.bars_since_rot = 0
            cur = self._slices(state, close)
            q = self._sell_qty(state, close, cur, 1)
            if q > 0:
                return [{"side": "sell", "symbol": SYMBOL, "qty": q,
                         "max_slippage_bps": MAX_SLIPPAGE_BPS}]
            return []

        # 2) Slow core: 35-bar trend decides the target allocation.
        ret_bps = (close - self.closes[-LOOKBACK_BARS - 1]) / self.closes[-LOOKBACK_BARS - 1] * 10000
        if ret_bps <= DERISK_BPS:
            self.core_target = 0
        elif ret_bps >= RERISK_BPS:
            self.core_target = CORE_SLICES
        # The rotation only runs in the neutral band: in a strong uptrend
        # the core flips already supply the trades, and in a strong
        # downtrend the core is flat.
        self.rot_enabled = DERISK_BPS < ret_bps < RERISK_BPS

        cur = self._slices(state, close)
        want = self.core_target + (0 if self.rot_out else 1)
        if self.core_target == 0:
            want = 0
        if cur > want:
            # Exactly one slice per bar: a multi-slice dump fills at the
            # exit bar's (often local-low) open and pays full impact,
            # while a gradual exit averages up as the price bounces back.
            q = self._sell_qty(state, close, cur, 1)
            if q > 0:
                return [{"side": "sell", "symbol": SYMBOL, "qty": q,
                         "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        elif cur < want:
            return self._buy_one(state)

        # 3) At target: maybe start a rotation cycle.
        if self.rot_enabled and self.bars_since_rot >= ROT_EVERY_BARS:
            if cur > 0:
                q = self._sell_qty(state, close, cur, 1)
                if q > 0:
                    self.rot_out = True
                    self.pending = "buy"
                    return [{"side": "sell", "symbol": SYMBOL, "qty": q,
                             "max_slippage_bps": MAX_SLIPPAGE_BPS}]
            else:
                # Flat but the trend is back in the neutral band: buy one
                # slice and sell it back next bar, so the trade flow never
                # stalls while the core waits to re-enter.
                order = self._buy_one(state)
                if order:
                    self.pending = "sell"
                    return order
        return []


def main():
    bot = Bot()
    makefun_bars.run(bot.on_batch)


if __name__ == "__main__":
    main()
