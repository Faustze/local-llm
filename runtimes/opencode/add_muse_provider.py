#!/usr/bin/env python3
"""Add the accepted Muse provider and preserve the existing OpenCode config."""
import argparse
import json
import os
from pathlib import Path
import subprocess

from patch_opencode_compaction_config import (
    default_path, load_and_validate, validate_structure, write_new_file,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", type=Path, default=default_path())
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    path = args.path
    original, config = load_and_validate(path, "OpenCode config")
    _, source = load_and_validate(Path(__file__).with_name("muse-basalt.json"), "Muse profile")
    provider = source["providers"]["basalt-local"]
    providers = config.setdefault("providers", {})
    if "basalt-local" in providers:
        if providers["basalt-local"] != provider:
            parser.error("basalt-local already exists with different settings")
        print("Muse provider already present")
        return
    providers["basalt-local"] = provider
    validate_structure(config)
    if args.dry_run:
        print("Would add basalt-local provider")
        return

    tmp = write_new_file(path.parent, ".muse-config-", (json.dumps(config, indent=2) + "\n").encode())
    try:
        env = dict(os.environ, OPENCODE_CONFIG=str(tmp))
        subprocess.run(["opencode", "--standalone", "debug", "config"], env=env,
                       cwd="/", stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=30, check=True)
        current, _ = load_and_validate(path, "OpenCode config")
        if current != original:
            parser.error("OpenCode config changed while validating")
        backup = write_new_file(path.parent, path.name + ".bak-muse-", original)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    print(f"Muse provider added. Backup {backup}")


if __name__ == "__main__":
    main()
