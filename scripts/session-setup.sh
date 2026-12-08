#!/usr/bin/env bash
# session-setup.sh — prove the Groww guard is alive at session start.
#
# 1. Checks python3 (the guard and every script need it).
# 2. Marks hooks/mandate-order-guard.sh executable. If a user-level copy exists
#    (~/.claude/hooks/mandate-order-guard.sh, registered in ~/.claude/settings.json
#    so the guard also runs when the desk is loaded as a skill), it must be
#    byte-identical to this one: a stale copy is how an outdated guard stayed
#    live for two months on the previous broker.
# 3. Probes every guard copy: Groww tools that could change the account must be
#    DENIED, read-only Groww tools the skill uses must PASS. Probing only for
#    denials is not enough — a guard that blocks everything looks identical to
#    a working one from a single deny probe, and would silently break analysis.
#
# Exit 0 and the line "order guard verified" means the guard is evaluating rules.
# Any other outcome means it is not: the session may still analyze, but must say
# plainly that the guard is unverified. Wired as a SessionStart hook in
# .claude/settings.json (its stdout lands in the session context); in skill mode
# SKILL.md runs it by hand.

set -uo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
guard="$here/../hooks/mandate-order-guard.sh"

fail() { echo "ORDER GUARD NOT VERIFIED: $1"; echo "Treat this session as unguarded: recommend only, and say so in the report."; exit 1; }

# --- 1. python3 ------------------------------------------------------------------
command -v python3 >/dev/null 2>&1 || fail "python3 is not installed (the guard and the scripts need it)."

# --- 2. guard present and executable; user-level copy in sync ----------------------
[ -f "$guard" ] || fail "guard script not found at $guard"
chmod +x "$guard" 2>/dev/null || true
[ -x "$guard" ] || fail "guard script is not executable and chmod failed"
guards=("$guard")
user_guard="${HOME:-/nonexistent}/.claude/hooks/mandate-order-guard.sh"
if [ -f "$user_guard" ]; then
  cmp -s "$guard" "$user_guard" \
    || fail "user-level guard $user_guard differs from the skill's copy ($guard). Update it: install -m 755 '$guard' '$user_guard'"
  guards+=("$user_guard")
fi

# --- 3. probes -------------------------------------------------------------------
is_deny() {
  printf '%s' "$1" | python3 -c '
import json, sys
d = json.load(sys.stdin)
sys.exit(0 if d["hookSpecificOutput"]["permissionDecision"] == "deny" else 1)' >/dev/null 2>&1
}

# expect: deny | allow
probe() {
  local expect=$1 label=$2 payload=$3 out rc
  out=$(printf '%s' "$payload" | bash "$g" 2>&1); rc=$?
  [ "$rc" -eq 0 ] || fail "probe '$label' crashed the guard $g (rc=$rc): $out"
  if [ "$expect" = "deny" ]; then
    is_deny "$out" || fail "probe '$label' should be DENIED but $g allowed it (output: '${out}')"
  else
    [ -z "$out" ] || fail "probe '$label' should be ALLOWED but $g denied it: $out"
  fi
  n=$((n + 1))
}

call() { printf '{"tool_name":"%s","tool_input":%s}' "$1" "${2:-{\}}"; }

n=0
for g in "${guards[@]}"; do
# Could change the account, or unknown — must be denied
probe deny  "place_order"            "$(call mcp__GrowwMCP__place_order '{"trading_symbol":"RELIANCE","quantity":1,"transaction_type":"BUY","order_type":"MARKET","product":"CNC"}')"
probe deny  "modify_order"           "$(call mcp__GrowwMCP__modify_order)"
probe deny  "cancel_order"           "$(call mcp__GrowwMCP__cancel_order)"
probe deny  "create_gtt (unknown)"   "$(call mcp__claude_ai_Groww__create_gtt)"
probe deny  "place_alert (unknown)"  "$(call mcp__GrowwMCP__place_alert)"
probe deny  "malformed payload"      'not json'
probe deny  "missing tool_name"      '{"tool_input":{}}'
# Read-only tools the skill relies on — must pass
probe allow "fetch_historical_candle_data" "$(call mcp__GrowwMCP__fetch_historical_candle_data)"
probe allow "get_ltp"                "$(call mcp__GrowwMCP__get_ltp)"
probe allow "get_equity_portfolio_holdings" "$(call mcp__GrowwMCP__get_equity_portfolio_holdings)"
probe allow "calculate_equity_margin" "$(call mcp__GrowwMCP__calculate_equity_margin)"
probe allow "resolve_market_time_and_calendar" "$(call mcp__claude_ai_Groww__resolve_market_time_and_calendar)"
probe allow "curate_symbols"         "$(call mcp__GrowwMCP__curate_symbols)"
done

echo "order guard verified: ${#guards[@]} guard copy/copies x 13 probes = $n passed (7 account-changing/unknown/malformed calls denied, 6 read-only Groww calls allowed each): ${guards[*]}"
exit 0
