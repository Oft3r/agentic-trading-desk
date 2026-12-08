#!/usr/bin/env python3
"""
order_ticket.py
===============
Deterministic order-ticket sizing and preflight for the Groww (NSE) desk.

The desk is recommend-only: this script does not place anything. It turns a
framework decision into a ticket the user can type into the Groww app, or into
NO TICKET with the reasons, so the limits are arithmetic and not judgment.

Ticket shape (fixed): exchange NSE, product CNC (delivery), order type MARKET,
validity DAY, whole-share quantity. Indian equities have no fractional shares,
so a buy whose size budget is below one share is NO TICKET, never "1 share".

Buy sizing:
    budget = min(base_pct * account_value, cap)   (halved for TACTICAL REBOUND)
    qty    = floor(budget / ltp)
Buy checks (each failure -> NO TICKET):
    qty >= 1
    cash_available - qty*ltp >= reserve_pct * account_value   (cash reserve)
    new_positions_so_far < max_new                             (per session)
    ltp within price_tol of the price the analysis used
    ltp strictly inside the circuit band (not at upper/lower circuit)
Sell: qty = shares held (whole position) unless --qty is given (<= held);
    checks price tolerance and circuit band (a stock at lower circuit may have
    no buyers: the ticket is flagged, not refused, since exits are uncapped).

Usage:
  python3 scripts/order_ticket.py --side buy --symbol RELIANCE --ltp 1327.1 \
      --analysis-price 1322.1 --account-value 500000 --cash-available 120000 \
      --circuit-low 1283.3 --circuit-high 1362.5 [--half] [--new-positions 0] [--json]
  python3 scripts/order_ticket.py --side sell --symbol RELIANCE --ltp 1327.1 \
      --analysis-price 1322.1 --held 12 --circuit-low 1283.3 --circuit-high 1362.5
  python3 scripts/order_ticket.py            # self-test

stdlib only. Python 3.9+.
"""
from __future__ import annotations
import argparse
import json
import math
import sys
from typing import Optional

# Defaults = the Recommendation limits in SKILL.md. Change them there and here together.
BASE_PCT = 0.03          # 3% of account value per new position
CAP_INR = 100_000        # ₹1,00,000 per buy ticket
RESERVE_PCT = 0.15       # keep 15% of account value in cash
MAX_NEW = 3              # new positions per session
PRICE_TOL = 0.01         # LTP within 1% of the analysis price


def ticket(side: str, symbol: str, ltp: float, analysis_price: float,
           circuit_low: Optional[float], circuit_high: Optional[float],
           account_value: Optional[float] = None, cash_available: Optional[float] = None,
           half: bool = False, new_positions: int = 0, held: Optional[float] = None,
           qty: Optional[int] = None,
           base_pct: float = BASE_PCT, cap: float = CAP_INR, reserve_pct: float = RESERVE_PCT,
           max_new: int = MAX_NEW, price_tol: float = PRICE_TOL) -> dict:
    side = side.lower()
    reasons: list[str] = []
    flags: list[str] = []
    if side not in ("buy", "sell"):
        raise ValueError("side must be buy or sell")
    if ltp <= 0 or analysis_price <= 0:
        raise ValueError("ltp and analysis price must be > 0")

    drift = abs(ltp / analysis_price - 1)
    if drift > price_tol:
        reasons.append(f"LTP {ltp} is {drift:.2%} from the analysis price {analysis_price} (> {price_tol:.0%}): re-run the analysis")
    if circuit_low is None or circuit_high is None:
        reasons.append("circuit band unknown (get_quotes_and_depth lowPriceRange/highPriceRange): cannot rule out a circuit")
    else:
        if side == "buy" and ltp >= circuit_high:
            reasons.append(f"at upper circuit ({circuit_high}): no sellers, do not chase")
        if side == "sell" and ltp <= circuit_low:
            flags.append(f"at lower circuit ({circuit_low}): the sell may not fill today")

    out: dict = {"symbol": symbol, "side": side.upper(), "exchange": "NSE", "product": "CNC",
                 "order_type": "MARKET", "validity": "DAY"}

    if side == "buy":
        if account_value is None or cash_available is None:
            raise ValueError("buy needs --account-value and --cash-available")
        budget = min(base_pct * account_value, cap) * (0.5 if half else 1.0)
        q = math.floor(budget / ltp)
        out.update(budget=round(budget, 2), quantity=q, est_value=round(q * ltp, 2))
        if new_positions >= max_new:
            reasons.append(f"already {new_positions} new positions this session (max {max_new})")
        if q < 1:
            reasons.append(f"size budget ₹{budget:,.0f} is below one share at ₹{ltp:,.2f} (no fractional shares on NSE)")
        reserve = reserve_pct * account_value
        if cash_available - q * ltp < reserve:
            reasons.append(f"would leave ₹{cash_available - q * ltp:,.0f} cash, below the {reserve_pct:.0%} reserve ₹{reserve:,.0f}")
    else:
        if held is None or held <= 0:
            reasons.append("no shares held: nothing to sell (no short selling)")
            q = 0
        else:
            q = int(held) if qty is None else int(qty)
            if q < 1 or q > held:
                reasons.append(f"sell quantity {q} must be between 1 and shares held {held:g}")
        out.update(quantity=q, est_value=round(q * ltp, 2))

    out["status"] = "NO TICKET" if reasons else "TICKET"
    out["reasons"] = reasons
    out["flags"] = flags
    return out


def render(t: dict) -> str:
    if t["status"] == "NO TICKET":
        L = [f"NO TICKET  {t['side']} {t['symbol']}"] + [f"  ✗ {r}" for r in t["reasons"]]
    else:
        L = [f"TICKET  {t['side']} {t['quantity']} × {t['symbol']}  ·  {t['exchange']} · {t['product']} · "
             f"{t['order_type']} · {t['validity']}  ·  est ₹{t['est_value']:,.2f}"]
    L += [f"  ⚠ {f}" for f in t["flags"]]
    return "\n".join(L)


def _self_test() -> int:
    print("[self-test — no arguments]\n", file=sys.stderr)
    band = dict(circuit_low=900.0, circuit_high=1100.0)
    # 3% of 5,00,000 = 15,000 -> 15 shares at 1000
    t = ticket("buy", "AAA", 1000.0, 1000.0, account_value=500_000, cash_available=200_000, **band)
    assert t["status"] == "TICKET" and t["quantity"] == 15, t
    # cap binds: 3% of 1 crore = 3,00,000 -> capped at 1,00,000 -> 100 shares
    t = ticket("buy", "AAA", 1000.0, 1000.0, account_value=10_000_000, cash_available=5_000_000, **band)
    assert t["quantity"] == 100, t
    # half size
    t = ticket("buy", "AAA", 1000.0, 1000.0, account_value=500_000, cash_available=200_000, half=True, **band)
    assert t["quantity"] == 7, t
    # below one share
    t = ticket("buy", "MRF", 140000.0, 140000.0, account_value=500_000, cash_available=200_000,
               circuit_low=120000.0, circuit_high=160000.0)
    assert t["status"] == "NO TICKET" and "below one share" in t["reasons"][0], t
    # cash reserve
    t = ticket("buy", "AAA", 1000.0, 1000.0, account_value=500_000, cash_available=80_000, **band)
    assert t["status"] == "NO TICKET" and any("reserve" in r for r in t["reasons"]), t
    # price drift / upper circuit / session cap / unknown band
    assert ticket("buy", "AAA", 1020.0, 1000.0, account_value=500_000, cash_available=200_000, **band)["status"] == "NO TICKET"
    assert ticket("buy", "AAA", 1100.0, 1100.0, account_value=500_000, cash_available=200_000, **band)["status"] == "NO TICKET"
    assert ticket("buy", "AAA", 1000.0, 1000.0, account_value=500_000, cash_available=200_000, new_positions=3, **band)["status"] == "NO TICKET"
    assert ticket("buy", "AAA", 1000.0, 1000.0, account_value=500_000, cash_available=200_000,
                  circuit_low=None, circuit_high=None)["status"] == "NO TICKET"
    # sells
    t = ticket("sell", "AAA", 1000.0, 1000.0, held=12, **band)
    assert t["status"] == "TICKET" and t["quantity"] == 12, t
    assert ticket("sell", "AAA", 1000.0, 1000.0, held=0, **band)["status"] == "NO TICKET"
    assert ticket("sell", "AAA", 1000.0, 1000.0, held=5, qty=6, **band)["status"] == "NO TICKET"
    t = ticket("sell", "AAA", 900.0, 900.0, held=5, **band)
    assert t["status"] == "TICKET" and t["flags"], t
    print("self-test OK")
    return 0


def main() -> int:
    if len(sys.argv) == 1:
        return _self_test()
    ap = argparse.ArgumentParser(description="Order-ticket sizing and preflight (Groww / NSE, recommend-only).")
    ap.add_argument("--side", required=True, choices=["buy", "sell"])
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--ltp", type=float, required=True)
    ap.add_argument("--analysis-price", type=float, required=True, help="last close used by score.py")
    ap.add_argument("--circuit-low", type=float, help="get_quotes_and_depth lowPriceRange")
    ap.add_argument("--circuit-high", type=float, help="get_quotes_and_depth highPriceRange")
    ap.add_argument("--account-value", type=float)
    ap.add_argument("--cash-available", type=float, help="get_available_margin_details equity cnc_balance_available")
    ap.add_argument("--half", action="store_true", help="TACTICAL REBOUND: half size")
    ap.add_argument("--new-positions", type=int, default=0, help="new-position tickets already issued this session")
    ap.add_argument("--held", type=float, help="shares held (sells)")
    ap.add_argument("--qty", type=int, help="partial sell quantity (default: whole position)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    t = ticket(a.side, a.symbol.upper(), a.ltp, a.analysis_price, a.circuit_low, a.circuit_high,
               account_value=a.account_value, cash_available=a.cash_available, half=a.half,
               new_positions=a.new_positions, held=a.held, qty=a.qty)
    print(json.dumps(t, indent=1, ensure_ascii=False) if a.json else render(t))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
