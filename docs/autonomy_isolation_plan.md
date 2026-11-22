# Autonomous paper execution: isolation and go/no-go plan

Status: **not activated**. No order has been sent. This document is a design and checklist
only; it does not change code, OAuth scopes, or AGENTS.md. No `trade:write` is requested
here.

## Implementation status (2026-11-22)

Offline guard components now exist and are covered by mock-only tests. A separate
two-operation executor has also been verified inside a default-deny container with a
mocked upstream. These reduce bug and prompt-injection risk. The in-process guards are not
wired to the CLI, dashboard, or broker. The container proves executor isolation but has no
real transport, credential proxy, or order path, and it does not restrict Qoder's MCP
connector.

| Control | Status | Evidence |
|---|---|---|
| Deny-by-default URL allowlist, method/path pinning, redirect refusal | In-process, tested, not wired | `src/trading_agent/egress_policy.py`, `tests/test_egress_policy.py` |
| Operator kill switch (halt file) | In-process, tested; also blocks the mocked gateway | `src/trading_agent/execution_guard.py`, `paper_gateway.py` |
| Missing, stale, future, naive timestamp rejection | In-process, tested; account ≤15 min, quote ≤5 min in the gateway | `execution_guard.py`, `paper_gateway.py` |
| Reconciliation; unknown outcome halts and never resubmits | Pure state machine, tested; gateway status path only | `execution_guard.py`, `paper_gateway.py` |
| Decision-maker tool allowlist; mutating prefixes refused | In-process, tested; cannot shrink the shared connector | `src/trading_agent/runner_surface.py` |
| Two-operation mocked gateway | Implemented and tested in a container, including dedup across a restart | `paper_gateway.py`, `gateway_stdio.py`, `tests/test_paper_gateway.py` |
| OS/network egress isolation for the mocked executor | **Verified** (`--network none`, only `lo`, live IPs and DNS blocked) | `ops/gateway/verify_isolation.py` |
| Qoder MCP connector restriction | **Not implemented; separate surface** | executor container does not constrain MCP tools |
| Token custody outside the agent process | **Not implemented** | no proxy exists |
| Signed approval with TTL and one-time nonce | **Not implemented** | design only |
| Hash-chained append-only audit log | **Not implemented** | design only |
| `trade:write` scope | **Not requested, not granted** | permission blocker |

## Why this exists

Moomoo's OAuth model has no separate simulated-write scope. Submitting a simulated order
(`sim_trade_input_order`) requires `trade:write`, and `trade:write` is also the scope that
exposes live order tools such as `trading_order_place`. Granting write access only for
paper trades therefore grants live-order capability at the scope level.

The current system is read-only. An offline simulated broker exists in
`src/trading_agent/sim_trade_broker.py`, but it is disabled, not imported by the CLI, and
has never been invoked against Moomoo.

## What does not count as isolation

Each of these is useful defense in depth, but none isolates a compromised process from the
network or from live endpoints:

- A host/path allowlist inside the same Python process.
- `AGENTS.md` rules, system prompts, or policy text.
- Response tripwires and deduplication (integrity, not isolation).
- Refusing redirects (correct, but still in-process).
- Tests with mock transports (proof of logic, not of runtime containment).
- A mocked executor in a network-disabled container. It proves executor containment, but
  not that a real transport, token, or live endpoint is safe.
- Restricting one container while Qoder's MCP connector remains separately reachable.

If the agent process is compromised, prompt-injected, or simply buggy, in-process checks
can be bypassed. Isolation must be enforced by the operating system, the network, and a
separate credential holder.

## Threat model

1. Prompt injection from research text, news, or tool output steers the agent to call an
   unintended tool.
2. A bug or dependency issue lets the process issue arbitrary HTTPS requests.
3. The agent reads or leaks the OAuth token and calls the MCP server directly.
4. A model hallucinates quantity, price, symbol, or account and bypasses sizing.
5. Duplicate or ambiguous submissions leave local and broker state divergent.
6. A kill switch exists in name only and does not stop an in-flight loop.

## Target architecture (defense in depth)

```
agent process (no network, no token)
        │  order intent (JSON schema, no free text)
        ▼
approval gate (user-signed, short TTL, one-time nonce)
        │
        ▼
MCP firewall proxy (only egress path; parses JSON-RPC)
   allows: tools/call sim_trade_input_order, validated schema, type-2 account
   blocks: every other tool, especially trading_order_*, account_* writes, sim_trade_cancel,
           sim_trade_modify
        │  TLS, token held only here
        ▼
mcp.moomoo.com (egress allowlist: this host only)
```

Isolation layers, in priority order:

### P0 — Network egress default-deny

- Run the order-capable process in a dedicated VM or container, not the desktop session.
- Default-deny egress; allow only `mcp.moomoo.com:443` through the proxy.
- Pin DNS; block link-local/metadata ranges; block localhost services.
- Log every connection with timestamp, host, and bytes; alert on any denied attempt.
- Test with canary hosts and confirm denials before any live submission.

Verified for the mocked executor on 2026-11-22: the stock `python:3.13-slim` container runs
with `--network none`, a read-only root, no capabilities, and a non-root UID. Canaries to
the resolved `mcp.moomoo.com` and `webapi.moomoo.com` IPs, public IPs, and DNS all fail;
only `lo` exists. A disposable named volume also shows the dedup ledger surviving a
container restart (a second container refuses the same client order id). This is runtime
evidence for the executor pattern, not for Qoder's MCP connector, a real proxy, or a
credential-holding process.

### P0 — MCP firewall proxy with tool allowlist

- The proxy terminates the MCP connection and parses JSON-RPC.
- Allow exactly one tool call: `sim_trade_input_order`, with a strict argument schema.
- Re-validate account type 2, market 100, title, symbol allowlist, positive integer
  quantity, and a price no worse than the approved intent.
- Deny all other tools and methods. Deny batch calls, unknown methods, and malformed
  payloads.
- Keep an append-only, hash-chained log of every accepted and denied call.
- Note: TLS to the server means the proxy cannot see tool names unless it is the MCP
  client. The proxy must therefore hold the token and act as the sole MCP client; the
  agent talks to the proxy over a narrow local socket.

### P1 — Credential custody

- The OAuth token lives only in the proxy or a secret store, never in the agent process,
  logs, prompts, or environment of the agent.
- The agent cannot initiate OAuth or broaden scopes.
- Revocation drill: revoke in the Moomoo console and confirm the proxy fails closed.

### P2 — Human approval gate

- The agent emits a signed order intent with a hash of symbol, side, quantity, price cap,
  and account reference.
- The user approves that exact hash with a short TTL (for example 15 minutes) and a
  one-time nonce.
- The proxy verifies the signature and nonce; it refuses expired, reused, or edited
  intents.
- Quantity and price come from the deterministic risk engine, never from model text.

### P3 — Kill switch

Three independent triggers:

1. **Soft halt:** a `HALT` file checked by the agent and the proxy before every call.
   Creating it stops new submissions immediately.
2. **Hard halt:** the proxy circuit breaker closes its listener on repeated errors, breach
   of daily notional, or an unexpected response shape.
3. **External halt:** the user revokes OAuth in the Moomoo console.

Drill procedure: create `HALT`, attempt one submission, confirm a local refusal with zero
upstream connections in the proxy log, then remove the flag after review. Exits are not
blocked by the daily-loss switch; cancelling open orders remains a separate, explicit user
action. The tool cannot auto-flatten positions.

### P4 — Reconciliation

- **Pre-trade:** read account, positions, and open orders through the read-only path;
  compare with the local ledger; abort on any mismatch.
- **Post-trade:** poll order detail until terminal; record broker order id, filled
  quantity, and average price; compare with the local fill. An uncertain response keeps
  the deduplication key and blocks a retry.
- **Daily:** diff cash, positions, and fills; write a reconciliation report; halt on
  unexplained differences.
- **Restart:** replay the local ledger and broker history; never infer a fill.

### P5 — Logging and audit

- Append-only JSONL, hash-chained, with run id, approval hash, proxy decision, and broker
  order id.
- No tokens, no full account number, no personal data.
- Every rejection and denial is retained.

## Go/no-go checklist

All items must be true before a single simulated order is submitted. Each needs evidence,
not intent. Offline unit evidence exists for the egress policy, kill switch, freshness,
reconciliation, tool allowlist, and the mocked gateway. Runtime evidence now exists for
default-deny egress of the mocked executor only. Every item below still requires evidence
for a real order path, and the checklist remains unchecked because no real transport,
token, proxy, or approval gate exists.

- [ ] A separate written user decision explicitly authorizes `trade:write` for this narrow
      purpose, with a stated expiry and review date.
- [ ] Dedicated VM or container; no access to personal files or the desktop session.
- [ ] Default-deny egress verified with canary hosts; only the proxy can reach Moomoo.
- [ ] MCP firewall proxy allowlists one tool and denies every live/order-mutating tool in
      tests, including malformed and batch payloads.
- [ ] Token custody verified: the agent process cannot read the token; revocation fails
      closed.
- [ ] Approval gate rejects expired, reused, edited, and unsigned intents.
- [ ] Kill-switch drill passed within the target time; zero upstream connections after
      halt.
- [ ] Reconciliation passes on a clean account and detects an injected mismatch.
- [ ] Risk engine is the only sizer; config limits unchanged; no model-supplied quantity
      or price.
- [ ] Account is re-verified as type 2, market 100, title match, at submission time.
- [ ] Logs are append-only and contain no secrets.
- [ ] Incident runbook reviewed: halt, revoke, reconcile, report.

## No-go conditions

Any one of these blocks activation:

- The agent process can reach any host other than the proxy.
- Qoder's MCP connector remains reachable with order-capable tools; the executor container
  does not constrain it.
- Write scope exists but the tool allowlist is untested or bypassable.
- Approval can be generated by the agent, replayed, or edited after signing.
- Reconciliation is unavailable or an unexplained mismatch is unresolved.
- The kill switch has not been drilled.
- Logs can be silently modified or contain secrets.

## Minimum next steps for the user

1. Decide whether `trade:write` exposure is acceptable at all for this competition.
2. If yes, provision the credential-holding proxy and real transport. The mocked executor
   container verifies the container/egress pattern, but it has no real token or broker and
   does not constrain Qoder's MCP connector.
3. Rehearse the checklist on a mock MCP server with recorded traffic.
4. Only then request the scope in the Moomoo console and change the default broker.

Until then, keep the default broker disabled. The dashboard and decision logs remain the
submission evidence, with 0 official fills stated explicitly.
