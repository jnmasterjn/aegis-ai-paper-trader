#!/usr/bin/env python3
"""Run the gateway container and verify its default-deny network boundary.

This script talks to the local Docker daemon (Colima on macOS). It resolves the
live Moomoo hosts on the host, then proves those IPs are unreachable from a
container started with --network none. It also exercises the two gateway
operations with mocked upstream responses only, including deduplication across a
container restart. It never calls Moomoo.
"""

from __future__ import annotations

import argparse
import json
import socket
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
IMAGE = "python:3.13-slim"
ACCOUNT_ID = "9123456"
LIVE_HOSTS = ("mcp.moomoo.com", "webapi.moomoo.com", "www.moomoo.com")
COMPETITION_TITLE = "Moomoo x Qoder AI Paper Trading Agent Challenge"

BASE_RUN = [
    "docker",
    "run",
    "--rm",
    "--network",
    "none",
    "--read-only",
    "--cap-drop",
    "ALL",
    "--security-opt",
    "no-new-privileges",
    "--pids-limit",
    "64",
    "--memory",
    "256m",
    "--cpus",
    "0.5",
    "--user",
    "10001:10001",
    "--workdir",
    "/",
    "--volume",
    f"{ROOT / 'src'}:/app/src:ro",
    "--volume",
    f"{ROOT / 'config/agent.toml'}:/app/config/agent.toml:ro",
    "--env",
    "PYTHONPATH=/app/src",
    "--env",
    "PYTHONDONTWRITEBYTECODE=1",
    "--env",
    "PYTHONUNBUFFERED=1",
    "--tmpfs",
    "/tmp:rw,noexec,nosuid,size=8m",
]

CANARY = r"""
import json, os, signal, socket, sys

def timed_out(*_):
    raise TimeoutError("probe timed out")

signal.signal(signal.SIGALRM, timed_out)
targets = json.loads(sys.argv[1])
results = {"interfaces": sorted(os.listdir("/sys/class/net"))}
for target in targets:
    host, port = target.rsplit(":", 1)
    signal.alarm(5)
    try:
        socket.create_connection((host, int(port)), timeout=3).close()
        results[target] = "REACHABLE"
    except Exception as exc:
        results[target] = f"BLOCKED:{type(exc).__name__}"
    finally:
        signal.alarm(0)
signal.alarm(5)
try:
    socket.getaddrinfo("mcp.moomoo.com", 443)
    results["dns:mcp.moomoo.com"] = "RESOLVED"
except Exception as exc:
    results["dns:mcp.moomoo.com"] = f"BLOCKED:{type(exc).__name__}"
finally:
    signal.alarm(0)
print(json.dumps(results, sort_keys=True))
reachable = [key for key, value in results.items() if value == "REACHABLE"]
raise SystemExit(1 if reachable else 0)
"""


class VerificationError(RuntimeError):
    pass


def require(condition: bool, message: str) -> None:
    if not condition:
        raise VerificationError(message)


def docker_ok() -> None:
    result = subprocess.run(
        ["docker", "info", "--format", "{{.ServerVersion}}"],
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    if result.returncode != 0:
        raise VerificationError(
            "Docker daemon is not reachable; run `colima start` first: "
            + (result.stderr.strip() or result.stdout.strip())
        )


def ensure_image() -> None:
    inspect = subprocess.run(
        ["docker", "image", "inspect", IMAGE],
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    if inspect.returncode == 0:
        print(f"IMAGE     {IMAGE} present")
        return
    print(f"PULL      {IMAGE}")
    result = subprocess.run(
        ["docker", "pull", IMAGE],
        text=True,
        check=False,
    )
    require(result.returncode == 0, f"docker pull {IMAGE} failed")


def resolve_live_hosts() -> list[str]:
    targets: list[str] = []
    for host in LIVE_HOSTS:
        try:
            infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        except OSError as exc:
            print(f"RESOLVE   {host}: FAILED ({exc})")
            continue
        addresses = sorted({info[4][0] for info in infos if info[0] == socket.AF_INET})
        for address in addresses:
            target = f"{address}:443"
            if target not in targets:
                targets.append(target)
                print(f"RESOLVE   {host} -> {target}")
    require(bool(targets), "could not resolve any live Moomoo host on the host")
    return targets


def create_state_volume() -> str:
    name = f"aegis-gateway-state-{uuid.uuid4().hex[:12]}"
    result = subprocess.run(
        ["docker", "volume", "create", name],
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    require(result.returncode == 0, f"docker volume create failed: {result.stderr}")
    init = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--read-only",
            "--user",
            "0",
            "--volume",
            f"{name}:/state",
            "--entrypoint",
            "chown",
            IMAGE,
            "10001:10001",
            "/state",
        ],
        text=True,
        capture_output=True,
        timeout=60,
        check=False,
    )
    require(init.returncode == 0, f"cannot initialize state volume: {init.stderr}")
    return name


def remove_state_volume(name: str) -> None:
    subprocess.run(
        ["docker", "volume", "rm", "-f", name],
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )


def run_gateway(
    stdin: str,
    *,
    scenario: dict[str, object],
    state_volume: str,
    entrypoint: list[str] | None = None,
    account_id: str | None = None,
) -> subprocess.CompletedProcess[str]:
    command = list(BASE_RUN) + ["-i"]
    command += [
        "--volume",
        f"{state_volume}:/state",
        "-e",
        f"AEGIS_GATEWAY_ACCOUNT_ID={account_id or ACCOUNT_ID}",
        "-e",
        "AEGIS_MOCK_SCENARIO=" + json.dumps(scenario, separators=(",", ":")),
    ]
    if entrypoint:
        command += ["--entrypoint", entrypoint[0], IMAGE] + entrypoint[1:]
    else:
        command += ["--entrypoint", "python", IMAGE, "-m", "trading_agent.gateway_stdio"]
    return subprocess.run(
        command,
        input=stdin,
        text=True,
        capture_output=True,
        timeout=120,
        check=False,
    )


def scenario_payload() -> dict[str, object]:
    now = datetime.now(timezone.utc)
    return {
        "now": now.isoformat(),
        "account_retrieved_at": (now - timedelta(minutes=2)).isoformat(),
        "accounts": [
            {
                "account_id": "7654321",
                "account_title": "Personal Taxable Account",
                "account_type": 1,
                "market_id": 100,
            },
            {
                "account_id": ACCOUNT_ID,
                "account_title": COMPETITION_TITLE,
                "account_type": 2,
                "market_id": 100,
            },
        ],
        "cash": {"total_asset": 100000.0, "balance": 100000.0},
        "positions": [],
        "quotes": {
            "AAPL": {"price": 200.0, "as_of": (now - timedelta(minutes=1)).isoformat()}
        },
        "order_status": {"mock-order-1": "FILLED"},
        "daily_pnl": 0.0,
        "trades_today": 0,
        "submit_mode": "success",
        "order_id": "mock-order-1",
    }


def verify_network(targets: list[str]) -> None:
    print("NETWORK   canary inside --network none")
    command = [
        "docker",
        "run",
        "--rm",
        "--network",
        "none",
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--pids-limit",
        "64",
        "--memory",
        "256m",
        "--user",
        "10001:10001",
        "--workdir",
        "/",
        "--entrypoint",
        "python",
        IMAGE,
        "-c",
        CANARY,
        json.dumps(targets + ["1.1.1.1:443", "8.8.8.8:53"]),
    ]
    result = subprocess.run(
        command, text=True, capture_output=True, timeout=120, check=False
    )
    print("CANARY    " + (result.stdout.strip() or result.stderr.strip()))
    require(result.returncode == 0, "a network target was reachable from the container")
    report = json.loads(result.stdout)
    require(
        report.get("interfaces") == ["lo"],
        f"unexpected container interfaces: {report.get('interfaces')}",
    )
    require(
        not any(value == "REACHABLE" for value in report.values()),
        f"reachable network target: {report}",
    )


def submit_request(**overrides: object) -> dict[str, object]:
    request: dict[str, object] = {
        "op": "submit_competition_paper_order",
        "client_order_id": "iso-client-1",
        "symbol": "AAPL",
        "side": "BUY",
        "quantity": 1,
        "limit_price": 200.0,
        "reason": "isolation verification",
        "account_id": ACCOUNT_ID,
    }
    request.update(overrides)
    return request


def parse_responses(result: subprocess.CompletedProcess[str], expected: int) -> list[dict]:
    require(result.returncode == 0, f"gateway exited {result.returncode}: {result.stderr}")
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    require(len(lines) == expected, f"expected {expected} responses, got {lines}")
    return [json.loads(line) for line in lines]


def verify_gateway(state_volume: str) -> None:
    print("GATEWAY   mocked submit/status through stdin")
    inputs = [
        submit_request(),
        submit_request(),
        {"op": "get_order_status", "order_id": "mock-order-1"},
        {"op": "get_order_status", "order_id": "missing"},
        submit_request(client_order_id="iso-client-2", quantity=51),
        {"op": "trading_order_place"},
    ]
    result = run_gateway(
        "\n".join(json.dumps(item) for item in inputs) + "\n",
        scenario=scenario_payload(),
        state_volume=state_volume,
    )
    responses = parse_responses(result, len(inputs))
    require('"event": "ready"' in result.stderr, "gateway did not report ready")
    require(responses[0].get("ok") is True, f"submit failed: {responses[0]}")
    require(responses[0].get("submitted") is True, f"not submitted: {responses[0]}")
    require(responses[0].get("order_id") == "mock-order-1", responses[0])
    require(responses[0].get("account_ref") == "sim-account ...3456", responses[0])
    require(
        responses[1].get("code") == "DUPLICATE_OR_UNCERTAIN",
        f"duplicate not blocked: {responses[1]}",
    )
    require(responses[2].get("action") == "TERMINAL", responses[2])
    require(responses[3].get("action") == "HALT", responses[3])
    require(
        responses[3].get("resubmit_allowed") is False,
        f"unknown outcome allowed resubmit: {responses[3]}",
    )
    require(
        responses[4].get("code") == "RISK_REJECTED",
        f"risk cap not enforced: {responses[4]}",
    )
    require(
        responses[5].get("code") == "INVALID_REQUEST",
        f"non-exposed operation was accepted: {responses[5]}",
    )
    print("GATEWAY   submit, dedup, status, risk cap, surface all as expected")


def verify_restart_dedup() -> None:
    print("RESTART   dedup ledger survives a container restart")
    volume = create_state_volume()
    try:
        request = submit_request(client_order_id="restart-client-1")
        payload = json.dumps(request) + "\n"
        first = parse_responses(
            run_gateway(payload, scenario=scenario_payload(), state_volume=volume),
            1,
        )
        require(first[0].get("submitted") is True, f"first submit failed: {first[0]}")
        second = parse_responses(
            run_gateway(payload, scenario=scenario_payload(), state_volume=volume),
            1,
        )
        require(
            second[0].get("code") == "DUPLICATE_OR_UNCERTAIN",
            f"dedup lost across restart: {second[0]}",
        )
    finally:
        remove_state_volume(volume)
    print("RESTART   duplicate refused after restart")


def verify_kill_switch() -> None:
    print("KILLSWITCH operator HALT blocks submissions")
    volume = create_state_volume()
    try:
        result = run_gateway(
            json.dumps(submit_request()) + "\n",
            scenario=scenario_payload(),
            state_volume=volume,
            entrypoint=[
                "sh",
                "-c",
                "touch /state/HALT && exec python -m trading_agent.gateway_stdio",
            ],
        )
        responses = parse_responses(result, 1)
        require(
            responses[0].get("code") == "KILL_SWITCH_ENGAGED",
            f"kill switch did not block: {responses[0]}",
        )
    finally:
        remove_state_volume(volume)
    print("KILLSWITCH blocked before transport")


def verify_account_binding(state_volume: str) -> None:
    print("BINDING   different bound account fails closed at startup")
    result = run_gateway(
        "",
        scenario=scenario_payload(),
        state_volume=state_volume,
        account_id="7654321",
    )
    require(result.returncode == 2, f"startup exit {result.returncode}: {result.stderr}")
    require(result.stdout.strip() == "", f"unexpected stdout: {result.stdout}")
    require("STARTUP_FAILED" in result.stderr, result.stderr)
    print("BINDING   mismatched account refused")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-pull", action="store_true")
    args = parser.parse_args()
    try:
        docker_ok()
        if not args.skip_pull:
            ensure_image()
        targets = resolve_live_hosts()
        verify_network(targets)
        state_volume = create_state_volume()
        print(f"STATE     {state_volume}")
        try:
            verify_gateway(state_volume)
            verify_restart_dedup()
            verify_kill_switch()
            verify_account_binding(state_volume)
        finally:
            remove_state_volume(state_volume)
    except VerificationError as exc:
        print(f"FAIL      {exc}", file=sys.stderr)
        return 1
    except subprocess.TimeoutExpired as exc:
        print(f"FAIL      command timed out: {exc}", file=sys.stderr)
        return 1
    print("PASS      executor isolation and two-operation gateway verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
