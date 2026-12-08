#!/usr/bin/env bash
# mandate-order-guard.sh — PreToolUse guard for the Agentic Trading Desk (Groww).
#
# The desk is RECOMMEND-ONLY on Groww: the agent analyzes, sizes an order
# ticket, and the user places it in the Groww app. The Groww MCP (as verified
# 2026-12-08) exposes no order-placement tool, and none is authorized here: the
# Mandate for Groww covers no autonomous execution.
#
# So this guard is an ALLOWLIST of read-only Groww tools. Any Groww tool whose
# name is not on it is DENIED — including order tools Groww might add later
# (place/modify/cancel order, GTT, alerts, ...). A new tool has to be reviewed
# and added here deliberately; it never becomes usable by default.
#
# Read-only = the tool name (after the server prefix) starts with get_, fetch_,
# calculate_, curate_ or resolve_, or is calculator / fno_mcx_contracts_search_tool.
#
# Everything fails CLOSED: an unparseable payload, a missing tool_name, or a
# missing python3 is a deny, never a pass. (A plain non-zero exit would be a
# non-blocking error — i.e. ALLOW — so every deny is a JSON decision on exit 0,
# and the registered command wraps this script with `|| exit 2`.)
#
# Install: PreToolUse hook, matcher "mcp__.*[Gg]roww.*" (regex: the server
# prefix differs between installs, e.g. mcp__GrowwMCP__ vs mcp__claude_ai_Groww__).
# scripts/session-setup.sh smoke-tests it on both sides (deny and allow).

set -uo pipefail

deny_raw() {
  # Static JSON, no dependencies: usable even when python3 is missing.
  printf '%s\n' "{\"hookSpecificOutput\":{\"hookEventName\":\"PreToolUse\",\"permissionDecision\":\"deny\",\"permissionDecisionReason\":\"$1\"}}"
  exit 0
}

command -v python3 >/dev/null 2>&1 \
  || deny_raw "MANDATE BLOCK: python3 is not installed, so the Groww guard cannot read the tool call and is failing closed."

payload=$(cat)

# Prints the tool name, or exits non-zero if the payload is unusable.
tool=$(printf '%s' "$payload" | python3 -c '
import json, sys
try:
    d = json.load(sys.stdin)
except Exception:
    sys.exit(1)
t = d.get("tool_name") if isinstance(d, dict) else None
if not isinstance(t, str) or not t:
    sys.exit(1)
print(t)
' 2>/dev/null) \
  || deny_raw "MANDATE BLOCK: hook payload is not valid JSON with a tool_name; the guard cannot evaluate the call and is failing closed."

# Server prefix stripped: mcp__GrowwMCP__get_ltp -> get_ltp
name=${tool##*__}

case "$name" in
  get_*|fetch_*|calculate_*|curate_*|resolve_*|calculator|fno_mcx_contracts_search_tool)
    exit 0 ;;  # read-only: fall through to the normal permission flow
esac

# Tool name is a fixed identifier from the harness; strip anything that would
# break the JSON string anyway.
safe=$(printf '%s' "$tool" | tr -cd 'A-Za-z0-9_.-')
deny_raw "MANDATE BLOCK ($safe): the desk is recommend-only on Groww. Only read-only Groww tools (get_/fetch_/calculate_/curate_/resolve_) are allowed; any tool that places, modifies or cancels orders, or is not on the read-only allowlist, is denied. Give the user an order ticket to place in the Groww app instead."
