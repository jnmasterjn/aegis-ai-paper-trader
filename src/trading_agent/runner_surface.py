"""Tool surface presented to the decision maker (offline allowlist).

An exact allowlist, not a prompt rule. Anything not listed is rejected before
a client call is made. ``read_only_surface`` refuses mutating tool prefixes.

This is application-level defense. It cannot hide tools from the shared Moomoo
MCP connector, which exposes live and simulated order tools to whoever holds
the token. Only a separate credential-holding proxy can shrink that surface at
runtime; see ``docs/autonomy_isolation_plan.md``.
"""

from __future__ import annotations

from collections.abc import Iterable

# Deliberately conservative: blocks live orders, simulated orders, cancellations,
# modifications, crypto order tools, and anything else with these prefixes.
_MUTATING_PREFIXES = ("trading_", "crypto_account_", "sim_trade_")


class ToolNotExposed(PermissionError):
    """The decision maker attempted a tool outside its allowlist."""


class ToolSurface:
    def __init__(self, tools: Iterable[str]) -> None:
        names = frozenset(str(name).strip() for name in tools)
        if "" in names:
            raise ValueError("tool names must not be empty")
        self._tools = names

    @property
    def tools(self) -> tuple[str, ...]:
        return tuple(sorted(self._tools))

    def exposes(self, name: str) -> bool:
        return str(name).strip() in self._tools

    def require(self, name: str) -> None:
        if not self.exposes(name):
            raise ToolNotExposed(
                f"tool {name!r} is not exposed to the decision maker; "
                "only explicitly allowlisted tools may be called"
            )


def read_only_surface(names: Iterable[str]) -> ToolSurface:
    """Build a read-only surface, refusing any mutating tool name."""
    cleaned: list[str] = []
    for raw in names:
        name = str(raw).strip()
        if not name:
            raise ValueError("tool names must not be empty")
        if name.lower().startswith(_MUTATING_PREFIXES):
            raise ValueError(f"refusing to expose mutating tool {name!r}")
        cleaned.append(name)
    return ToolSurface(cleaned)
