"""Deny-by-default egress policy and guarded transport (offline).

This module is a chokepoint for a *future* proxy process. It performs no I/O
and imports no HTTP client. It is **not** OS-level network isolation: any
process with unrestricted sockets can bypass it. See
``docs/autonomy_isolation_plan.md`` for what still has to be enforced outside
this process.

The policy expresses an exact allowlist (scheme, host, port, path prefix,
method). Everything else is denied, including other paths on an allowed host,
so live endpoints are unreachable without naming them individually.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

_HTTPS_PORT = 443
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
_ENCODED_SEPARATOR = re.compile(r"%2f|%5c", re.IGNORECASE)


class EgressDenied(PermissionError):
    """A request was refused before any transport call was made."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


class RedirectRefused(EgressDenied):
    """A redirect response was observed; redirects are never followed."""


@dataclass(frozen=True)
class EgressRoute:
    scheme: str
    host: str
    port: int
    path_prefix: str
    methods: frozenset[str] = frozenset({"GET"})
    allow_query: bool = False

    def __post_init__(self) -> None:
        if self.scheme != "https":
            raise ValueError("only https routes can be allowlisted")
        host = self.host.strip().lower().rstrip(".")
        if not host or "/" in host or "@" in host:
            raise ValueError("route host must be a bare hostname")
        if isinstance(self.port, bool) or not 1 <= int(self.port) <= 65535:
            raise ValueError("route port must be between 1 and 65535")
        prefix = self.path_prefix
        if not prefix.startswith("/") or "?" in prefix or "#" in prefix:
            raise ValueError("route path_prefix must be an absolute path without query")
        methods = frozenset(str(method).strip().upper() for method in self.methods)
        if not methods or any(not method for method in methods):
            raise ValueError("route methods must not be empty")
        if not isinstance(self.allow_query, bool):
            raise ValueError("route allow_query must be a bool")
        object.__setattr__(self, "host", host)
        object.__setattr__(self, "port", int(self.port))
        object.__setattr__(self, "methods", methods)


@dataclass(frozen=True)
class EgressPolicy:
    """Exact allowlist. An empty policy denies every request."""

    routes: tuple[EgressRoute, ...] = ()

    @classmethod
    def deny_all(cls) -> EgressPolicy:
        return cls(())

    def check(self, method: str, url: str) -> EgressRoute:
        if not isinstance(method, str) or not method.strip():
            raise EgressDenied("METHOD_DENIED", "an HTTP method is required")
        method = method.strip().upper()
        if not isinstance(url, str) or not url.strip():
            raise EgressDenied("URL_INVALID", "a URL is required")
        if any(char.isspace() for char in url):
            raise EgressDenied("URL_INVALID", "URL must not contain whitespace")
        parts = urlsplit(url)
        if parts.scheme.lower() != "https":
            raise EgressDenied("SCHEME_DENIED", f"scheme {parts.scheme!r} is not https")
        if parts.username is not None or parts.password is not None:
            raise EgressDenied("USERINFO_DENIED", "URL must not embed user information")
        if not parts.hostname:
            raise EgressDenied("HOST_DENIED", "URL has no host")
        host = parts.hostname.lower().rstrip(".")
        try:
            port = parts.port
        except ValueError as exc:
            raise EgressDenied("PORT_DENIED", f"invalid port: {exc}") from exc
        if port is None:
            port = _HTTPS_PORT
        if parts.fragment:
            raise EgressDenied("FRAGMENT_DENIED", "URL must not contain a fragment")
        path = _normalise_path(parts.path or "/")

        for route in self.routes:
            if route.host != host or route.port != port:
                continue
            if not _path_matches(path, route.path_prefix):
                continue
            if method not in route.methods:
                raise EgressDenied(
                    "METHOD_DENIED",
                    f"{method} is not permitted for {host}{route.path_prefix}",
                )
            if parts.query and not route.allow_query:
                raise EgressDenied(
                    "QUERY_DENIED",
                    f"query strings are not permitted for {host}{route.path_prefix}",
                )
            return route

        if any(route.host == host and route.port == port for route in self.routes):
            raise EgressDenied("PATH_DENIED", f"path {path!r} is not allowlisted")
        raise EgressDenied("HOST_DENIED", f"host {host!r} is not allowlisted")


def _normalise_path(raw_path: str) -> str:
    if _CONTROL_CHARS.search(raw_path) or "\\" in raw_path:
        raise EgressDenied("PATH_DENIED", "path contains control or separator characters")
    if _ENCODED_SEPARATOR.search(raw_path):
        raise EgressDenied("PATH_DENIED", "path must not encode separators")
    decoded = unquote(raw_path)
    if _CONTROL_CHARS.search(decoded):
        raise EgressDenied("PATH_DENIED", "path decodes to control characters")
    if any(segment in (".", "..") for segment in decoded.split("/")):
        raise EgressDenied("PATH_DENIED", "path must not contain dot segments")
    normalised = posixpath.normpath(decoded)
    if not normalised.startswith("/"):
        raise EgressDenied("PATH_DENIED", "path must be absolute")
    return normalised


def _path_matches(path: str, prefix: str) -> bool:
    if prefix.endswith("/"):
        return path.startswith(prefix)
    return path == prefix or path.startswith(prefix + "/")


@dataclass(frozen=True)
class HttpResponse:
    status_code: int
    headers: Mapping[str, str]
    body: bytes


class GuardedTransport:
    """Re-checks every request against the policy before delegating.

    The injected transport must not follow redirects; any 3xx or ``Location``
    header is refused here before a second hop can happen.
    """

    def __init__(self, policy: EgressPolicy, transport) -> None:
        if not isinstance(policy, EgressPolicy):
            raise TypeError("an EgressPolicy is required")
        if not callable(transport):
            raise TypeError("a callable transport is required")
        self._policy = policy
        self._transport = transport

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: tuple[tuple[str, str], ...] = (),
        body: bytes | None = None,
    ) -> HttpResponse:
        self._policy.check(method, url)
        response = self._transport(method, url, tuple(headers), body)
        if not isinstance(response, HttpResponse):
            raise EgressDenied("RESPONSE_INVALID", "transport returned an unknown response type")
        lowered = {str(key).lower() for key in response.headers}
        if 300 <= response.status_code < 400 or "location" in lowered:
            raise RedirectRefused(
                "REDIRECT_REFUSED",
                f"HTTP {response.status_code} redirect was not followed",
            )
        return response
