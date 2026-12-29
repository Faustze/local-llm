#!/usr/bin/env python3
"""Stop a known local Muse server once its clients have stopped sending requests."""

import argparse
import json
import os
from pathlib import Path
import select
import signal
import subprocess
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


PROFILES = {
    "basalt": (18086, "metrics", {"serve.server", "--port", "18086"}),
    "ninfer": (18087, "v1/load", {"--model-id", "muse-glimmer-1.5", "--port", "18087"}),
    "llama": (18085, "slots", {"--alias", "muse-glimmer-1.5", "--port", "18085"}),
}


def idle(profile):
    opener = build_opener(ProxyHandler({}), NoRedirect())
    port, route, _ = PROFILES[profile]
    with opener.open(f"http://127.0.0.1:{port}/{route}", timeout=4) as response:
        data = json.load(response)
    if profile == "basalt":
        live = data["live"]
        return live["state"] == "idle" and live["slots"]["active"] == live["queued"] == 0
    if profile == "llama":
        return bool(data) and all(slot["is_processing"] is False for slot in data)
    requests = data["requests"]
    return requests["admitted"] == requests["running"] == requests["waiting"] == 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=PROFILES)
    parser.add_argument("pid", type=int, help="PID printed by the launch script")
    args = parser.parse_args()
    try:
        fd = os.pidfd_open(args.pid)
        try:
            proc = Path("/proc") / str(args.pid)
            argv = proc.joinpath("cmdline").read_bytes().decode().strip("\0").split("\0")
            port, _, markers = PROFILES[args.profile]
            listener = subprocess.check_output(
                ["ss", "-H", "-ltnp", f"sport = :{port}"], text=True, timeout=4,
            )
            if (proc.stat().st_uid != os.getuid() or not markers.issubset(argv)
                    or not any(f"127.0.0.1:{port}" in line and f"pid={args.pid}," in line
                               for line in listener.splitlines())):
                parser.exit(1, "PID does not match the listening local Muse profile\n")
            if not idle(args.profile):
                parser.exit(1, "Server is busy\n")
            signal.pidfd_send_signal(fd, signal.SIGTERM)
            poll = select.poll()
            poll.register(fd, select.POLLIN)
            if not poll.poll(20000):
                parser.exit(1, "Server is still stopping\n")
        finally:
            os.close(fd)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Could not confirm a safe stop ({type(exc).__name__})\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
