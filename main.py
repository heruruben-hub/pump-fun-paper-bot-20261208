#!/usr/bin/env python3
"""Pump.fun 6H Paper Bot Sprint - deterministic rotation bot.

Strategy
--------
* Watch CreateEvents and remember each newly created mint (never rebuy a
  mint once it has been bought).
* Buy a new coin only once it shows at least 2 trades and the SDK's
  per-order cap (``max_buy_lamports`` - 1% of real quote reserves) is at
  least 0.02 SOL. Stake is ``min(0.08 SOL, cap)``, further limited by free
  cash after reserving the transaction fee, and at most 5 positions are
  ever open at once. Candidates are considered in sorted-mint order, so
  the rotation is fully deterministic for a given event stream. Each
  round trip is therefore at least 0.02 SOL (above the 0.01 SOL floor)
  and the 900-slot maximum hold keeps capital rotating across many coins.
* Sell the full position at +35% estimated value versus cost, at -25%,
  or after holding for more than 900 slots, whichever comes first. The
  bounded stake (<=0.08 SOL of 10 SOL capital, <=5 open) plus the -25%
  stop keeps drawdown far inside the 50% guardrail.
* Slippage tolerance: 1500 bps on buys, 2000 bps on sells.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

LAMPORTS_PER_SOL = 1_000_000_000
MIN_CAP_LAMPORTS = 20_000_000        # 0.02 SOL
MAX_STAKE_LAMPORTS = 80_000_000      # 0.08 SOL
MIN_TRADES = 2
MAX_OPEN_POSITIONS = 5
MAX_HOLD_SLOTS = 900
TAKE_PROFIT_RATIO = 1.35             # +35% value vs cost
STOP_LOSS_RATIO = 0.75               # -25% value vs cost
BUY_SLIPPAGE_BPS = 1500
SELL_SLIPPAGE_BPS = 2000

# Deterministic bot state (module-level; one process = one run).
_pending_new = {}    # mint -> slot first seen via CreateEvent
_bought = set()      # every mint ever bought (never rebuy)
_entry_slot = {}     # mint -> slot the buy order was issued / first held
_batch_counter = 0


def _get(obj, name, default=None):
    """Read a field from a dict or an object, whichever the SDK uses."""
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _call(obj, name, *args, default=None):
    fn = _get(obj, name)
    if callable(fn):
        try:
            return fn(*args)
        except Exception:
            return default
    return default


def _max_open(state):
    caps = _get(_get(state, "hello"), "caps")
    for key in ("max_open_positions", "max_positions", "max_open"):
        value = _get(caps, key)
        if isinstance(value, (int, float)) and value > 0:
            return min(MAX_OPEN_POSITIONS, int(value))
    return MAX_OPEN_POSITIONS


def _position_value_lamports(curve, token_amount):
    """Estimate position value from the bonding curve's virtual reserves."""
    virtual_quote = _get(curve, "virtual_quote_reserves")
    virtual_token = _get(curve, "virtual_token_reserves")
    if not token_amount or not virtual_quote or not virtual_token:
        return None
    try:
        return token_amount * virtual_quote / virtual_token
    except (TypeError, ZeroDivisionError):
        return None


def on_batch(*args):
    """Return a list of buy/sell orders for one batch of events."""
    global _batch_counter
    _batch_counter += 1

    # Accept either on_batch(state, batch) or on_batch(batch, state).
    state = batch = None
    for arg in args:
        if _get(arg, "curves") is not None or _get(arg, "positions") is not None:
            state = arg
        elif _get(arg, "events") is not None or _get(arg, "slot") is not None:
            batch = arg
    if state is None:
        return []

    slot = _get(batch, "slot")
    if not isinstance(slot, (int, float)):
        slot = _get(batch, "seq", _batch_counter)
    slot = int(slot)

    curves = _get(state, "curves") or {}
    positions = _get(state, "positions") or {}

    # 1) Remember newly created coins.
    for event in _get(batch, "events") or []:
        mint = _get(event, "mint")
        if not mint:
            continue
        kind = str(
            _get(event, "type")
            or _get(event, "kind")
            or _get(event, "event_type")
            or type(event).__name__
        )
        if "create" in kind.lower() and mint not in _bought:
            _pending_new.setdefault(mint, slot)

    orders = []

    # 2) Exits first: take profit, stop loss, or maximum hold time.
    for mint in sorted(positions):
        position = positions[mint]
        token_amount = _get(position, "token_amount") or 0
        if not token_amount:
            continue
        _entry_slot.setdefault(mint, slot)
        cost = _get(position, "cost_lamports") or 0
        value = _position_value_lamports(curves.get(mint), token_amount)
        held = slot - _entry_slot[mint]
        ratio = (value / cost) if (value is not None and cost) else None
        if (
            held > MAX_HOLD_SLOTS
            or (ratio is not None and ratio >= TAKE_PROFIT_RATIO)
            or (ratio is not None and ratio <= STOP_LOSS_RATIO)
        ):
            orders.append(
                {
                    "side": "sell",
                    "mint": mint,
                    "token_amount": token_amount,
                    "max_slippage_bps": SELL_SLIPPAGE_BPS,
                }
            )
            _pending_new.pop(mint, None)

    # 3) Entries: deterministic rotation over pending new coins.
    committed = _call(state, "committed_position_count", default=None)
    if not isinstance(committed, (int, float)):
        committed = len(positions)
    open_slots = _max_open(state) - int(committed)
    free_cash = _call(state, "free_cash_lamports", default=None)
    fee = _call(state, "tx_fee_lamports", default=0) or 0

    for mint in sorted(list(_pending_new)):
        if open_slots <= 0:
            break
        # Drop stale candidates so capital keeps rotating to fresh coins.
        if slot - _pending_new[mint] > MAX_HOLD_SLOTS:
            del _pending_new[mint]
            continue
        if mint in _bought or mint in positions:
            del _pending_new[mint]
            continue
        curve = curves.get(mint)
        if curve is None or _get(curve, "complete"):
            if curve is not None:
                del _pending_new[mint]
            continue
        if (_get(curve, "trades") or 0) < MIN_TRADES:
            continue
        cap = _call(state, "max_buy_lamports", mint, default=None)
        if not isinstance(cap, (int, float)) or cap < MIN_CAP_LAMPORTS:
            continue
        stake = int(min(MAX_STAKE_LAMPORTS, cap))
        if isinstance(free_cash, (int, float)):
            stake = int(min(stake, free_cash - fee))
            if stake < MIN_CAP_LAMPORTS:
                break
        orders.append(
            {
                "side": "buy",
                "mint": mint,
                "quote_lamports": stake,
                "max_slippage_bps": BUY_SLIPPAGE_BPS,
            }
        )
        _bought.add(mint)
        _entry_slot[mint] = slot
        del _pending_new[mint]
        open_slots -= 1
        if isinstance(free_cash, (int, float)):
            free_cash -= stake + fee

    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
