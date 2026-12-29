#!/usr/bin/env python3
"""Check automatic compaction and resumed recall in a synthetic OpenCode project."""

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from muse_coding import sandbox


REQUIREMENTS = {
    "prefix": "KITE-748",
    "workers": 13,
    "ordering": "input",
    "cancellation": "drain-started",
    "timeout_ms": 275,
    "error_field": "job_error",
    "retries": 0,
}


def events(raw):
    for line in raw.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            yield event


def tool_metrics(observed):
    calls = [
        event["part"] for event in observed if event.get("type") == "tool_use"
        and event.get("part", {}).get("state", {}).get("status") in ("completed", "error")
    ]
    completed = [part for part in calls if part["state"]["status"] == "completed"]
    signatures = {(part.get("tool"), json.dumps(part["state"].get("input"), sort_keys=True))
                  for part in calls}
    return {
        "completed_tools": len(completed),
        "tool_names": [part.get("tool") for part in completed],
        "tool_errors": len(calls) - len(completed),
        "repeated_tool_calls": len(calls) - len(signatures),
        "reasoning_events": sum(event.get("type") == "reasoning" for event in observed),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("--artifacts", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--tool-smoke", action="store_true")
    mode.add_argument("--go-case", help="Run a Go fixture through OpenCode editing and resume")
    args = parser.parse_args()
    opencode = shutil.which("opencode")
    if not opencode:
        parser.error("opencode is required on PATH")
    args.artifacts.mkdir(mode=0o700, parents=True, exist_ok=False)
    profile = json.loads(args.profile.read_text())
    profile["permissions"] = [{"action": "*", "resource": "*", "effect": "deny"}]
    coding_case = None
    if args.go_case:
        fixtures = json.loads(Path(__file__).with_name("muse_coding_cases.json").read_text())
        coding_case = next((case for case in fixtures
                            if case["id"] == args.go_case and case["language"] == "go"), None)
        if coding_case is None:
            parser.error("unknown Go fixture")
        profile["permissions"].extend(
            {"action": action, "resource": name, "effect": "allow"}
            for name in coding_case["files"] for action in ("read", "edit")
        )
        profile["formatter"] = False
    if args.tool_smoke:
        profile["permissions"].extend([
            {"action": "read", "resource": name, "effect": "allow"}
            for name in ("start.txt", "requirements-417.txt")
        ])
    with tempfile.TemporaryDirectory(prefix="muse-opencode-") as directory:
        root = Path(directory)
        (root / "project").mkdir()
        (root / "project/opencode.json").write_text(json.dumps(profile))
        env = {
            "HOME": str(root), "PATH": os.environ["PATH"], "LANG": "C.UTF-8",
            "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost",
            "OPENCODE_DISABLE_AUTOUPDATE": "true",
        }

        def run(args_list, name):
            with (args.artifacts / f"{name}.stderr").open("w") as stderr:
                result = subprocess.run(
                    [opencode, "--standalone", *args_list], cwd=root / "project",
                    env=env, capture_output=False, stdout=subprocess.PIPE,
                    stderr=stderr, text=True, timeout=420,
                )
            (args.artifacts / f"{name}.jsonl").write_text(result.stdout)
            if result.returncode:
                raise RuntimeError(f"OpenCode {name} exited {result.returncode}")
            return result.stdout

        if coding_case:
            project = root / "project"
            (project / "go.mod").write_text("module task\n\ngo 1.22\n")
            for name, code in coding_case["files"].items():
                (project / name).write_text(code)

            raw = run(["run", "--format", "json", "--thinking", "--model", profile["model"],
                       "Edit files in this project using your tools. "
                       + coding_case["task"] + " The allowed source files are "
                       + ", ".join(coding_case["files"]) + "."], "development")
            session = next(
                (event["sessionID"] for event in events(raw) if event.get("sessionID")), None
            )
            if not session:
                raise RuntimeError("OpenCode returned no development session ID")
            review = run(["run", "--format", "json", "--thinking", "--session", session,
                          "Re-read your changes. Review cancellation, error and ordering behavior "
                          "against the original requirements. Fix any defect you find in the "
                          "allowed source files. Give a short summary of what you verified."], "review")
            sources = {name: (project / name).read_text() for name in coding_case["files"]}
            (args.artifacts / "sources.json").write_text(json.dumps(sources, indent=2))
            checks = sandbox(coding_case, sources, None)
            metrics = tool_metrics(list(events(raw + "\n" + review)))
            print(json.dumps({
                "case": coding_case["id"], "source_changed": sources != coding_case["files"],
                **metrics, **checks,
            }))
            return int(not checks["solved"] or sources == coding_case["files"])

        if args.tool_smoke:
            (root / "project/start.txt").write_text("The next file is requirements-417.txt.\n")
            (root / "project/requirements-417.txt").write_text("The answer is aurora-621.\n")
            trace = run(["run", "--format", "json", "--thinking", "--model", profile["model"],
                         "Use the read tool on start.txt, then read the file it identifies. "
                         "Reply with the answer from the second file only."], "tools")
            observed = list(events(trace))
            metrics = tool_metrics(observed)
            answer = "".join(e.get("part", {}).get("text", "") for e in observed
                             if e.get("type") == "text")
            result = {
                **metrics,
                "correct": metrics["tool_names"] == ["read", "read"] and "aurora-621" in answer,
            }
            print(json.dumps(result))
            return int(not result["correct"])

        first = run(["run", "--format", "json", "--model", profile["model"],
                     "Remember these project requirements through all later turns. "
                     "Reply only ACK. " + json.dumps(REQUIREMENTS)], "initial")
        session = next(
            (event.get("sessionID") for event in events(first) if event.get("sessionID")), None
        )
        if not session:
            raise RuntimeError("OpenCode returned no session ID")
        for turn in range(1, 8):
            notes = "\n".join(
                f"Appendix {turn}, record {item:04d}, retained for audit only."
                for item in range(500)
            )
            run(["run", "--format", "json", "--session", session,
                 notes + "\nThis appendix changes no requirements. Reply only ACK."],
                f"appendix-{turn}")
        final = run(["run", "--format", "json", "--session", session,
                     "Return only a JSON object with the seven original project requirements. "
                     "Use exactly the original keys and values."], "recall")
        export = run(["session", "export", session], "session")
        summary = json.loads(export)
        auto_parts = [
            entry for entry in summary.get("messages", [])
            if entry.get("type") == "compaction" and entry.get("reason") == "auto"
        ]
        answer = "".join(
            event.get("part", {}).get("text", "") for event in events(final)
            if event.get("type") == "text"
        )
        try:
            recalled = json.loads(answer.strip().removeprefix("```json").removesuffix("```"))
        except ValueError:
            recalled = None
        result = {
            "automatic_compaction_parts": len(auto_parts),
            "requirements_recalled": sum(
                isinstance(recalled, dict) and recalled.get(key) == value
                for key, value in REQUIREMENTS.items()
            ),
            "correct": bool(auto_parts) and recalled == REQUIREMENTS,
        }
        print(json.dumps(result))
        return int(not result["correct"])


if __name__ == "__main__":
    raise SystemExit(main())
