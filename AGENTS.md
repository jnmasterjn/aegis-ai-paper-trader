# Agent rules (paper only)

These rules are non-negotiable for any AI agent operating in this repository.

1. Never place, modify, or cancel a real brokerage order. No live adapter exists and none
   may be added without a separate written decision.
2. Never request or use the Moomoo `trade:write` OAuth scope. The MCP connection is
   read-only: `quote:read`, optionally `trade:read`.
3. Never ask for or handle a trading password, OTP, API secret, or OAuth token.
   Authentication happens in the user's browser.
4. Do not run `paper-order` without explicit user approval in the current session.
   `--confirm-paper` is a user gate, not an agent convenience flag.
5. Never loosen risk limits in `config/agent.toml` to make a trade pass. A proposal must
   fit the limits or be rejected.
6. Do not invent prices, fundamentals, or news. Every market claim needs a source and
   timestamp from Moomoo MCP or a cited public source.
7. Tests and demos use synthetic data only. They must not call Moomoo trading or
   simulated-trading endpoints.
8. Record rejected proposals and their reasons. Do not hide risk vetoes.
9. This project is educational and is not financial advice.
