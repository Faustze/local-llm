#!/usr/bin/env python3
"""Install or disable the reviewed Muse plugin in an OpenCode configuration."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess

from patch_opencode_compaction_config import (
    check_regular_file, default_path, load_and_validate, validate_structure, write_new_file,
)

REVISION = "585cdf2ac9572a81ab7c299f07326fdc343a8ac7"
DIGEST = "3a3322e7e651a520bcfeb2a82cafec8ebc734bcf38a5e48c0da911d5d03c97af"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("enable", "disable"))
    parser.add_argument("--path", type=Path, default=default_path())
    args = parser.parse_args()
    path = args.path.absolute()
    original, config = load_and_validate(path, "OpenCode config")
    package = path.parent / "local-llm" / "muse-progress"
    entry = str(package)
    plugins = config.get("plugins", [])
    if not isinstance(plugins, list):
        parser.error("OpenCode plugins must be an array")

    if args.action == "enable":
        provider = config.get("providers", {}).get("basalt-local", {})
        if provider.get("settings", {}).get("baseURL") != "http://127.0.0.1:18086/v1":
            parser.error("basalt-local must point to the expected loopback endpoint")
        source = subprocess.check_output(
            ["git", "show", f"{REVISION}:runtimes/opencode/muse-progress.js"],
            cwd=Path(__file__).resolve().parents[2],
        )
        if hashlib.sha256(source).hexdigest() != DIGEST:
            parser.error("plugin digest mismatch")
        package.mkdir(mode=0o700, parents=True, exist_ok=True)
        installed = package / "index.js"
        check_regular_file(installed, "Muse plugin", must_exist=False)
        if installed.exists():
            if installed.read_bytes() != source:
                parser.error("installed Muse plugin differs from the reviewed revision")
        else:
            tmp_plugin = write_new_file(package, ".muse-plugin-", source)
            try:
                os.link(tmp_plugin, installed)
            finally:
                tmp_plugin.unlink()
        if entry in plugins:
            print("Muse plugin already enabled")
            return
        config["plugins"] = [*plugins, entry]
    else:
        if entry not in plugins:
            print("Muse plugin already disabled")
            return
        config["plugins"] = [plugin for plugin in plugins if plugin != entry]

    validate_structure(config)
    tmp = write_new_file(path.parent, ".muse-progress-config-", (json.dumps(config, indent=2) + "\n").encode())
    try:
        subprocess.run(
            ["opencode", "--standalone", "debug", "config"], cwd="/",
            env={**os.environ, "OPENCODE_CONFIG": str(tmp)},
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30, check=True,
        )
        current, _ = load_and_validate(path, "OpenCode config")
        if current != original:
            parser.error("OpenCode config changed during validation")
        backup = write_new_file(path.parent, path.name + ".bak-muse-progress-", original)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    print(f"Muse plugin {args.action}d. Backup {backup}")


if __name__ == "__main__":
    main()
