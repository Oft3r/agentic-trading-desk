#!/usr/bin/env python3
"""
crowd_context.py
================
One plain sentence on how much a ticker is being discussed, to show under the
three-pillar scorecard. It is interpretive context only: nothing here is a
price or a trading signal, and score.py does not read it.

Input: AssetFeed `get_chart_data` responses saved to files by the agent
(kind=mentions, and optionally kind=index for sentiment). See SKILL.md.

A weekday is compared with the other weekdays in the data and a weekend day with
the other weekend days, because stock mentions usually fall at the weekend.
A null value is a day with too few posts to tell: it is skipped, never read as 0.

Only numbers, dates and a validated ticker reach the output.

stdlib only, no network. Python 3.9+. Run with no arguments for the self-test.
"""
from __future__ import annotations
import datetime as dt
import json
import math
import re
import sys
from typing import Optional

MIN_PEERS = 2  # fewest same-type days needed for an average
DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

# Error codes the owner of the key can act on. The server's own text is never copied.
_LIMIT = "the request limit of the key is reached"
KEY_PROBLEMS = {
    "invalid_api_key": "AssetFeed did not accept the API key",
    "unauthenticated": "AssetFeed did not accept the API key",
    "unauthorized": "AssetFeed did not accept the API key",
    "tier_restricted": "the key does not allow that many days of history",
    "rate_limited": _LIMIT,
    "credits_exhausted": _LIMIT,
    "insufficient_credits": _LIMIT,
}


def _parse(response: object, kind: str) -> tuple[str, list]:
    """Return (ticker, [(date, value or None), ...] sorted by date)."""
    if not isinstance(response, dict) or response.get("success") is not True:
        error = response.get("error") if isinstance(response, dict) else None
        code = error.get("code") if isinstance(error, dict) else None
        if isinstance(code, str) and code in KEY_PROBLEMS:
            raise ValueError(KEY_PROBLEMS[code])
        raise ValueError(f"the {kind} file is not a successful API response")
    try:
        data = response["data"]
        symbol = data["asset"]["identifier"]
        if data["kind"] != kind:
            raise ValueError(f"expected a response with kind={kind}")
        points = {}
        for row in data["series"]:
            value = row["value"]
            if value is not None:
                if (isinstance(value, bool) or not isinstance(value, (int, float))
                        or not math.isfinite(value) or value < 0
                        or (kind == "index" and value > 100)):
                    raise ValueError(f"unexpected value in the {kind} series")
            points[dt.date.fromisoformat(row["date"])] = value
    except (KeyError, TypeError, OverflowError):
        raise ValueError(f"the {kind} response has an unexpected shape") from None
    if not isinstance(symbol, str) or not re.fullmatch(r"[A-Za-z0-9.\-]{1,12}", symbol):
        raise ValueError("unexpected asset identifier")
    return symbol, sorted(points.items())


def _day(date: dt.date) -> str:
    return f"{DAY_NAMES[date.weekday()]} {date.isoformat()}"


def _mentions_part(points: list) -> str:
    known = [(d, v) for d, v in points if v is not None]
    if not known:
        raise ValueError("no day in the mentions series has a value")
    date, value = known[-1]
    weekend = date.weekday() >= 5
    kind = "weekend day" if weekend else "weekday"
    peers = [v for d, v in known[:-1] if (d.weekday() >= 5) == weekend]

    text = f"{round(value)} mentions on {_day(date)}"
    if date != points[-1][0]:
        text += " (later days have too few posts to tell)"
    if len(peers) < MIN_PEERS:
        return text + f" (too few other {kind}s in this data to compare)"
    average = round(sum(peers) / len(peers))
    return text + f", against an average of {average} on the {len(peers)} other {kind}s in this data"


def _index_part(points: list) -> str:
    known = [(d, v) for d, v in points if v is not None]
    if not known:
        return "sentiment index: too few posts to tell"
    date, value = known[-1]
    text = f"sentiment index {round(value)}/100 on {date.isoformat()}"
    if date != points[-1][0]:
        text += " (later days have too few posts to tell)"
    return text + ", where 0 is very bearish and 100 very bullish"


def sentence(mentions: object, index: Optional[object] = None) -> str:
    """Build the sentence. Raises ValueError when the input cannot be trusted."""
    symbol, points = _parse(mentions, "mentions")
    parts = [_mentions_part(points)]
    if index is not None:
        index_symbol, index_points = _parse(index, "index")
        if index_symbol.upper() != symbol.upper():
            raise ValueError("the two files are for different assets")
        parts.append(_index_part(index_points))
    return f"{symbol} crowd context (AssetFeed): " + "; ".join(parts) + "."


def _load(path: str) -> object:
    with open(path, encoding="utf-8-sig") as handle:
        return json.load(handle)


def _sample(kind: str, values: list) -> dict:
    """Synthetic week starting on a Wednesday (2030-03-06)."""
    start = dt.date(2030, 3, 6)
    series = [{"date": (start + dt.timedelta(days=i)).isoformat(), "value": v}
              for i, v in enumerate(values)]
    return {"success": True, "data": {"asset": {"class": "stock", "identifier": "DEMO"},
                                      "kind": kind, "series": series}}


def _self_test() -> list[str]:
    failures = []
    mentions = _sample("mentions", [1000, 900, 1100, 250, 200, 800, 700])
    text = sentence(mentions)
    if "average of 950 on the 4 other weekdays" not in text:
        failures.append("a weekday is not compared with weekdays only")
    index = _sample("index", [50, 52, 54, 60, 58, 57, None])
    if "57/100 on 2030-03-11" not in sentence(mentions, index):
        failures.append("a null index day is not skipped")
    return failures


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(
        description="One sentence of crowd context from saved AssetFeed responses.")
    ap.add_argument("mentions", nargs="?",
                    help="get_chart_data response, kind=mentions. If no file: self-test.")
    ap.add_argument("index", nargs="?", help="get_chart_data response, kind=index (optional)")
    args = ap.parse_args()

    if not args.mentions:
        failures = _self_test()
        if failures:
            for msg in failures:
                print(f"SELF-TEST FAIL: {msg}", file=sys.stderr)
            return 1
        print("[self-test OK: weekdays against weekdays, null is not zero]", file=sys.stderr)
        print("[synthetic week]\n", file=sys.stderr)
        print(sentence(_sample("mentions", [1000, 900, 1100, 250, 200, 800, 700]),
                       _sample("index", [50, 52, 54, 60, 58, 57, 47])))
        return 0

    try:
        print(sentence(_load(args.mentions), _load(args.index) if args.index else None))
    except (OSError, ValueError) as exc:
        print(f"no crowd context: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
