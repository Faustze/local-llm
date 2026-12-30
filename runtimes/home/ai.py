#!/usr/bin/env python3
"""HOME inference lifecycle. Both profiles use the user systemd manager."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[2]
UNITS = {"muse": "local-llm-muse.service", "qwen": "strata-inference.service"}
PORTS = {"muse": 18086, "qwen": 8080}
MODELS = {"muse": "Muse-Glimmer-1.5-30B-STQ-2.00bpw-Attn2.50",
          "qwen": "qwen4-35b-a3b-ud-iq4_xs"}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


HTTP = build_opener(ProxyHandler({}), NoRedirect())
CI_LOCK = Path("/run/lock/kvm-simple-s2-6.lock")


def systemctl(*args, capture=False):
    return subprocess.run(["systemctl", "--user", *args], check=True, text=True,
                          stdout=subprocess.PIPE if capture else None,
                          stderr=subprocess.PIPE if capture else None, timeout=125).stdout


def state(profile):
    return systemctl("show", UNITS[profile], "-p", "ActiveState", "--value", capture=True).strip()


def api(profile, route):
    headers = {}
    if profile == "qwen":
        config = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "opencode/opencode.json"
        key = json.loads(config.read_text())["providers"]["strata"]["settings"]["apiKey"]
        if not isinstance(key, str) or key.startswith("{"):
            raise RuntimeError("Strata API credentials unavailable")
        headers["Authorization"] = "Bearer " + key
    request = Request(f"http://127.0.0.1:{PORTS[profile]}/{route}", headers=headers)
    with HTTP.open(request, timeout=3) as response:
        return json.load(response)


def ready(profile):
    try:
        return any(model["id"] == MODELS[profile] and
                   model.get("status", {}).get("value") == "loaded"
                   for model in api(profile, "v1/models")["data"])
    except (OSError, ValueError, KeyError, TypeError):
        return False


def idle(profile):
    try:
        live = api(profile, "metrics")["live"]
        if live["state"] != "idle" or live["queued"] != 0:
            return False
        if profile == "muse":
            return live["slots"]["active"] == 0
        if any(live.get(field, 0) != 0 for field in ("running", "waiting", "admitting")):
            return False
        slots = api(profile, "slots")
        return bool(slots) and all(slot["is_processing"] is False for slot in slots)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def runtime_dir():
    return Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))


def benchmark_lock():
    return runtime_dir() / "local-llm-benchmark.lock"


def print_status():
    sockets = listeners().splitlines()
    for profile in UNITS:
        current = state(profile)
        listening = any(line.split()[3].rsplit(":", 1)[-1] == str(PORTS[profile])
                        for line in sockets)
        owner = "managed" if current == "active" else "unmanaged" if listening else "none"
        print(f"{profile} {current} owner={owner} api_ready={listening and ready(profile)}")
    for name, port in (("llama.cpp", 18085), ("NInfer", 18087)):
        if any(line.split()[3].rsplit(":", 1)[-1] == str(port)
               for line in sockets):
            try:
                with HTTP.open(f"http://127.0.0.1:{port}/v1/models", timeout=2) as reply:
                    available = bool(json.load(reply)["data"])
            except (OSError, ValueError, KeyError, TypeError):
                available = False
            print(f"{name} owner=unmanaged api_ready={available}")

    commands = subprocess.check_output(["ps", "-eo", "pid=,stat=,comm="], text=True, timeout=4)
    for line in commands.splitlines():
        pid, status, name = line.split(maxsplit=2)
        if name in {"basalt", "llama-server", "ninfer-serve", "strata"} and "Z" not in status:
            print(f"inference_process {name} pid={pid}")
    try:
        gpu = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu",
             "--format=csv,noheader"], text=True, timeout=4,
        )
        for line in gpu.splitlines():
            print("GPU", line)
    except (OSError, subprocess.SubprocessError):
        print("GPU unavailable")
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith(("MemTotal:", "MemAvailable:", "SwapTotal:", "SwapFree:")):
            print(line)
    with benchmark_lock().open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            print("benchmark_lock free")
        except BlockingIOError:
            print("benchmark_lock held")
    legacy = subprocess.run(["pgrep", "-f", "^python3 .*benchmarks/muse_coding.py "],
                            stdout=subprocess.DEVNULL, check=False, timeout=4)
    print(f"coding_benchmark {'active' if legacy.returncode == 0 else 'idle'}")


def listeners():
    return subprocess.check_output(["ss", "-H", "-ltnp"], text=True, timeout=4)


def guard():
    try:
        lock = CI_LOCK.stat()
    except FileNotFoundError:
        pass
    else:
        identity = (os.major(lock.st_dev), os.minor(lock.st_dev), lock.st_ino)
        for line in Path("/proc/locks").read_text().splitlines():
            fields = line.split()
            if fields[1] == "->":
                continue
            major, minor, inode = fields[5].split(":")
            if (int(major, 16), int(minor, 16), int(inode)) == identity:
                raise RuntimeError("HOME CI holds its admission lock")
    for proc in Path("/proc").iterdir():
        if not proc.name.isdecimal():
            continue
        try:
            name = (proc / "comm").read_text().strip()
            if (name.startswith(("qemu-system", "Runner.Worker", "Firecracker"))
                    or name in {"ninfer-serve", "llama-server", "Runner.Worker"}):
                if "State:\tZ" not in (proc / "status").read_text():
                    raise RuntimeError(f"Active or unmanaged workload: {name}")
        except FileNotFoundError:
            continue
    sockets = listeners()
    for profile, port in PORTS.items():
        for line in sockets.splitlines():
            if line.split()[3].rsplit(":", 1)[-1] != str(port):
                continue
            pid = systemctl("show", UNITS[profile], "-p", "MainPID", "--value", capture=True).strip()
            if pid in ("", "0") or f"pid={pid}," not in line:
                raise RuntimeError(f"Unmanaged listener for {profile}")


def stop(profile):
    if not idle(profile):
        raise RuntimeError(f"{profile}: active work or idle state unavailable")
    systemctl("stop", UNITS[profile])
    if state(profile) != "inactive":
        raise RuntimeError(f"{profile}: stop not confirmed")


def start(profile):
    if profile == "muse":
        subprocess.run(["systemd-run", "--user", "--collect", "--unit", UNITS[profile],
                        str(ROOT / "runtimes/basalt/muse.sh")], check=True, timeout=15)
    else:
        systemctl("start", "--no-block", UNITS[profile])
    for _ in range(120):
        if state(profile) == "active" and ready(profile):
            return
        if state(profile) in ("failed", "inactive"):
            break
        time.sleep(1)
    raise RuntimeError(f"{profile}: readiness not confirmed")


def main(command, args):
    if command == "models":
        for profile, model in MODELS.items():
            print(f"{profile}\t{model}")
        return
    if command == "status":
        print_status()
        return
    if command == "logs":
        if args not in (["muse"], ["qwen"]):
            raise RuntimeError("Usage: ai-logs muse|qwen")
        subprocess.run(["journalctl", "--user", "-u", UNITS[args[0]], "-n", "50",
                        "--no-pager"], check=True)
        return

    lock = runtime_dir() / "local-llm-home.lock"
    with lock.open("a") as handle, benchmark_lock().open("a") as bench:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(bench, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if command == "bench":
            if args != ["--tools"] or not ready("muse") or not idle("muse"):
                raise RuntimeError("Usage: ai-bench --tools (requires idle Muse)")
            guard()
            subprocess.run([sys.executable, str(ROOT / "benchmarks/muse_api.py"), "--url",
                            "http://127.0.0.1:18086/v1", "--model", MODELS["muse"],
                            "--tools"], check=True)
            return
        active = []
        for profile in UNITS:
            current = state(profile)
            if current == "active":
                active.append(profile)
            elif current not in ("inactive", "failed"):
                raise RuntimeError(f"{profile}: unit in transition")
        if len(active) > 1:
            raise RuntimeError("Both profiles are active")
        if command in active and ready(command):
            print(f"{command}: already ready")
            return
        guard()
        previous = active[0] if active else None
        if previous:
            stop(previous)
        if command == "stop":
            return
        try:
            guard()
            start(command)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            # A failed readiness probe does not give permission to interrupt generation.
            if state(command) == "active" and idle(command):
                stop(command)
            if previous and state(command) in ("inactive", "failed"):
                guard()
                start(previous)
            raise
        print(f"{command}: ready")


if __name__ == "__main__":
    command = Path(sys.argv[0]).name.removeprefix("ai-")
    try:
        if command not in (*UNITS, "status", "models", "stop", "logs", "bench"):
            raise RuntimeError("Invoke via an installed ai-* command")
        if len(sys.argv) > 1 and command not in ("logs", "bench"):
            raise RuntimeError("This command takes no arguments")
        main(command, sys.argv[1:])
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"ai-{command}: {exc}", file=sys.stderr)
        sys.exit(1)
