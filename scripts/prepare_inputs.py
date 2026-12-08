#!/usr/bin/env python3
"""
prepare_inputs.py
=================
Turns raw Groww MCP output into the inputs of macro_pillar.py / score.py,
deterministically, so Step 0 is code and not judgment.

Inputs (each a saved MCP response; both the bare {"result": ...} JSON and the
[{"type": "text", "text": "<json>"}] wrapper the harness writes when a result is
too large for context are accepted):

  --candles SYM=FILE ...  fetch_historical_candle_data, daily (interval 1440),
                          one file per symbol. The response does not say which
                          instrument it resolved, so the symbol is given here.
  --ltp FILE ...          get_ltp responses covering every symbol in --candles.
  --calendar FILE         resolve_market_time_and_calendar called with
                          time_period_unit="day", period_relative_position=
                          "previous", number_of_periods=1 (gives today in IST,
                          market status, and the previous trading session).

What it does, per symbol:

  1. IDENTITY CHECK. Groww's candle tool resolves names fuzzily and does not
     echo what it matched: verified 2026-12-08, "Nifty50 Equal Weight" (INDEX)
     returned NIFTY Bank, and "Nippon India ETF Long Term Gilt" returned a
     different ETF. So the candle dated the previous session must equal the
     LTP's prev_close (within 0.25%). Otherwise the series is some other
     instrument, or stale, and the symbol is EXCLUDED. A symbol with no LTP
     entry is excluded too: nothing to check it against.
  2. Drops candles without a close and duplicate dates (Groww does not
     interpolate: holidays are simply absent, so no bar is synthetic).
  3. Step 0, makes the last bar today's, using the broker's own calendar:
       - last bar is today and the market is open         -> provisional
       - last bar is today and the session is over        -> final
       - last bar is the previous session and today's
         session is open or over (no candle for today yet) -> append LTP
                                                             (provisional/final)
       - last bar is the previous session, pre-open /
         weekend / holiday                                 -> nothing appended
       - last bar older than the previous session          -> STALE, excluded
     Regular session: 09:15-15:30 IST. India has no daylight saving, so IST is
     a fixed UTC+05:30 and no tz database is needed.

Output (in --out):
  closes.json         per-symbol report: bars, appended mode, warnings
  ticker_<SYM>.json   {symbol, close} for score.py (add --macro-score / --holding there)
  macro_input.json    {as_of, market: "IN", series} for macro_pillar.py, if any
                      of the macro basket symbols are present

Run with no arguments for the self-test.

stdlib only. Python 3.9+.
"""
from __future__ import annotations
import argparse
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), "IST")
SESSION_OPEN = (9, 15)
SESSION_CLOSE = (15, 30)
# Must match macro_pillar.MARKET_PROFILES["IN"].
MACRO_SYMBOLS = ["NIFTY", "EQUAL50ADD", "NIFTYSMALL", "LTGILTBEES", "NIFTYAUTO", "NIFTYFMCG"]
MIN_BARS = 220
IDENTITY_TOL = 0.0025  # 0.25%


# --------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------

def load_response(path: str) -> dict:
    """Returns the `result` object of a saved Groww MCP response."""
    with open(path) as f:
        raw = json.load(f)
    if isinstance(raw, list):  # [{"type":"text","text":"<json>"}] wrapper
        texts = [x.get("text", "") for x in raw if isinstance(x, dict) and x.get("type") == "text"]
        raw = json.loads("".join(texts))
    if "result" not in raw:
        raise ValueError(f"{path}: no 'result' key — not a Groww MCP response")
    return raw["result"] | {"_timestamp": raw.get("result_timestamp")}


def parse_result_timestamp(ts: str) -> datetime:
    # "2026-12-08 Tuesday 04:46:40 PM IST"
    m = re.match(r"(\d{4}-\d{2}-\d{2}) \w+ (\d{1,2}:\d{2}:\d{2} [AP]M)", ts or "")
    if not m:
        raise ValueError(f"cannot parse result_timestamp '{ts}'")
    return datetime.strptime(f"{m.group(1)} {m.group(2)}", "%Y-%m-%d %I:%M:%S %p").replace(tzinfo=IST)


def load_calendar(path: str) -> dict:
    r = load_response(path)
    now = parse_result_timestamp(r["_timestamp"])
    status = r.get("current_time_market_status", {}).get("equity_non_fno")
    if status not in ("open", "closed"):
        raise ValueError(f"calendar: unexpected equity_non_fno status '{status}'")
    data = r.get("data") or []
    if len(data) != 1 or "date" not in data[0]:
        raise ValueError("calendar: call resolve_market_time_and_calendar with "
                         "time_period_unit='day', period_relative_position='previous', number_of_periods=1")
    return {"now": now, "open": status == "open",
            "trading_day": bool(r.get("is_today_trading_day")),
            "prev_session": data[0]["date"]}


def load_ltps(paths: list[str]) -> dict[str, dict]:
    """symbol -> ltp row. NSE rows win over BSE rows for the same symbol."""
    out: dict[str, dict] = {}
    for p in paths:
        rows = load_response(p).get("ltp_results", {})
        for key, row in rows.items():
            sym = row.get("symbol")
            if not sym:
                continue
            if sym not in out or key.startswith("NSE-"):
                out[sym] = row
    return out


def load_candles(path: str) -> list[dict]:
    return load_response(path).get("candles") or []


# --------------------------------------------------------------------------
# Core
# --------------------------------------------------------------------------

def prepare(candles_by_sym: dict[str, list[dict]], ltps: dict[str, dict], cal: dict) -> dict:
    now = cal["now"]
    today = now.date().isoformat()
    prev = cal["prev_session"]
    hm = (now.hour, now.minute)
    session_over = cal["trading_day"] and not cal["open"] and hm >= SESSION_CLOSE
    traded_today = cal["open"] or session_over

    report = {}
    for sym, raw in candles_by_sym.items():
        rep = {"bars_total": len(raw), "real_bars": 0, "last_bar": None,
               "appended": "none", "status": "ok", "warnings": []}
        report[sym] = rep

        by_date: dict[str, float] = {}
        for c in raw:
            if c.get("close") is None or not c.get("timestamp"):
                continue
            by_date[c["timestamp"][:10]] = float(c["close"])  # later duplicate wins
        dates = sorted(by_date)
        rep["real_bars"] = len(dates)
        if not dates:
            rep["status"] = "excluded"
            rep["warnings"].append("no candles with a close")
            continue
        last = dates[-1]
        rep["last_bar"] = last
        closes = [by_date[d] for d in dates]

        q = ltps.get(sym)
        if q is None:
            rep["status"] = "excluded"
            rep["warnings"].append("no LTP row for this symbol; cannot verify the candles are this instrument")
            continue
        if last > today:
            rep["status"] = "excluded"
            rep["warnings"].append(f"last bar {last} is after today {today}")
            continue
        if last < prev:
            rep["status"] = "excluded"
            rep["warnings"].append(f"STALE: last bar {last} is older than the previous session {prev}")
            continue
        if prev not in by_date:
            rep["status"] = "excluded"
            rep["warnings"].append(f"no candle for the previous session {prev}; cannot verify identity")
            continue
        pc = q.get("prev_close")
        if pc is None or abs(by_date[prev] / float(pc) - 1) > IDENTITY_TOL:
            rep["status"] = "excluded"
            rep["warnings"].append(
                f"IDENTITY MISMATCH: candle close on {prev} is {by_date[prev]} but {sym} prev_close is {pc} — "
                f"the candle series is probably another instrument (fetch it by trading symbol)")
            continue

        if last == today:
            if cal["open"]:
                rep["appended"] = "provisional (today's candle)"
                rep["warnings"].append("intraday (partial bar): last bar is a live price, flags on it can flip by the close")
            elif session_over:
                rep["appended"] = "final (today's candle)"
            else:
                rep["appended"] = "provisional (today's candle)"
                rep["warnings"].append("today's candle present but market is closed before the close time; treating as partial")
        elif traded_today:  # last == prev
            closes.append(float(q["ltp"]))
            if cal["open"]:
                rep["appended"] = "provisional (LTP)"
                rep["warnings"].append("intraday (partial bar): last bar is a live price, flags on it can flip by the close")
            else:
                rep["appended"] = "final (LTP)"
        # else: pre-open / weekend / holiday — last bar is the latest completed session

        n = len(closes)
        rep["closes_used"] = n
        if n < MIN_BARS:
            rep["warnings"].append(f"only {n} bars (<{MIN_BARS}): EMA200 / long-term trend partial")
        rep["_close"] = closes
    return {"as_of": today, "now_ist": now.isoformat(timespec="minutes"),
            "market_open": cal["open"], "prev_session": prev, "symbols": report}


def write_outputs(res: dict, out: str) -> None:
    os.makedirs(out, exist_ok=True)
    series = {}
    for sym, rep in res["symbols"].items():
        closes = rep.pop("_close", None)
        if closes is None:
            continue
        with open(os.path.join(out, f"ticker_{sym}.json"), "w") as f:
            json.dump({"symbol": sym, "close": closes}, f)
        if sym in MACRO_SYMBOLS:
            series[sym] = closes
    if series:
        with open(os.path.join(out, "macro_input.json"), "w") as f:
            json.dump({"as_of": res["as_of"], "market": "IN", "series": series}, f)
    with open(os.path.join(out, "closes.json"), "w") as f:
        json.dump(res, f, indent=1)


def print_summary(res: dict) -> None:
    print(f"as_of {res['as_of']}  (now {res['now_ist']}, market {'OPEN' if res['market_open'] else 'closed'}, "
          f"previous session {res['prev_session']})")
    for sym, rep in sorted(res["symbols"].items()):
        tag = rep["status"].upper() if rep["status"] != "ok" else f"{rep['closes_used']} bars, appended={rep['appended']}"
        print(f"  {sym:12} {tag}" + (f"  · {'; '.join(rep['warnings'])}" if rep["warnings"] else ""))
    ok = {s for s, r in res["symbols"].items() if r["status"] == "ok"}
    missing = [s for s in MACRO_SYMBOLS if s not in ok]
    if missing:
        print(f"  macro symbols missing/excluded: {', '.join(missing)}")


def parse_candle_args(pairs: list[str]) -> dict[str, str]:
    out = {}
    for p in pairs:
        if "=" not in p:
            raise SystemExit(f"--candles expects SYM=FILE, got '{p}'")
        sym, path = p.split("=", 1)
        out[sym.strip().upper()] = path
    return out


def main() -> int:
    if len(sys.argv) == 1:
        return _self_test()
    ap = argparse.ArgumentParser(description="Groww MCP output -> skill inputs (identity check, Step 0).")
    ap.add_argument("--candles", nargs="+", required=True, metavar="SYM=FILE")
    ap.add_argument("--ltp", nargs="+", required=True, metavar="FILE")
    ap.add_argument("--calendar", required=True, metavar="FILE")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    cal = load_calendar(args.calendar)
    candles = {s: load_candles(p) for s, p in parse_candle_args(args.candles).items()}
    res = prepare(candles, load_ltps(args.ltp), cal)
    write_outputs(res, args.out)
    print_summary(res)
    return 0


# --------------------------------------------------------------------------
# Self-test
# --------------------------------------------------------------------------

def _self_test() -> int:
    print("[self-test with synthetic Groww responses — no arguments]\n", file=sys.stderr)

    def candles(closes_by_date):
        return [{"timestamp": f"{d}T00:00:00", "open": c, "high": c, "low": c, "close": c, "volume": None}
                for d, c in closes_by_date]

    base = [(f"2026-12-0{d}", 100.0 + d) for d in (1, 2, 3, 4, 7)]  # ends Mon 12-07
    with_today = base + [("2026-12-08", 110.0)]
    ltp = {"AAA": {"symbol": "AAA", "ltp": 111.0, "prev_close": 107.0},
           "BBB": {"symbol": "BBB", "ltp": 111.0, "prev_close": 107.0},
           "WRONG": {"symbol": "WRONG", "ltp": 50.0, "prev_close": 49.0},   # candles belong to another instrument
           "OLD": {"symbol": "OLD", "ltp": 111.0, "prev_close": 107.0}}
    series = {"AAA": candles(base), "BBB": candles(with_today), "WRONG": candles(base),
              "OLD": candles(base[:-1]), "NOLTP": candles(base)}

    def cal(h, m, is_open, trading=True):
        return {"now": datetime(2026, 12, 8, h, m, tzinfo=IST), "open": is_open,
                "trading_day": trading, "prev_session": "2026-12-07"}

    # Market open, 11:00 IST
    r = prepare(series, ltp, cal(11, 0, True))["symbols"]
    assert r["AAA"]["appended"] == "provisional (LTP)" and r["AAA"]["_close"][-1] == 111.0
    assert r["BBB"]["appended"] == "provisional (today's candle)" and r["BBB"]["_close"][-1] == 110.0
    assert r["WRONG"]["status"] == "excluded" and "IDENTITY MISMATCH" in r["WRONG"]["warnings"][0]
    assert r["OLD"]["status"] == "excluded" and "STALE" in r["OLD"]["warnings"][0]
    assert r["NOLTP"]["status"] == "excluded"
    # After the close, 16:45 IST
    r = prepare(series, ltp, cal(16, 45, False))["symbols"]
    assert r["AAA"]["appended"] == "final (LTP)"
    assert r["BBB"]["appended"] == "final (today's candle)"
    assert not any("intraday" in w for w in r["BBB"]["warnings"])
    # Pre-open, 08:30 IST
    r = prepare(series, ltp, cal(8, 30, False))["symbols"]
    assert r["AAA"]["appended"] == "none" and r["AAA"]["_close"][-1] == 107.0
    # Holiday
    r = prepare(series, ltp, cal(12, 0, False, trading=False))["symbols"]
    assert r["AAA"]["appended"] == "none"

    # Wrapper formats + timestamp parsing + end-to-end write
    with tempfile.TemporaryDirectory() as td:
        def dump(name, obj, wrap=False):
            p = os.path.join(td, name)
            body = {"result_timestamp": "2026-12-08 Tuesday 04:46:40 PM IST", "result": obj}
            with open(p, "w") as f:
                json.dump([{"type": "text", "text": json.dumps(body)}] if wrap else body, f)
            return p
        cp = dump("cal.json", {"current_time_market_status": {"equity_non_fno": "closed"},
                               "is_today_trading_day": True, "data": [{"date": "2026-12-07", "day": "Monday"}]})
        c = load_calendar(cp)
        assert c["now"].hour == 16 and c["prev_session"] == "2026-12-07" and not c["open"]
        lp = dump("ltp.json", {"ltp_results": {"NSE-Nifty": {"symbol": "NIFTY", "ltp": 111.0, "prev_close": 107.0},
                                               "BSE-Nifty": {"symbol": "NIFTY", "ltp": 1.0, "prev_close": 1.0}}})
        assert load_ltps([lp])["NIFTY"]["ltp"] == 111.0
        hp = dump("nifty.json", {"candles": candles(with_today)}, wrap=True)
        res = prepare({"NIFTY": load_candles(hp)}, load_ltps([lp]), c)
        out = os.path.join(td, "work")
        write_outputs(res, out)
        mi = json.load(open(os.path.join(out, "macro_input.json")))
        assert mi["market"] == "IN" and mi["series"]["NIFTY"][-1] == 110.0
    print("self-test OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
