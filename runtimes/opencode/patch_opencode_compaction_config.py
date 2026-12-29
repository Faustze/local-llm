#!/usr/bin/env python3
"""Minimal OpenCode compaction hotfix for another workstation (e.g. WORK).

Usage:
  python3 patch_opencode_compaction_config.py --dry-run
  python3 patch_opencode_compaction_config.py
  python3 patch_opencode_compaction_config.py --restore BACKUP_PATH

Only changes compaction.buffer and known model limit.output values.
Makes a timestamped 0600 backup and never prints credentials.
"""
import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path

OUTPUT_CAPS = {
    "qwen4-35b-a3b-ud-iq4_xs": 8192,
    "qwen4-35b-a3b-compact": 8192,
    "strata": 4096,
    "inkling-2-mini-sq-10": 8192,
    "ornith-1.5-9b": 8192,
}
NEW_BUFFER = "48%"


def default_path() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "opencode" / "opencode.json"


def snapshot(d: dict) -> dict:
    out = {"compaction.buffer": (d.get("compaction") or {}).get("buffer")}
    for pid, provider in (d.get("providers") or {}).items():
        if not isinstance(provider, dict):
            continue
        for mid, model in (provider.get("models") or {}).items():
            if mid in OUTPUT_CAPS and isinstance(model, dict):
                out[f"{pid}/{mid}.output"] = (model.get("limit") or {}).get("output")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", type=Path, default=default_path())
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--restore", type=Path, metavar="BACKUP_PATH")
    args = ap.parse_args()
    path = args.path

    if args.restore:
        if not args.restore.is_file():
            print(f"restore failed: backup not found: {args.restore}", file=sys.stderr)
            return 2
        try:
            json.loads(args.restore.read_text())
        except Exception as exc:
            print(f"restore failed: backup is not valid JSON: {exc}", file=sys.stderr)
            return 2
        shutil.copy2(args.restore, path)
        os.chmod(path, 0o600)
        print(f"restored {path} from {args.restore}; mode 0600")
        return 0

    if not path.is_file():
        print(f"config not found: {path}", file=sys.stderr)
        return 2
    try:
        d = json.loads(path.read_text())
    except Exception as exc:
        print(f"refusing to edit invalid JSON: {exc}", file=sys.stderr)
        return 2

    before = snapshot(d)
    d.setdefault("compaction", {})["buffer"] = NEW_BUFFER
    found = set()
    for provider in (d.get("providers") or {}).values():
        if not isinstance(provider, dict):
            continue
        for mid, model in (provider.get("models") or {}).items():
            if mid in OUTPUT_CAPS and isinstance(model, dict):
                model.setdefault("limit", {})["output"] = OUTPUT_CAPS[mid]
                found.add(mid)
    after = snapshot(d)
    changed = {k: (before.get(k), after.get(k)) for k in after if before.get(k) != after.get(k)}
    missing = sorted(set(OUTPUT_CAPS) - found)

    print(f"path: {path}")
    print("changes:")
    if not changed:
        print("  none (already patched)")
    for key, (old, new) in changed.items():
        print(f"  {key}: {old} -> {new}")
    if missing:
        print("known models not present (skipped): " + ", ".join(missing))
    if args.dry_run:
        print("dry-run: no files written")
        return 0
    if not changed:
        return 0

    backup = path.with_name(path.name + ".bak-compaction-fix-" + time.strftime("%Y%m%d-%H%M%S"))
    shutil.copy2(path, backup)
    os.chmod(backup, 0o600)
    tmp = path.with_name(path.name + ".tmp-compaction-fix")
    tmp.write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    print(f"backup: {backup}")
    print("applied; config mode 0600")
    print(f"rollback: python3 {Path(__file__).name} --path {path} --restore {backup}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
