#!/usr/bin/env python3
"""Minimal OpenCode compaction hotfix for another workstation (e.g. WORK).

Usage:
  python3 patch_opencode_compaction_config.py --dry-run
  python3 patch_opencode_compaction_config.py
  python3 patch_opencode_compaction_config.py --restore BACKUP_PATH

Only changes compaction.buffer and limit.output for exact known
provider/model pairs. Validates JSON structure before writing or restoring.
Creates unique 0600 backup and temp files and never overwrites symlinks.
"""
import argparse
import json
import os
import stat
import sys
import tempfile
import time
from pathlib import Path

TARGET_CAPS = {
    ("strata", "qwen4-35b-a3b-ud-iq4_xs"): 8192,
    ("strata", "qwen4-35b-a3b-compact"): 8192,
    ("strata", "strata"): 4096,
    ("strata", "inkling-2-mini-sq-10"): 8192,
    ("ornith", "ornith-1.5-9b"): 8192,
}
NEW_BUFFER = "48%"


def default_path() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "opencode" / "opencode.json"


def _reject_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


def _reject_json_constant(token):
    raise ValueError(f"invalid JSON constant: {token}")


def validate_structure(doc) -> None:
    if not isinstance(doc, dict):
        raise ValueError("top-level JSON must be an object")

    if "provider" in doc and "providers" in doc:
        raise ValueError(
            "ambiguous provider configuration:"
            " both 'provider' and 'providers' are present"
        )
    if "provider" in doc:
        raise ValueError("unsupported top-level key 'provider'; use 'providers'")

    if "compaction" in doc:
        compaction = doc["compaction"]
        if not isinstance(compaction, dict):
            raise ValueError("compaction must be an object")
        if "buffer" in compaction and not isinstance(compaction["buffer"], str):
            raise ValueError("compaction.buffer must be a string")

    if "providers" in doc:
        providers = doc["providers"]
        if not isinstance(providers, dict):
            raise ValueError("providers must be an object")
        for provider_id, provider in providers.items():
            if not isinstance(provider, dict):
                raise ValueError(f"providers[{provider_id!r}] must be an object")
            if "models" not in provider:
                continue
            models = provider["models"]
            if not isinstance(models, dict):
                raise ValueError(
                    f"providers[{provider_id!r}].models must be an object"
                )
            for model_id, model in models.items():
                if not isinstance(model, dict):
                    raise ValueError(
                        "providers"
                        f"[{provider_id!r}].models[{model_id!r}] must be an object"
                    )
                if "limit" not in model:
                    continue
                limit = model["limit"]
                if not isinstance(limit, dict):
                    raise ValueError(
                        "providers"
                        f"[{provider_id!r}].models[{model_id!r}].limit"
                        " must be an object"
                    )
                for field in ("context", "input", "output"):
                    if field not in limit:
                        continue
                    value = limit[field]
                    if not isinstance(value, int) or isinstance(value, bool):
                        raise ValueError(
                            "providers"
                            f"[{provider_id!r}].models[{model_id!r}].limit"
                            f".{field} must be an integer"
                        )


def check_regular_file(path: Path, label: str, must_exist: bool = True) -> None:
    if path.is_symlink():
        raise ValueError(f"{label} is a symlink: {path}")
    try:
        st = path.lstat()
    except FileNotFoundError:
        if must_exist:
            raise ValueError(f"{label} not found: {path}") from None
        return
    if not stat.S_ISREG(st.st_mode):
        raise ValueError(f"{label} is not a regular file: {path}")


def write_new_file(directory: Path, prefix: str, data: bytes) -> Path:
    fd, raw_name = tempfile.mkstemp(dir=str(directory), prefix=prefix)
    name = Path(raw_name)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            fd = -1
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        if fd >= 0:
            os.close(fd)
        try:
            name.unlink()
        except OSError:
            pass
        raise
    return name


def snapshot(doc: dict) -> dict:
    compaction = doc.get("compaction")
    out = {
        "compaction.buffer": (
            compaction.get("buffer") if isinstance(compaction, dict) else None
        )
    }
    providers = doc.get("providers")
    if not isinstance(providers, dict):
        return out
    for provider_id, model_id in TARGET_CAPS:
        provider = providers.get(provider_id)
        if not isinstance(provider, dict):
            continue
        models = provider.get("models")
        if not isinstance(models, dict):
            continue
        model = models.get(model_id)
        if not isinstance(model, dict):
            continue
        limit = model.get("limit")
        if not isinstance(limit, dict):
            limit = {}
        out[f"{provider_id}/{model_id}.output"] = limit.get("output")
    return out


def load_and_validate(path: Path, label: str):
    check_regular_file(path, label)
    raw = path.read_bytes()
    doc = json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=_reject_duplicate_keys,
        parse_constant=_reject_json_constant,
    )
    validate_structure(doc)
    return raw, doc


def restore_config(path: Path, backup_path: Path) -> int:
    try:
        raw, _doc = load_and_validate(backup_path, "backup")
        check_regular_file(path, "config", must_exist=False)
        tmp = write_new_file(path.parent, path.name + ".tmp-compaction-fix-", raw)
    except (OSError, UnicodeDecodeError, ValueError, json.JSONDecodeError) as exc:
        print(f"restore failed: {exc}", file=sys.stderr)
        return 2

    try:
        os.replace(tmp, path)
    except OSError as exc:
        try:
            tmp.unlink()
        except OSError:
            pass
        print(f"restore failed: {exc}", file=sys.stderr)
        return 2

    os.chmod(path, 0o600)
    print(f"restored {path} from {backup_path}; mode 0600")
    return 0


def apply_config(path: Path, dry_run: bool) -> int:
    try:
        raw, doc = load_and_validate(path, "config")
    except (OSError, UnicodeDecodeError, ValueError, json.JSONDecodeError) as exc:
        print(f"refusing to edit invalid config: {exc}", file=sys.stderr)
        return 2

    before = snapshot(doc)
    doc.setdefault("compaction", {})["buffer"] = NEW_BUFFER
    providers = doc.get("providers")
    if not isinstance(providers, dict):
        providers = {}
    found = set()
    for (provider_id, model_id), cap in TARGET_CAPS.items():
        provider = providers.get(provider_id)
        if not isinstance(provider, dict):
            continue
        models = provider.get("models")
        if not isinstance(models, dict):
            continue
        model = models.get(model_id)
        if not isinstance(model, dict):
            continue
        limit = model.get("limit")
        if limit is None:
            limit = {}
            model["limit"] = limit
        limit["output"] = cap
        found.add((provider_id, model_id))

    validate_structure(doc)
    after = snapshot(doc)
    changed = {
        key: (before.get(key), after.get(key))
        for key in after
        if before.get(key) != after.get(key)
    }
    missing = [
        f"{provider_id}/{model_id}"
        for provider_id, model_id in TARGET_CAPS
        if (provider_id, model_id) not in found
    ]

    print(f"path: {path}")
    print("changes:")
    if not changed:
        print("  none (already patched)")
    for key, (old, new) in changed.items():
        print(f"  {key}: {old} -> {new}")
    if missing:
        print("known models not present (skipped): " + ", ".join(missing))
    if dry_run:
        print("dry-run: no files written")
        return 0
    if not changed:
        return 0

    new_bytes = (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    backup = None
    tmp = None
    try:
        backup_prefix = (
            path.name
            + ".bak-compaction-fix-"
            + time.strftime("%Y%m%d-%H%M%S")
            + "-"
        )
        backup = write_new_file(path.parent, backup_prefix, raw)
        tmp = write_new_file(path.parent, path.name + ".tmp-compaction-fix-", new_bytes)
        os.replace(tmp, path)
        tmp = None
    except OSError as exc:
        if tmp is not None:
            try:
                tmp.unlink()
            except OSError:
                pass
        if backup is not None:
            try:
                backup.unlink()
            except OSError:
                pass
        print(f"apply failed: {exc}", file=sys.stderr)
        return 2

    os.chmod(path, 0o600)
    print(f"backup: {backup}")
    print("applied; config mode 0600")
    print(
        f"rollback: python3 {Path(__file__).name} --path {path} --restore {backup}"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--path", type=Path, default=default_path())
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--restore", type=Path, metavar="BACKUP_PATH")
    args = parser.parse_args()

    if args.restore is not None:
        return restore_config(args.path, args.restore)
    return apply_config(args.path, args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
