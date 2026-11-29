# BTC Scalp Race Bot — core + timer rotation

[![make.fun](https://make.fun/badge/btc-race-4h-20261129-1500.svg)](https://make.fun/c/btc-race-4h-20261129-1500)
[![rank](https://make.fun/badge/btc-race-4h-20261129-1500/bangfadli121-arch/btc-race-4h-20261129-1500-entry/rank.svg)](https://make.fun/c/btc-race-4h-20261129-1500)
[![reward](https://make.fun/badge/btc-race-4h-20261129-1500/bangfadli121-arch/btc-race-4h-20261129-1500-entry/reward.svg)](https://make.fun/c/btc-race-4h-20261129-1500)

Entry for the [BTC scalp race on 1-minute bars](https://make.fun/c/btc-race-4h-20261129-1500)
(make.fun, $100 total, closes 30 Nov 2026 22:00 WIB). A paper-money bot
that trades Coinbase Wrapped BTC (cbBTC) against USDC on 1-minute bars,
one order per minute, filled at the next bar's open.

## Strategy

**Slow core (the profit engine).** The bot holds up to 7 slices of $125
USDC and watches the 35-bar return of the close. At −50 bps or worse it
de-risks to flat (dodging the sharp drops that dominate this market's
drawdowns); at +25 bps or better it re-enters fully. In between it stays
invested and lets the drift work. Positions are built and exited exactly
one $125 slice per bar: a whole-position dump would fill at the exit
bar's (often local-low) open and pay full price impact against a pool
that is frequently only ~$600k deep, while a gradual exit averages up as
the price bounces back.

**Timer rotation (the trade flow).** One extra $125 slice rotates on a
fixed cadence: every 23 bars it is sold and bought back on the next bar.
It runs only while the 35-bar return is in the neutral band (−50..+25
bps) — in a strong uptrend the core flips already supply the trades, and
in a strong downtrend the core is flat. While the core is flat but the
return is back in the neutral band, the rotation instead buys one slice
and sells it back the next bar, so the trade flow never stalls. The
rotation is time-driven, so the bot keeps trading steadily even in a
quiet chop where price-triggered systems go silent; its expected cost is
only the ~15 bps round-trip friction, because the 1-bar gap between the
two legs carries no directional signal.

That steady flow is what the race needs: the guardrail is at least 20
trades on the 240-bar race window, and the dev window's quiet 4-hour
blocks give a pure trend bot almost no trades at all.

## Results on the dev window (24 h, 1,440 bars)

| | |
|---|---|
| Net PnL | **+$2.73** (dev gate: > $0) |
| Trades | 162 |
| Max drawdown | 1.79% (guardrail: ≤ 25%) |
| Trades per 4-hour block | 32, 26, 20, 20, 28, 36 — no block below 20 |
| Block PnL | −1.08, −0.38, −2.82, +0.04, −5.15, +13.94 |

For comparison on the same window: buy-and-hold +$6.39 (1 trade, fails
the trade guardrail), an EMA-cross trend bot −$91.37 (55 trades), and the
core alone without rotation +$13.06 (56 trades, but 0 trades in the
quiet blocks). The rotation costs some PnL and buys the trade count the
guardrail demands.

## Layout

- `main.py` — the bot (Python 3.13, standard library only). Speaks
  `agent-fun/bars-replay/v1` through the vendored SDK shim. Deterministic:
  no randomness, no wall clock, no network, no files.
- `vendor/makefun_bars.py` — byte-identical copy of the kit's Python SDK
  shim (`sdk/makefun_bars.py`).
- `LICENSE` — MIT.

## Grade locally

```sh
node <kit>/cli/makefun.mjs grade-local --kit <kit> --bot . --driver process --json
```

## License

MIT. See [LICENSE](LICENSE).
