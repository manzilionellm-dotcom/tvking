#!/usr/bin/env python3
"""Check emulator TCP proxy routing before app launch. No provider/service probe."""

import argparse
import json
import re
import shlex
import subprocess
import time
from pathlib import Path

from playback_benchmark import Device, QAError, script_hashes
from witness_server import write_json


def stderr_category(raw):
    value = raw.decode(errors="replace").casefold()
    for terms, code in [
        (("network is unreachable", "no route to host"), "route_unavailable"),
        (("connection refused",), "connection_refused"),
        (("connection reset",), "connection_reset"),
        (("permission denied", "operation not permitted"), "permission_denied"),
        (("unknown option", "unrecognized option", "invalid option"), "unsupported_option"),
        (("unknown command", "not found"), "command_unavailable"),
        (("timed out", "timeout"), "timeout"),
        (("bad address", "resolve"), "address_error"),
        (("bad argument", "invalid argument", "usage:"), "invalid_arguments"),
    ]:
        if any(term in value for term in terms):
            return code
    return "other_stderr" if raw else None


def probe_command(device, argv, timeout):
    script = " ".join(shlex.quote(str(item)) for item in argv)+"\n"
    try:
        process = subprocess.run(["adb", "-s", device.serial, "shell", "-T", script],
            capture_output=True, timeout=max(.1, timeout))
        return process.stdout.decode(errors="replace"), {"returncode": process.returncode,
            "stdout_bytes": len(process.stdout), "stderr_bytes": len(process.stderr),
            "stderr_category": stderr_category(process.stderr)}
    except subprocess.TimeoutExpired:
        return "", {"returncode": None, "stdout_bytes": 0, "stderr_bytes": None,
                    "stderr_category": "adb_probe_timeout"}


def http_proof(response):
    first = response.splitlines()[0] if response else ""
    status = re.fullmatch(r"HTTP/(1\.[01]) ([0-9]{3})(?: .*)?", first)
    result = {"local_response_bytes": len(response.encode()),
        "local_response_status_line": "HTTP/"+status.group(1)+" "+status.group(2) if status else None,
        "local_fixture_http_200": status is not None and status.group(2) == "200"}
    try:
        body = json.loads(response.replace("\r\n", "\n").partition("\n\n")[2])
        result["local_fixture_body_verified"] = (isinstance(body, dict)
            and body.get("user_info", {}).get("auth") == 1
            and body.get("user_info", {}).get("max_connections") == "1")
    except (ValueError, AttributeError):
        result["local_fixture_body_verified"] = False
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--serial", required=True)
    parser.add_argument("--profile", choices=("phone", "tv"), required=True)
    parser.add_argument("--stats", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = {"profile": args.profile, "tested_unix": time.time(),
              "private_source_used": False, "remote_service_contacted": False,
              "udp_isolation_proven": False, "harness_sha256": script_hashes(),
              "status": "unqualified_do_not_launch_app", "emulator_tcp_proxy_routing_qualified": False,
              "readiness_budget_seconds": 60, "probe_stdin_hold_seconds": 2, "attempts": []}
    try:
        device = Device(args.serial, args.profile)
        origin = time.monotonic()
        deadline = origin+60
        initial = json.loads(args.stats.read_text())
        netd, netd_command = probe_command(device, ["getprop", "init.svc.netd"], 3)
        result["network_process_state"] = netd.strip() if netd.strip() in ("running", "stopped", "restarting") else "unknown"
        result["network_property_command"] = netd_command
        # boot_completed is not proof that the guest route is ready. Allow
        # bounded local retries, retaining only route/interface availability
        # and fixed stderr categories, never full network output or URLs.
        for number in range(1, 31):
            remaining = deadline-time.monotonic()
            if remaining < 3:
                break
            route, route_command = probe_command(device, ["ip", "route", "get", "10.0.2.2"], min(3, remaining))
            interface = re.search(r"\bdev ([A-Za-z0-9_.-]{1,24})\b", route)
            attempt = {"number": number, "elapsed_seconds": round(time.monotonic()-origin, 3),
                "route_command": route_command, "route_interface": interface.group(1) if interface else None,
                "route_observed": route_command["returncode"] == 0 and interface is not None}
            before = json.loads(args.stats.read_text())
            # Keep BOTH netcat inputs alive. Immediate EOF can make the
            # guest close before a CONNECT or its HTTP response completes.
            response, command = probe_command(device, ["sh", "-c",
                "(printf 'GET /player_api.php HTTP/1.1\\r\\nHost: localhost\\r\\nConnection: close\\r\\n\\r\\n'; sleep 2) | toybox nc -w 5 10.0.2.2 18472"],
                min(10, max(.1, deadline-time.monotonic())))
            after = json.loads(args.stats.read_text())
            attempt.update(http_proof(response), local_command=command,
                local_fixture_proxy_count_delta=after["allowed_fixture_connections"]-before["allowed_fixture_connections"],
                documentation_address_denied_delta=0)
            if (attempt["local_fixture_http_200"] and attempt["local_fixture_body_verified"]
                    and attempt["local_fixture_proxy_count_delta"] > 0 and deadline-time.monotonic() > 2):
                before = after
                _, command = probe_command(device, ["sh", "-c",
                    "(sleep 2) | toybox nc -w 3 192.0.2.1 443"], min(8, deadline-time.monotonic()))
                # The only non-loopback target is TEST-NET-1, and its
                # refusal must be observed at the local proxy, not inferred
                # from netcat's exit code or a missing TCP response.
                after = json.loads(args.stats.read_text())
                attempt.update(documentation_command=command,
                    documentation_address_denied_delta=after["denied_documentation_probes"]-before["denied_documentation_probes"])
            result["attempts"].append(attempt)
            result.update({k: attempt[k] for k in ("local_response_bytes", "local_response_status_line",
                "local_fixture_http_200", "local_fixture_body_verified", "local_fixture_proxy_count_delta",
                "documentation_address_denied_delta")})
            if (attempt["local_fixture_http_200"] and attempt["local_fixture_body_verified"]
                    and attempt["local_fixture_proxy_count_delta"] > 0 and attempt["documentation_address_denied_delta"] > 0):
                result.update(status="pass_tcp_only", emulator_tcp_proxy_routing_qualified=True)
                break
            time.sleep(min(2, max(0, deadline-time.monotonic())))
        final = json.loads(args.stats.read_text())
        result["readiness_elapsed_seconds"] = round(time.monotonic()-origin, 3)
        result["total_local_fixture_connections_observed"] = final["allowed_fixture_connections"]-initial["allowed_fixture_connections"]
        result["total_documentation_refusals_observed"] = final["denied_documentation_probes"]-initial["denied_documentation_probes"]
    except QAError as error:
        result.update(status="unqualified_do_not_launch_app", failure=str(error))
    except Exception as error:
        result.update(status="unqualified_do_not_launch_app", failure=type(error).__name__)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    write_json(args.out, result)
    print(json.dumps({key: value for key, value in result.items() if key != "harness_sha256"}))
    raise SystemExit(0 if result["status"] == "pass_tcp_only" else 1)


if __name__ == "__main__":
    main()
