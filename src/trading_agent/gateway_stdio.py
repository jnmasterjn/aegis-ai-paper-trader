"""stdin/stdout JSON-lines entrypoint for the isolated paper gateway.

stdout carries only responses to the two exposed operations. Diagnostics go to
stderr. The process imports no network client; the container is started with a
default-deny network namespace.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping

from .config import DEFAULT_CONFIG_PATH
from .paper_gateway import (
    STATUS_OPERATION,
    SUBMIT_OPERATION,
    PaperExecutionGateway,
)

MAX_REQUEST_BYTES = 64 * 1024


def _emit(payload: Mapping[str, object]) -> None:
    sys.stdout.write(json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def _emit_error(code: str, detail: str) -> None:
    _emit({"ok": False, "code": code, "detail": detail, "submitted": False})


def _build_gateway() -> PaperExecutionGateway:
    account_id = os.environ.get("AEGIS_GATEWAY_ACCOUNT_ID", "").strip()
    if not account_id:
        raise RuntimeError("AEGIS_GATEWAY_ACCOUNT_ID is required")
    raw_scenario = os.environ.get("AEGIS_MOCK_SCENARIO", "")
    if not raw_scenario.strip():
        raise RuntimeError("AEGIS_MOCK_SCENARIO is required")
    try:
        scenario = json.loads(raw_scenario)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"AEGIS_MOCK_SCENARIO is not valid JSON: {exc}") from exc
    if not isinstance(scenario, Mapping):
        raise RuntimeError("AEGIS_MOCK_SCENARIO must be a JSON object")
    return PaperExecutionGateway(
        expected_account_id=account_id,
        scenario=scenario,
        state_dir=os.environ.get("AEGIS_STATE_DIR", "/state"),
        config_path=os.environ.get("AEGIS_CONFIG_PATH", str(DEFAULT_CONFIG_PATH)),
    )


def main(argv: list[str] | None = None) -> int:
    del argv
    try:
        gateway = _build_gateway()
    except Exception as exc:
        sys.stderr.write(
            json.dumps(
                {
                    "event": "startup_failed",
                    "code": "STARTUP_FAILED",
                    "detail": f"{type(exc).__name__}: {exc}",
                },
                sort_keys=True,
            )
            + "\n"
        )
        sys.stderr.flush()
        return 2

    sys.stderr.write(
        json.dumps(
            {
                "event": "ready",
                "account_ref": gateway.account_ref,
                "operations": [SUBMIT_OPERATION, STATUS_OPERATION],
            },
            sort_keys=True,
        )
        + "\n"
    )
    sys.stderr.flush()

    try:
        for line in sys.stdin:
            if not line.strip():
                continue
            if len(line.encode("utf-8")) > MAX_REQUEST_BYTES:
                _emit_error("INVALID_REQUEST", "request exceeds the 64 KiB limit")
                continue
            try:
                request = json.loads(line)
            except json.JSONDecodeError:
                _emit_error("INVALID_REQUEST", "request is not valid JSON")
                continue
            _emit(gateway.handle(request))
    except BrokenPipeError:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
