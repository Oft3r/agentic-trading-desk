# Agentic Trading Desk

Personal trading desk for technical analysis and short-term portfolio management on Indian stocks and ETFs (NSE). The system combines the data and query capabilities of an Artificial Intelligence agent (via the **Groww MCP**) with local deterministic mathematical calculation engines in Python.

The ruling principle is: **the AI fetches data and interacts with the user; the scripts perform the deterministic calculations; the agent recommends an order ticket; the user places it in the Groww app.** The desk is recommend-only: the Groww MCP has no order-placement tool, and the guard hook denies any Groww tool that is not read-only.

---

## 🚀 Project Architecture

The project is designed to operate locally and modularly. All technical indicator computations are delegated to Python 3 scripts that only use the Python standard library (`stdlib`), ensuring speed and zero network dependencies during execution.

```mermaid
graph TD
    A[Groww MCP] -- Daily candles / LTP / calendar --> B[Agent / Agentic Core]
    C[Investing.com / Web] -- India 10Y-2Y Spread / News --> B
    B -- Saved MCP responses --> P[scripts/prepare_inputs.py]
    P -- Verified closes --> D[scripts/macro_pillar.py]
    P -- Verified closes --> E[scripts/score.py]
    D -- Injected Macro Score --> E
    E -- Raw Indicators --> F[scripts/indicators.py]
    E -- Three-Pillar Scorecard + Decision --> B
    B -- Holdings / cash / circuit band --> T[scripts/order_ticket.py]
    T -- TICKET or NO TICKET --> B
    B -- Order ticket + reasoning --> G[User]
    G -- Places the order in the Groww app --> A
```

### File Structure
*   **[SKILL.md](SKILL.md)**: Operations manual and specific guardrails guiding the AI agent's actions.
*   **[scripts/indicators.py](scripts/indicators.py)**: Mathematical engine to calculate technical indicators without visual estimations.
*   **[scripts/macro_pillar.py](scripts/macro_pillar.py)**: Macro regime detector and cross-asset sentiment scorer (IN basket for Groww; the original US basket is still supported).
*   **[scripts/score.py](scripts/score.py)**: Evaluator of the three-pillar framework and exit/entry decision engine.
*   **[scripts/prepare_inputs.py](scripts/prepare_inputs.py)**: Turns saved Groww MCP responses into script inputs — verifies every candle series is the instrument it claims to be, and appends today's close (Step 0) from Groww's own market calendar.
*   **[scripts/order_ticket.py](scripts/order_ticket.py)**: Sizes an order ticket in whole shares (₹ cap, cash reserve, circuit band, price drift) or returns NO TICKET with reasons.
*   **[scripts/session-setup.sh](scripts/session-setup.sh)**: Proves the Groww guard is alive (13 probes per guard copy, plus a sync check of the user-level copy).
*   **[hooks/mandate-order-guard.sh](hooks/mandate-order-guard.sh)** + **[.claude/settings.json](.claude/settings.json)**: `PreToolUse` guard on every Groww MCP call: read-only tools pass, anything else is denied.
*   **[gemini-spark/](gemini-spark/)**: The earlier Robinhood (US market) version of the skill, sanitized for Gemini Spark. It is **not** converted to Groww and its scripts are no longer identical to `scripts/` (it keeps the Robinhood `prepare_inputs.py` and the US-only `macro_pillar.py`).

---

## 📈 The Three-Pillar Framework

Each analyzed asset is scored in three independent categories with scores from **-2 to +2** (for a consolidated total range of **-6 to +6**):

### 1. Trend
Determined in [scripts/score.py](scripts/score.py#L30) using:
*   Price position relative to the **EMA 20**.
*   Structural crossovers between exponential moving averages: **EMA 20 > EMA 50** and **EMA 50 > EMA 200**.
*   Slope direction of the **EMA 200** (measured relative to 5 bars ago).

### 2. Momentum
Determined in [scripts/score.py](scripts/score.py#L58) combining:
*   **RSI-14** using **Wilder's** smoothing (neutral zone from 45 to 55).
*   Sign of the **MACD (12, 26, 9)** histogram.
*   **TRIX-15** (triple EMA rate of change) compared against its EMA-9 signal line.

**Bollinger Bands** (20/2, population σ) are also computed and used as a supporting exhaustion signal (`%B ≥ 1` flags price at/above the upper band) but do not feed into the numeric momentum score.

### 3. Macro-Sentiment (Macro Environment)
Calculated by the [scripts/macro_pillar.py](scripts/macro_pillar.py) cross-asset analysis script, which weights the following components (IN basket used with Groww; US equivalents in brackets):
*   **Market Concentration**: EQUAL50ADD/NIFTY — Nifty 50 equal-weight ETF vs. the cap-weighted Nifty 50 [RSP/SPY].
*   **Yield Curve**: India 10Y-2Y government bond spread (injected from Investing.com, optional) [US 10Y-2Y].
*   **Corporate Credit**: not available for India — there is no liquid high-yield vs. investment-grade ETF pair, so its weight is redistributed and the equity-vs-bond signal confirms the Contraction regime instead [HYG/LQD].
*   **Size Factor**: NIFTYSMALL/NIFTY — Nifty Smallcap 100 vs. Nifty 50 [IWM/SPY].
*   **Asset Preference**: NIFTY/LTGILTBEES — equities vs. long-term gilts [SPY/TLT].
*   **Sector Rotation**: NIFTYAUTO/NIFTYFMCG — cyclical vs. defensive [XLY/XLP].
*   **Inflationary Correlation**: Rolling NIFTY-LTGILTBEES correlation [SPY-TLT].

---

## 🛠️ Script Usage

The scripts are run via the command line consuming data in JSON format. Run any of them with no arguments to execute its self-test.

### 0. Preparing Inputs from Groww MCP Output
Save the responses of `resolve_market_time_and_calendar` (called with `time_period_unit="day", period_relative_position="previous", number_of_periods=1`), `get_ltp` and each daily `fetch_historical_candle_data`, then:
```bash
python3 scripts/prepare_inputs.py --calendar calendar.json --ltp ltp_index.json ltp_etf.json ltp_stocks.json \
    --candles NIFTY=nifty.json EQUAL50ADD=eq50.json RELIANCE=reliance.json --out work/
```
Each `--candles` entry names its symbol because Groww's candle response does not. For every symbol it:
*   **checks identity**: the candle for the previous session must equal the LTP's `prev_close` (±0.25%), else the series is excluded. Groww's candle tool matches names fuzzily and silently. On 2026-12-08, `"Nifty50 Equal Weight"` returned Nifty Bank, so always fetch by trading symbol.
*   **makes the last bar today's**: today's candle or the LTP, marked *provisional* during market hours (09:15–15:30 IST) and *final* after. Nothing is appended pre-open or on holidays. Series older than the previous session are excluded as stale.

It writes `work/ticker_<SYM>.json`, `work/macro_input.json` (`"market": "IN"`) and a per-symbol report in `work/closes.json`. It accepts the response files as saved, including the `[{"type":"text","text":…}]` wrapper used for large results.

### 1. Raw Indicators Computation
To obtain the detailed breakdown of all calculated indicators for an asset:
```bash
python3 scripts/indicators.py input_ticker.json
```
*Expected format for `input_ticker.json`:*
```json
{
  "close": [100.5, 101.2, 102.0, 101.8, 103.1, ...]
}
```

### 2. Macro-Sentiment Scoring
To calculate the regime and macro pillar of the session:
```bash
python3 scripts/macro_pillar.py macro_input.json --json
```
*Expected format for `macro_input.json` (IN basket):*
```json
{
  "as_of": "2026-12-08",
  "market": "IN",
  "yield_spread": 0.55,
  "series": {
    "NIFTY": [25931.2, ...],
    "EQUAL50ADD": [357.0, ...],
    "NIFTYSMALL": [...],
    "LTGILTBEES": [...],
    "NIFTYAUTO": [...],
    "NIFTYFMCG": [...]
  }
}
```
`"market": "US"` with `SPY, RSP, IWM, HYG, LQD, TLT, XLY, XLP` is still accepted. Without a `market` field, IN is assumed when `NIFTY` is present. `--market IN|US` overrides it.

### 3. Ticker Scoring and Decision
To obtain the complete three-pillar scorecard and action suggestion for the Agentic account:
```bash
python3 scripts/score.py ticker_input.json        # human-readable table
python3 scripts/score.py ticker_input.json --json  # machine-readable output
python3 scripts/score.py                           # self-test with synthetic data
python3 scripts/score.py work/ticker_RELIANCE.json --macro-score 1 --holding true  # override input fields
```
*Expected format for `ticker_input.json`:*
```json
{
  "symbol": "RELIANCE",
  "close": [1339.0, 1322.1, ...],
  "macro_score": 1,
  "holding": true
}
```

The output includes the three-pillar scorecard, active flags (exhaustion / bearish / rebound / death-cross), and one of the following decisions:

| Decision | Context |
|---|---|
| `EXIT / TRIM` | Holding — bullish momentum exhausted |
| `EXIT` | Holding — bearish momentum relentless |
| `RE-ENTRY (new cycle)` | Flat — rebound with healthy EMA structure |
| `TACTICAL REBOUND (counter-trend)` | Flat — rebound inside a death-cross (reduced size, conditional exit on close) |
| `HOLD (ride the cycle)` | Holding — trend and momentum positive |
| `HOLD (under review)` | Holding — weak signals, no full exit trigger yet |
| `WAIT (do not chase)` | Flat — healthy trend but no fresh entry trigger |
| `STAY OUT / AVOID` | Flat — relentless bearish, no rebound |
| `HOLD / OBSERVE` or `OBSERVE` | Mixed signals — no action, watch next close |

Before selecting a decision, the script detects **flags** — specific indicator patterns that signal exhaustion (e.g., RSI turning from overbought, MACD histogram shrinking), bearish persistence, or rebound triggers. The decision cascade prioritizes exit triggers for holders and entry triggers for flat positions. When `macro_score ≤ -1`, the framing is adjusted (tighter targets, reduced size) but the numeric pillar scores remain unchanged.

### 4. Order Ticket
For an actionable decision, size the ticket deterministically:
```bash
python3 scripts/order_ticket.py --side buy --symbol RELIANCE --ltp 1327.1 --analysis-price 1322.1 \
    --account-value 500000 --cash-available 120000 --circuit-low 1283.3 --circuit-high 1362.5
# TICKET  BUY 11 × RELIANCE  ·  NSE · CNC · MARKET · DAY  ·  est ₹14,598.10
```
Quantity is `floor(min(3% of account value, ₹1,00,000) / LTP)`, halved for TACTICAL REBOUND. NSE has no fractional shares, so a stock priced above the budget gets NO TICKET. It also refuses a buy that would leave less than 15% cash, a 4th new position in one session, an LTP more than 1% from the analysis price, an upper-circuit buy, or an unknown circuit band. Sells default to the whole position.

---

## 🤖 Claude Code Integration

To use this project as a **Skill** with Claude Code for trading analysis on your Groww account:

### 1. Connect Groww and add the Skill
1. Connect the **Groww MCP** (as a claude.ai connector, or as an MCP server in Claude Code). The skill uses only its read-only tools: candles, LTP, quotes/depth, calendar, holdings, positions, margin, and the margin calculator.
2. Place the skill in your Claude Code skills directory (`~/.claude/skills/`), or upload it as a skill on claude.ai:
```bash
cp -r /path/to/agentic-trading-desk ~/.claude/skills/agentic-trading-desk
```
Optionally register the guard at user level — see *Enforcing Recommend-Only* below. A skill directory is not a project directory, so the skill's own `.claude/settings.json` is not read.

Or open this repository directly as the project (the hook and `SessionStart` setup are then wired automatically).

### 2. Agent Operation
Once loaded, Claude Code will:
* Automatically use this skill when you ask to analyze NSE tickers, review your Groww holdings, or make trading decisions
* Fetch data via the Groww MCP, by trading symbol, and verify every series before using it
* Call the Python scripts for deterministic calculations and order sizing
* Present the three-pillar scorecard with actionable decisions
* **Recommend, never execute**: an actionable decision becomes an order ticket (NSE · CNC · MARKET · DAY · whole shares) within hard limits on size, new positions per session and cash reserve, which you place in the Groww app. See *Recommendation Limits* in [SKILL.md](SKILL.md) and set them to your own risk tolerance (the same numbers are at the top of `scripts/order_ticket.py`).

### 3. Example Workflow
```
You: "Analyze RELIANCE for a potential entry"

1. Session start (Groww MCP)
   → resolve_market_time_and_calendar → today (IST), market open/closed, previous session
   → get_available_margin_details, get_equity_portfolio_holdings, get_my_trading_positions_today

2. Data Fetching (Groww MCP)
   → curate_symbols("Reliance") → RELIANCE
   → fetch_historical_candle_data(RELIANCE, CASH, 1440 min, 450 days) → ~300 daily candles
   → get_ltp(["RELIANCE"]) → LTP + prev_close
   → holding = true/false from holdings + today's positions

3. Macro Pillar (once per session, shared across all tickers)
   → candles + LTP for NIFTY, EQUAL50ADD, NIFTYSMALL, LTGILTBEES, NIFTYAUTO, NIFTYFMCG
   → India 10Y-2Y yield spread from Investing.com (optional)
   → prepare_inputs.py, then macro_pillar.py → macro_score (-2 to +2)

4. Ticker Scoring
   → score.py → three-pillar scorecard + decision

5. Qualitative Context (reinforcement, does not alter scores)
   → News from Investing.com India; analyst consensus from Google Finance (RELIANCE:NSE)

6. Ticket
   → If the decision is actionable: get_quotes_and_depth (circuit band) → order_ticket.py
     → calculate_equity_margin → preflight table → order ticket for you to place in Groww
   → Otherwise, or if any check fails: NO TICKET, and the reason is reported
```

The agent operates under the principle: **AI fetches data; scripts perform deterministic calculations; the framework decides; you place the order.** Discretionary tickets are allowed, but each must carry its written reasoning (what was seen, why it justified acting, what would prove it wrong).

---

## 📰 External Qualitative Context (Reinforcement)

To complement the purely technical nature of the deterministic scripts, the AI agent integrates a real-time **qualitative reinforcement analysis** before presenting the final recommendation:

1.  **News and Macro**: Dynamically retrieved from **Investing.com** (India) (validated source to avoid prompt injection risks).
2.  **Analyst Consensus and Reports**: Queries **Google Finance Beta** (`https://www.google.com/finance/beta/quote/<SYMBOL>:NSE?tab=analysis`) to extract:
    *   Overall consensus (*Buy/Hold/Sell*).
    *   12-month price targets (average, maximum, minimum) contrasted against the current price of the ticker.
    *   Recent earnings results (actual vs. estimated).
    *   Recent analyst rating changes (< 2 weeks).

*Note: This information is presented to the user alongside the three-pillar scorecard as interpretive context; **it does not directly alter** the mathematical score returned by the scripts, ensuring that quantitative triggers and risk management remain 100% deterministic.*

---

## 🛡️ Guardrails and Operation (Non-Negotiable)

1.  **Recommend-Only**: The agent never places, modifies or cancels orders. The Groww MCP has no order tool, and the guard hook denies any Groww tool that is not read-only, including order tools Groww may add later.
2.  **Special Position Protection**: Certain positions can be designated as *protected* (e.g., restricted stock grants). Protected tickers, and every non-equity holding (bonds, NCDs, SGBs, REIT/InvIT units), are never evaluated for selling or trimming.
3.  **One Account**: Groww has one demat account, so trading and long-term holdings sit side by side. The agent asks which a holding is before suggesting an exit, rather than assuming.
4.  **Funds**: Always taken from `get_available_margin_details` (`cnc_balance_available`) rather than derived. Equity settles T+1.
5.  **Ticket Preflight**: Every ticket goes through `order_ticket.py` and `calculate_equity_margin` with the exact parameters. No ticket is issued if the LTP is more than 1% from the analysis price, the stock is at upper circuit, the size budget is below one share, the cash reserve would be breached, or the session already has 3 new positions.
6.  **Limits Are Hard**: A limit exceeded is not a prompt to ask for an exception — it is a stop. Circuit breakers halt new buy tickets if the account is down more than 4% on the day, or if the data does not reconcile (identity mismatch, stale series).
7.  **No Backtest**: This framework has not been backtested. A trigger firing does not make it correct. Set the limits to a size where being wrong is survivable.

---

## 🔒 Enforcing Recommend-Only (`hooks/mandate-order-guard.sh`)

`hooks/mandate-order-guard.sh` is a `PreToolUse` hook on every Groww MCP call (matcher `mcp__.*[Gg]roww.*`). It runs in the Claude Code harness, outside the model.

| Groww tool | Guard |
|---|---|
| name starts with `get_`, `fetch_`, `calculate_`, `curate_`, `resolve_`; or `calculator`, `fno_mcx_contracts_search_tool` | ALLOW (read-only) |
| anything else — `place_order`, `modify_order`, `cancel_order`, GTT, alerts, any tool Groww adds later | DENY |
| unparseable payload, missing `tool_name`, or `python3` not installed | DENY — the guard fails closed |
| guard script missing or crashing | DENY — the registered command exits 2 (blocking) |

It is an allowlist on purpose. A new Groww tool is denied until someone reviews it and adds it here. If you later decide to let the agent place orders, that is a new mandate to design, not a one-line change.

**Fail-closed, end to end.** Every deny is a JSON decision on exit 0. A hook command that fails with a non-zero exit other than 2 is a *non-blocking* error, which means ALLOW, so the registered command is wrapped: `bash guard.sh || { echo '…' >&2; exit 2; }`.

### Where the hook runs — and where it does not

| Client | Guard | How |
|---|---|---|
| Claude Code with this repo as the project directory (local or cloud) | ✅ | **Project level**: [.claude/settings.json](.claude/settings.json), also wires `SessionStart` → `session-setup.sh` |
| Claude Code on your machine, skill mode | ✅ if installed | **User level**: `~/.claude/settings.json` + a copy at `~/.claude/hooks/mandate-order-guard.sh` (below) |
| claude.ai app, Cowork, other agent runtimes | ❌ | No hooks there. Recommend-only rests on `SKILL.md` and on the Groww MCP having no order tool |

**User-level install:**
```bash
install -m 755 hooks/mandate-order-guard.sh ~/.claude/hooks/mandate-order-guard.sh
```
```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "mcp__.*[Gg]roww.*",
        "hooks": [
          { "type": "command", "command": "bash \"$HOME\"/.claude/hooks/mandate-order-guard.sh || { echo 'MANDATE BLOCK: the Groww guard failed to run (missing or crashed); failing closed.' >&2; exit 2; }", "timeout": 10 }
        ]
      }
    ]
  }
}
```
The matcher is a regex because the MCP server prefix differs between installs (`mcp__GrowwMCP__…` vs `mcp__claude_ai_Groww__…`). If you previously installed the Robinhood version of this guard at user level, replace both the script and its `matcher`.

**Keep the copies in sync.** `session-setup.sh` compares `~/.claude/hooks/mandate-order-guard.sh` byte-for-byte with the skill's copy and refuses to verify when they differ. Re-run the `install` line above after every guard change. If you use the skill uploaded to claude.ai, re-upload it after changes too.

**`session-setup.sh`** checks `python3`, checks the user-level copy is in sync, and runs **13 probes against every guard copy**: 7 calls that must be denied and 6 read-only calls the skill relies on that must pass. A guard that denies everything would break the analysis as surely as one that allows everything breaks the mandate. It prints `order guard verified` and exits 0 only if every probe behaves; otherwise it prints `ORDER GUARD NOT VERIFIED` and exits 1.
