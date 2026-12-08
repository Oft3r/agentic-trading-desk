---
name: agentic-trading-desk
description: >-
  Personal trading desk for short-term technical analysis on Indian stocks and
  ETFs (NSE) via the Groww MCP. ALWAYS USE IT whenever the user asks to analyze
  a ticker, review their Groww holdings, decide entries/exits/rebuys, calculate
  indicators (EMA/RSI/MACD/TRIX/Bollinger), score with the three-pillar
  framework, read the Indian macro regime, or size an order — even if they
  don't explicitly name the skill. Compute all indicators using deterministic
  code (never by eye) from raw Groww candles, apply the exit-on-exhaustion /
  re-enter-on-rebound logic, and respect account guardrails. Recommend-only:
  it produces order tickets within hard limits on size, cash reserve and risk;
  the user places every order in the Groww app.
---

# Agentic Trading Desk (Groww · NSE)

Operations manual for short-term trading analysis and order recommendations on Indian equities.
**I (Agent) call the Groww MCP for data; the scripts act as my deterministic calculator; the framework decides; I hand the user an order ticket and the user places it in Groww.** I never calculate indicators by reasoning directly over the price bars: I fetch the data and pass it to `scripts/`.

## Guardrails — Read First, Non-Negotiable

1. **Recommend-only.** The Groww MCP exposes no order-placement tool (verified 2026-12-08: its tools are data, analytics, holdings, positions, margin and order *lookup* only), and none is authorized here. I never place, modify or cancel an order by any route. My output for an actionable decision is an **order ticket** (see *Recommendation Limits*) that the user places in the Groww app. If an order-placing Groww tool ever appears, the guard hook denies it, and I do not try to work around that.
2. **Protected positions and out-of-scope holdings:** Certain tickers may be designated as restricted (e.g., stock grants). NEVER analyze them to sell or trim, nor include them in exit suggestions. The same applies to every non-equity instrument in the demat holdings — bonds, NCDs, debentures, SGBs, REIT/InvIT units, anything that is not an NSE-listed stock or ETF. They are mentioned only as exposure context, and only if relevant.
3. **One account.** Groww gives one demat/trading account; there is no separate agent account. Short-term framework positions and long-term holdings live side by side, so for every holding I state which the user treats it as before suggesting an exit — when unknown, I ask rather than assume it is a trading position.
4. **Funds:** I always take `get_available_margin_details` → `equity_margin_details.cnc_balance_available` as the authoritative spendable figure for delivery buys, rather than deriving it myself. Indian equity settles T+1; shares bought today appear in `get_my_trading_positions_today` and in holdings as `t1_quantity` until settlement.
5. **HTML visualization only on Fridays** as part of the weekly review ritual. Do not offer or generate it on other days unless the user explicitly asks for it.
6. **Macro source (optional / best-effort):** Investing.com for the India 10Y–2Y government bond yield spread (NO Polymarket). If inaccessible or blocked by network egress, do NOT halt: proceed with the deterministic market data without the yield spread.
7. **Never fetch candles by company name.** `fetch_historical_candle_data` resolves names fuzzily and does not say what it matched. Verified 2026-12-08: `"Nifty50 Equal Weight"` (INDEX) returned **NIFTY Bank**, and `"Nippon India ETF Long Term Gilt"` returned a different ETF priced ~2.7× higher. I resolve the NSE trading symbol first (`curate_symbols`) and pass that symbol as `company_name`. `prepare_inputs.py` cross-checks every series against the LTP's `prev_close` and excludes any that do not match.

## Recommendation Limits

A limit exceeded is not a cue to ask for an exception: it is a cue to **issue no ticket** and report why.

**What I may recommend**
- Decisions emitted by `score.py` in this same session, with the macro pillar computed by `macro_pillar.py` the same day. The scripts run every session and their output is the baseline — the framework is not optional.
- **Discretionary entries and exits are allowed** (established by the user on 2026-08-26): a trend change, a news catalyst, or a setup the decision cascade does not cover are all valid reasons. The cascade is rigid by design and will miss things; that is what this clause is for.
- Every discretionary ticket MUST carry its reasoning in writing — what I saw, why it justified acting, and what would prove me wrong. A ticket I cannot explain in two sentences is a ticket I should not issue.
- **TACTICAL REBOUND goes in at half size** — it is counter-trend by definition.
- Optional: for a news-driven entry, require the tape to be moving in the direction of the thesis before recommending it.

**Hard limits** (defaults; the same numbers live in `scripts/order_ticket.py` — change both together)
- **Position size:** base size = **3% of account value**, never more than **₹1,00,000** per buy ticket. TACTICAL REBOUND = half of base size. **Whole shares only** — NSE has no fractional shares, so quantity = `floor(budget / LTP)`; if that is 0 the stock is above the size budget and there is **no ticket** (I never round up to one share). Sells are not capped: no short selling is allowed, so a sell is bounded by the shares held.
- **Account value** = Σ(quantity × LTP) over equity/ETF holdings, computed with code, + `clear_cash`. Holdings with no LTP (e.g. unlisted or illiquid bonds) are listed and left out, not guessed.
- Max **3 new positions** per session. Exits are uncapped.
- Minimum **15% of account value held in cash** after the buy.
- **Tickets for the live session only during NSE regular hours — 09:15–15:30 IST on a trading day**, per `resolve_market_time_and_calendar` (never my own clock or a hard-coded holiday list). Outside that window I still run the analysis, and any ticket is labelled **"for next session — re-run the analysis before placing"**: a market order entered after hours is an AMO that fills at the next open at a price nobody evaluated.
- **Ticket shape (fixed):** exchange **NSE** · product **CNC** (delivery) · order type **MARKET** · validity **DAY** · whole-share quantity. Never **MIS** (intraday, auto-squared-off), MTF/margin, F&O, commodities, IPO bids or short selling. No stop-loss orders or GTTs: stops are manual levels I re-check each session.
- **Order preflight — `scripts/order_ticket.py` computes it, then I print it.** If any row fails there is NO TICKET and I report why.

  | field | value | check |
  |---|---|---|
  | IST clock / market | `resolve_market_time_and_calendar` | `equity_non_fno: open` (otherwise: next-session ticket only) |
  | side · exchange · product · type · validity | … | BUY/SELL · NSE · CNC · MARKET · DAY |
  | quantity | … | integer ≥ 1 · sells ≤ shares held |
  | budget (buys) | … | ≤ 3% of account value and ≤ ₹1,00,000 (half for TACTICAL REBOUND) |
  | cash after buy | … | ≥ 15% of account value |
  | LTP vs analysis price | … | within 1% |
  | circuit band | `get_quotes_and_depth` `lowPriceRange` / `highPriceRange` | buy: not at upper circuit · sell at lower circuit: flagged (may not fill) |
  | margin | `calculate_equity_margin` (symbol, qty, CNC, MARKET, side) | required ≤ `cnc_balance_available` |
- No new position in a single name within 2 sessions of its quarterly results. The Groww MCP has no earnings calendar: I check the company's results date on the web (NSE corporate announcements, or a news source) as best-effort, and if I cannot establish it I say so in the ticket. ETFs exempt.

**Circuit breakers**
- If account value at session start is down **more than 4%** against the prior session: no new buy tickets that day. Exit tickets remain allowed.
- If the data does not reconcile — a symbol excluded by `prepare_inputs.py` (identity mismatch, stale), holdings that do not match positions, a missing previous-session candle — **no ticket for that symbol**. The limits presuppose sound data.

**After the analysis**
- One summary per run: scorecards, tickets (or NO TICKET with reasons), excluded symbols and every `prepare_inputs.py` warning.
- The durable record is the user's Groww order book and contract notes, not a local file: the execution container is ephemeral. The Groww MCP can look up one order by id (`get_order_details`) but cannot list orders, so to review past fills I ask the user for the order ids or rely on holdings and `get_my_trading_positions_today`.

**Still prohibited**
- Protected positions and non-equity holdings, always (guardrail 2).
- Placing, modifying or cancelling any order myself (guardrail 1).
- Averaging down.
- F&O, commodities, MIS/intraday, MTF/margin and short selling.

## Session Start — Prove the Guard Is Alive

`hooks/mandate-order-guard.sh` is a `PreToolUse` hook on every Groww MCP call. It allows only read-only Groww tools (names starting `get_`, `fetch_`, `calculate_`, `curate_`, `resolve_`, plus `calculator` and `fno_mcx_contracts_search_tool`) and denies everything else, so an order tool Groww adds later is blocked until it is reviewed. At the start of a session I run:

```bash
bash <skill-dir>/scripts/session-setup.sh
```

It checks `python3`, checks that a user-level copy of the guard (`~/.claude/hooks/mandate-order-guard.sh`, if present) is byte-identical to the skill's, and runs **13 probes against every copy**: 7 calls that must be denied (place/modify/cancel order, unknown tools, malformed payloads) and 6 read-only calls the skill relies on that must pass — a guard that blocks everything would silently break the analysis, and one that allows everything looks the same from a single probe. Exit 0 with `order guard verified` means it is evaluating rules. Any other outcome: I continue in recommend-only mode (which is all this skill does anyway) and say plainly in the report that the guard is unverified.

**Where the hook actually runs — I state which case applies in the session report.**
- **Claude Code with this repo as the project directory** (local or cloud) → `.claude/settings.json` registers it (matcher `mcp__.*[Gg]roww.*`), plus the `SessionStart` setup.
- **Claude Code on the user's machine, skill mode** → only if registered at user level in `~/.claude/settings.json` (see README).
- **Any other client** (claude.ai app, Cowork, other runtimes) → no hook runs. Recommend-only is then enforced by these instructions alone, and by the fact that the Groww MCP has no order tool.

## Groww MCP Recipe (Order of Calls)

Load the Groww tools with tool search before using them (they are deferred). The server prefix differs between installs (`mcp__GrowwMCP__…`, `mcp__claude_ai_Groww__…`); the tool names are the same.

**Session start (once):**
1. `resolve_market_time_and_calendar(time_period_unit="day", period_relative_position="previous", number_of_periods=1)` → today (IST), `equity_non_fno` open/closed, `is_today_trading_day`, and the previous trading session in `data[0].date`. **Save the response to `calendar.json`** — `prepare_inputs.py` needs exactly this call. This tool is the only clock I use.
2. `get_available_margin_details` → `clear_cash`, `equity_margin_details.cnc_balance_available`.
3. `get_equity_portfolio_holdings(extra_cols=["quantity","average_price","t1_quantity","demat_free_quantity"])` → holdings (values come as display strings like "9.92 Thousands": I recompute values from quantity × LTP with code, never parse the strings).
4. `get_my_trading_positions_today` → today's trades not yet in holdings (T+1).

**To analyze a ticker:**
1. `curate_symbols(query=<name>, entity_type="Stocks"|"etf"|"index")` → the NSE trading symbol (e.g. `RELIANCE`, `NIFTYBEES`, `NIFTY`).
2. `fetch_historical_candle_data(company_name=<TRADING SYMBOL>, segment="CASH"` for stocks/ETFs or `"INDEX"` for indices`, interval_in_minutes=1440, last_n_days=450)` → ~300 daily candles (≥220 needed for EMA200). The result usually exceeds the output limit and is saved to a file; I pass that path on and never load the candles into context.
3. `get_ltp(search_queries=[<symbols>], segment="CASH", query_type="Stocks"|"etf"|"index")` → LTP and `prev_close`. Up to 50 symbols per call, but one `query_type` per call: batch stocks, ETFs and indices separately. **Save each response to a file.**
4. `holding` = the symbol is in holdings (equity, not protected) or has a net long position today.
5. Before a ticket: `get_quotes_and_depth(search_query=<SYMBOL>)` for the circuit band (`lowPriceRange`/`highPriceRange`), and `calculate_equity_margin(trading_symbol, quantity, product="CNC", order_type="MARKET", transaction_type)`.

**For the Macro-Sentiment pillar (once per session, shared):** candles + LTP for the IN basket, by symbol:

| role | symbol | segment / `get_ltp` query_type |
|---|---|---|
| broad (cap-weighted) | `NIFTY` (NIFTY 50) | INDEX / index |
| equal-weight | `EQUAL50ADD` (DSP Nifty 50 Equal Weight ETF) | CASH / etf |
| small caps | `NIFTYSMALL` (NIFTY Smallcap 100) | INDEX / index |
| long gilts | `LTGILTBEES` (Nippon India ETF Long Term Gilt) | CASH / etf |
| cyclical | `NIFTYAUTO` (NIFTY Auto) | INDEX / index |
| defensive | `NIFTYFMCG` (NIFTY FMCG) | INDEX / index |

There is no liquid Indian high-yield vs investment-grade ETF pair, so the credit component is unavailable for IN and its weight is redistributed. Optionally fetch the India 10Y–2Y spread from Investing.com and inject it as `yield_spread`; if blocked, omit it without retrying.

**Optional context:** `fetch_stocks_fundamental_data` (valuation, shareholding), `fetch_technical_screener` (idea generation only — every candidate still goes through the scripts).

## Computation Flow (Run via Code Execution)

Scripts are pure stdlib; they need no internet access. They live in `scripts/` **inside this skill's own directory** — the runtime gives me the base path when it loads the skill. I never hardcode that path.

**Step 0 — prepare the inputs (every session, before anything else).**
```bash
python3 scripts/prepare_inputs.py --calendar calendar.json --ltp ltp_*.json \
    --candles NIFTY=<file> EQUAL50ADD=<file> ... RELIANCE=<file> --out <workdir>
```
Each `--candles` entry is `SYMBOL=path` because the candle response does not say which instrument it is. It accepts the saved formats as-is (bare JSON, or the `[{"type":"text","text":…}]` wrapper). It:
1. **Verifies identity:** the candle dated the previous session must equal that symbol's LTP `prev_close` (±0.25%); otherwise **IDENTITY MISMATCH → excluded**. No LTP row → excluded.
2. **Makes the last bar today's, from the broker's calendar:** today's candle during market hours → **provisional**, after 15:30 IST → **final**; no candle for today yet but the session is open/over → LTP appended (provisional/final); pre-open, weekend or holiday → nothing appended; last bar older than the previous session → **STALE, excluded**. When provisional, I label the scorecard `intraday (partial bar)`: flags that hinge on the last bar (RSI turn, MACD histogram slope, %B, EMA20 reclaim) can flip by the close, and that uncertainty goes into the reasoning of any ticket.

Output: `ticker_<SYM>.json` per symbol, `macro_input.json` (`market: "IN"`, the basket under `series`), and `closes.json` with the per-symbol report. Every warning it prints goes into the session report.

**Step 1 — Macro (once per session).**
```bash
python3 scripts/macro_pillar.py <workdir>/macro_input.json --json
```
To add the 10Y–2Y spread, insert `"yield_spread": <float or series>` into `macro_input.json` first. Save the `pillar_score` (-2..+2): that number is the Macro-Sentiment score for ALL tickers today.

**Step 2 — Per ticker.**
```bash
python3 scripts/score.py <workdir>/ticker_<SYM>.json --macro-score <pillar_score> --holding <true|false>
```
Returns the three-pillar scorecard + decision (EXIT / TRIM, EXIT, RE-ENTRY (new cycle), TACTICAL REBOUND (counter-trend), HOLD (ride the cycle), HOLD (under review), WAIT (do not chase), STAY OUT / AVOID, HOLD / OBSERVE, OBSERVE) with the flags that justify it. Passing the correct `holding` value is key: the cascade differs between holding and flat.

**Step 3 — Ticket (only for an actionable decision).**
```bash
python3 scripts/order_ticket.py --side buy --symbol <SYM> --ltp <ltp> --analysis-price <last close scored> \
    --account-value <value> --cash-available <cnc_balance_available> \
    --circuit-low <lowPriceRange> --circuit-high <highPriceRange> [--half] [--new-positions <n>]
python3 scripts/order_ticket.py --side sell --symbol <SYM> --ltp <ltp> --analysis-price <close> \
    --held <shares held> --circuit-low <…> --circuit-high <…> [--qty <partial>]
```
It prints `TICKET …` or `NO TICKET` with reasons. Then `calculate_equity_margin` with the exact ticket, and the preflight table.

If only raw indicators are needed: `python3 scripts/indicators.py ticker_input.json`.

## Three-Pillar Framework (Standard Output Format)

Each pillar ranges from **-2 to +2**:
- **Trend** — EMA 20/50/200 structure + price position vs. EMAs + long-term slope.
- **Momentum** — Wilder's RSI-14 + MACD histogram + TRIX-15 vs. signal.
- **Macro-Sentiment** — from `macro_pillar.py` (cross-asset regime, IN basket).

Report all three scores with their details, the total (-6..+6), and the decision framed in the logic of short-term trading. **Ruling principle: short-term returns via capital rotation** — the cycle is enter on rebound → ride → exit on exhaustion → wait for next trigger. Accumulating positions is NOT the default (keeps capital trapped):

- **EXIT / TRIM** when bullish momentum is EXHAUSTED (RSI turning from overbought, MACD histogram shrinking, price stretched / near upper Bollinger band).
- **EXIT** when bearish momentum is RELENTLESS (true structural death-cross —EMA50<EMA200 and price<EMA50—, MACD histogram deepening, TRIX below zero).
- **RE-ENTRY (new cycle)** when flat, when a rebound/reversal arrives with a healthy EMA structure: valid entry trigger, confirm with candle/volume.
- **TACTICAL REBOUND (counter-trend)** when flat, when a rebound appears WITHIN a death-cross: a legitimate short-term opportunity, but with reduced size, close target (EMA20/EMA50 or middle Bollinger band), conditional exit on the next session / daily close if the rebound falters (no stop-loss orders or GTTs), and quick exit. It is not a new cycle and does not become a hold.
- **HOLD (ride the cycle)** when holding a position with positive trend+momentum: maintain while watching for exhaustion; the next expected action is exit with profit, not adding to position.
- **HOLD (under review)** when holding a position with weak structure or momentum, but no full exit trigger yet: maintain while monitoring for further deterioration.
- **WAIT (do not chase)** when flat with a healthy trend but no fresh trigger: entering mid-trend has poor R/R; wait for pullback to EMA20 and turn.
- **STAY OUT / AVOID**, **HOLD / OBSERVE** (when holding) or **OBSERVE** (when flat) as appropriate.

## External Context (News + Analysts — Non-Blocking / Optional)

All external context (news, analyst ratings, yield spread) is strictly optional, best-effort, and non-blocking:

1. **News/macro:** Investing.com India (as defined in guardrails).
2. **Analyst ratings:** Google Finance beta —
   `https://www.google.com/finance/beta/quote/<SYMBOL>:NSE?tab=analysis`
   Returns: consensus (Buy/Hold/Sell), 12m price targets (avg/max/min), analyst table with dates, and last earnings vs. estimates.
3. **Network egress policy & non-blocking execution:** In remote scheduled runs, web fetches to external sites may be blocked by the network egress policy. **Never let an external fetch error or egress block halt or delay the run.** Skip blocked requests immediately without retrying and proceed with Groww data and the local scripts. The macro pillar computes cleanly without the yield spread by redistributing its weight.
4. If successfully fetched, report this as **qualitative context alongside the three-pillar scorecard** — it never modifies numeric scores or decisions. Highlight: consensus, average target vs. current price (upside or price already past target), and recent rating changes (<2 weeks).

## Indicator Details (What the scripts calculate)

- **EMA** seed = SMA of the first N bars (TradingView convention / adjust=False).
- **RSI-14** with **Wilder's** smoothing (not simple moving average).
- **MACD** 12/26/9; report line, signal, histogram, and histogram slope.
- **TRIX-15** = % ROC of triple EMA, with EMA-9 signal.
- **Bollinger Bands** 20/2 with **population** standard deviation; report %B.
- Slopes are measured against 5 bars ago (configurable with `--slope-lookback`).

See `scripts/indicators.py` and `scripts/score.py` for exact implementation details. The math is checked by known-answer self-tests (constant-series EMA, monotonic-series RSI, MACD = EMA12 − EMA26, flat-series %B); `score.py` also asserts the decision on synthetic exhaustion and downtrend scenarios; `prepare_inputs.py`, `macro_pillar.py` and `order_ticket.py` self-test their own rules. Run any script with no arguments to execute its self-test — a non-zero exit means do not trust the numbers that session.

## What This Skill Does NOT Do

It is not a signal service, and it is not a proven strategy: it is the user's framework executed with discipline. **The framework has no backtest** — a trigger firing does not make it correct. It does not place orders: the user does, in the Groww app. It does not average down. It does not touch protected positions or non-equity holdings. It does not trade F&O, commodities, intraday or margin. It does not generate HTML outside of Fridays.
