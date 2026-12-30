#!/usr/bin/env python3
"""Run Muse code against independent, read-only tests inside a networkless sandbox."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from urllib.request import ProxyHandler, build_opener

from muse_api import NoRedirect, measure, unique_keys


COMMANDS = {
    "go": ["/usr/local/go/bin/go", "test", "-race", "-count=3", "./..."],
    "python": ["/usr/bin/python3", "-B", "-m", "unittest", "verify_fixture.py"],
    "typescript": [
        "/bin/sh", "-ec",
        "/usr/bin/node /typescript/bin/tsc --strict --target ES2022 --module commonjs "
        "--outDir /tmp/out ./*.ts && /usr/bin/timeout 15s /usr/bin/node --unhandled-rejections=strict /tmp/out/verify_fixture.js",
    ],
}
TEST_NAMES = {
    "go": "verify_fixture_test.go", "python": "verify_fixture.py", "typescript": "verify_fixture.ts",
}


def sandbox(case, sources, typescript_dir):
    language = case["language"]
    with tempfile.TemporaryDirectory(prefix="muse-coding-") as directory:
        root = Path(directory)
        test_name = TEST_NAMES[language]
        test = root / test_name
        test.write_text(case["test"])
        digest = hashlib.sha256(test.read_bytes()).digest()
        for filename, source in sources.items():
            (root / filename).write_text(source)
        if language == "go":
            (root / "go.mod").write_text("module task\n\ngo 1.22\n")

        cmd = [
            "bwrap", "--unshare-all", "--die-with-parent", "--cap-drop", "ALL",
            "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin",
            "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
            "--proc", "/proc", "--dev", "/dev", "--size", str(768 * 1024**2),
            "--tmpfs", "/tmp", "--ro-bind", str(root), "/work", "--chdir", "/work",
            "--clearenv", "--setenv", "PATH", "/usr/local/go/bin:/usr/bin:/bin",
            "--setenv", "HOME", "/tmp", "--setenv", "GOCACHE", "/tmp/go-cache",
            "--setenv", "GOPROXY", "off", "--setenv", "GOTOOLCHAIN", "local",
            "--setenv", "GOMAXPROCS", "4", "--setenv", "PYTHONDONTWRITEBYTECODE", "1",
        ]
        if language == "typescript":
            cmd += ["--ro-bind", str(typescript_dir), "/typescript"]
        started = time.monotonic()
        try:
            check = subprocess.run(
                [*cmd, "--", *COMMANDS[language]], timeout=120,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            exit_code = check.returncode
        except subprocess.TimeoutExpired:
            exit_code = None
        intact = hashlib.sha256(test.read_bytes()).digest() == digest
        return {
            "test_exit": exit_code, "test_timeout": exit_code is None,
            "test_unchanged": intact, "test_s": time.monotonic() - started,
            "solved": exit_code == 0 and intact,
        }


def source_mapping(answer, expected):
    try:
        sources = json.loads(answer.strip().removeprefix("```json").removesuffix("```"), object_pairs_hook=unique_keys)
    except ValueError:
        return None
    if (not isinstance(sources, dict) or sources.keys() != expected.keys()
            or not all(isinstance(value, str) for value in sources.values())):
        return None
    return sources


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--model", required=True)
    parser.add_argument("--cases", type=Path, default=Path(__file__).with_name("muse_coding_cases.json"))
    parser.add_argument("--case", action="append", help="Select fixture IDs")
    parser.add_argument("--typescript-dir", type=Path)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--stop-after-failures", type=int,
                        help="Stop an optional quality control once its upper bound is decisive")
    parser.add_argument("--resume-from", type=Path, help="Previous JSONL results, written to a different file")
    parser.add_argument("--pause-file", type=Path, help="Stop before the next case when this file exists")
    parser.add_argument("--artifacts", type=Path, help="Local directory for manual source review")
    args = parser.parse_args()
    if not shutil.which("bwrap") or not Path("/usr/local/go/bin/go").is_file():
        parser.error("bubblewrap and /usr/local/go/bin/go are required")
    if not 1 <= args.port <= 65535 or args.repeat < 1:
        parser.error("invalid port or repeat")
    if args.stop_after_failures is not None and args.stop_after_failures < 1:
        parser.error("stop-after-failures must be positive")
    cases = json.loads(args.cases.read_text())
    if args.case:
        by_id = {case["id"]: case for case in cases}
        if not set(args.case).issubset(by_id):
            parser.error("unknown fixture ID")
        cases = [by_id[case_id] for case_id in dict.fromkeys(args.case)]
    for case in cases:
        if not re.fullmatch(r"[a-z]+-[0-9]+", case["id"]):
            parser.error("invalid fixture ID")
        extension = {"go": "go", "python": "py", "typescript": "ts"}[case["language"]]
        for name in case["files"]:
            if not re.fullmatch(rf"(?!verify_fixture)[a-z][a-z0-9_]*\.{extension}", name):
                parser.error(f"unsupported fixture filename in {case['id']}")
    if any(case["language"] == "typescript" for case in cases):
        if not args.typescript_dir or not (args.typescript_dir / "bin/tsc").is_file():
            parser.error("--typescript-dir must point to a TypeScript package")
        args.typescript_dir = args.typescript_dir.resolve()
    opener = build_opener(ProxyHandler({}), NoRedirect())
    url = f"http://127.0.0.1:{args.port}/v1/chat/completions"
    if args.artifacts:
        args.artifacts.mkdir(mode=0o700, parents=True, exist_ok=False)
    completed = {}
    if args.resume_from:
        for line in args.resume_from.read_text().splitlines():
            row = json.loads(line)
            if row.get("error") is None:
                completed[row["attempt"], row["case"]] = row
    failures = observed_quality_failures = 0
    for attempt in range(1, args.repeat + 1):
        for case in cases:
            if args.pause_file and args.pause_file.exists():
                return 75
            previous = completed.get((attempt, case["id"]))
            if previous is not None:
                failures += not previous["solved"]
                observed_quality_failures += not previous["solved"]
                if observed_quality_failures == args.stop_after_failures:
                    return 1
                continue
            task = (
                case["task"] + "\nReturn only a JSON object mapping each original filename to its "
                "complete revised source code. Preserve the original filenames. "
                "Use only the standard library.\nOriginal sources:\n" + json.dumps(case["files"])
            )
            payload = {
                "model": args.model, "messages": [{"role": "user", "content": task}],
                "stream": True, "stream_options": {"include_usage": True},
                "temperature": 0, "max_tokens": 8192, "reasoning_effort": "high",
            }
            metrics, calls, answer = measure(opener, url, payload, None)
            del metrics["correct"]
            sources = source_mapping(answer, case["files"])
            accepted = sources is not None and not calls and metrics["finish_reason"] == "stop"
            if args.artifacts and sources is not None:
                (args.artifacts / f"{case['id']}-{attempt}.json").write_text(json.dumps(sources, indent=2))
            checks = sandbox(case, sources, args.typescript_dir) if accepted else {"solved": False}
            failures += not checks["solved"]
            print(json.dumps({
                "case": case["id"], "language": case["language"], "attempt": attempt,
                "source_mapping_valid": accepted, **metrics, **checks,
            }), flush=True)
            observed_quality_failures += not checks["solved"] and metrics["error"] is None
            if observed_quality_failures == args.stop_after_failures:
                return 1
    return int(failures > 0)


if __name__ == "__main__":
    raise SystemExit(main())
