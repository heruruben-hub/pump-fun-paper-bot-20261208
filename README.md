# Pump.fun 6H Paper Bot Sprint

[![make.fun](https://img.shields.io/badge/make.fun-Pump.fun_6H_Paper_Bot_Sprint-blue)](https://make.fun/competitions/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8)
[![Rank](https://img.shields.io/badge/rank-pending-lightgrey)](https://make.fun/competitions/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8)
[![Reward](https://img.shields.io/badge/reward-%242-green)](https://make.fun/competitions/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8)

A deterministic rotation paper-trading bot for the make.fun competition
`u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8`
(repository: `heruruben-hub/pump-fun-paper-bot-20261208`).

## Strategy

- Watches `CreateEvent`s and remembers each newly created mint; a mint is
  never bought twice.
- Buys a new coin only once it has at least 2 trades and the SDK order cap
  (`max_buy_lamports`, 1% of real quote reserves) is at least 0.02 SOL.
  Stake is `min(0.08 SOL, cap)`, limited by free cash after the transaction
  fee, with at most 5 positions open at once. Candidates are considered in
  sorted-mint order, so the rotation is fully deterministic.
- Sells the full position at +35% estimated value versus cost, at -25%, or
  after holding more than 900 slots — whichever comes first. Bounded stakes
  (≤0.08 SOL of 10 SOL capital) plus the stop loss keep drawdown well inside
  the 50% guardrail, while the maximum hold keeps capital rotating across
  many coins with round trips of at least 0.02 SOL.
- Slippage tolerance: 1500 bps on buys, 2000 bps on sells.

## Run

```bash
python3 main.py
```

The vendored SDK in `vendor/makefun_bot.py` drives the bot via
`makefun_bot.run(on_batch)`.

## License

MIT — see [LICENSE](LICENSE).

Built for [make.fun](https://make.fun/r/kh6903y0) — referral code `kh6903y0`.
