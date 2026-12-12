#!/usr/bin/env python3
"""Check emulator TCP proxy routing before app launch. No provider/service probe."""

import argparse
import json
import re
import time
from pathlib import Path

from playback_benchmark import Device, QAError, script_hashes
from witness_server import write_json


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--serial", required=True)
    parser.add_argument("--profile", choices=("phone", "tv"), required=True)
    parser.add_argument("--stats", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = {"profile": args.profile, "tested_unix": time.time(),
              "private_source_used": False, "remote_service_contacted": False,
              "udp_isolation_proven": False, "harness_sha256": script_hashes()}
    try:
        device = Device(args.serial, args.profile)
        before = json.loads(args.stats.read_text())
        # Toybox nc can close its TCP write side as soon as stdin reaches
        # EOF. Keep this bounded input pipe alive long enough to read the
        # response instead of probing only that a connection was accepted.
        response = device.shell("sh", "-c",
            "(printf 'GET /player_api.php HTTP/1.1\\r\\nHost: localhost\\r\\nConnection: close\\r\\n\\r\\n'; sleep 2) | toybox nc -w 5 10.0.2.2 18472",
            timeout=30, check=False)
        after = json.loads(args.stats.read_text())
        first = response.splitlines()[0] if response else ""
        status = re.fullmatch(r"HTTP/(1\.[01]) ([0-9]{3})(?: .*)?", first)
        result["local_response_bytes"] = len(response.encode())
        result["local_response_status_line"] = "HTTP/"+status.group(1)+" "+status.group(2) if status else None
        result["local_fixture_http_200"] = status is not None and status.group(2) == "200"
        try:
            body = json.loads(response.partition("\r\n\r\n")[2])
            result["local_fixture_body_verified"] = (body.get("user_info", {}).get("auth") == 1
                and body.get("user_info", {}).get("max_connections") == "1")
        except ValueError:
            result["local_fixture_body_verified"] = False
        result["probe_stdin_hold_seconds"] = 2
        result["local_fixture_proxy_count_delta"] = after["allowed_fixture_connections"]-before["allowed_fixture_connections"]
        # TEST-NET-1 is a documentation-only address, not a real service.
        # A successful guard refuses this CONNECT locally before any dial.
        before = after
        device.shell("sh", "-c", "toybox nc -w 3 192.0.2.1 443 </dev/null", timeout=15, check=False)
        after = json.loads(args.stats.read_text())
        result["documentation_address_denied_delta"] = after["denied_documentation_probes"]-before["denied_documentation_probes"]
        result["emulator_tcp_proxy_routing_qualified"] = (
            result["local_fixture_http_200"] and result["local_fixture_body_verified"]
            and result["local_fixture_proxy_count_delta"] > 0 and result["documentation_address_denied_delta"] > 0)
        result["status"] = "pass_tcp_only" if result["emulator_tcp_proxy_routing_qualified"] else "unqualified_do_not_launch_app"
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
