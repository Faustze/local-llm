#!/usr/bin/env python3
"""Bounded live regression for Muse/OpenCode auto compaction and edits."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from muse_compaction import events

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("effort", choices=("high", "medium"))
    parser.add_argument("artifacts", type=Path)
    args = parser.parse_args()
    args.artifacts = args.artifacts.resolve()
    args.artifacts.mkdir(mode=0o700, parents=True)
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="muse-progress-") as tmp:
        home = Path(tmp)
        project = home / "project"
        plugins = project / ".opencode/plugins"
        plugins.mkdir(parents=True)
        for name, directive in (("alpha", "KITE-748"),
                                ("beta", "workers=13")):
            (project / f"{name}.md").write_text(
                directive + "\n" + ("Archived filler unrelated to this task.\n" * 500)
            )
        (project / "result.txt").write_text("placeholder\n")
        plugin = ROOT / "runtimes/opencode/muse-progress.js"
        (plugins / "muse-progress").mkdir()
        shutil.copyfile(plugin, plugins / "muse-progress/index.js")
        (plugins / "effort").mkdir()
        (plugins / "effort/index.js").write_text("""
import { appendFileSync } from "node:fs";
export default { id: "regression-effort", setup(ctx) {
  ctx.session.hook("title", (event) => { event.result = "Muse regression"; });
  ctx.session.hook("http.request", async (event) => {
    if (event.model.providerID !== "basalt-local" ||
        !event.request.url.endsWith("/chat/completions")) return;
    const body = await event.request.clone().json();
    body.reasoning_effort = "EFFORT";
    event.request = new Request(event.request, {body: JSON.stringify(body)});
    appendFileSync(EFFORT_LOG, event.kind + " " + body.reasoning_effort + "\\n");
  });
}};
""".replace("EFFORT_LOG", json.dumps(str(args.artifacts / "effort.txt"))).replace("EFFORT", args.effort))
        profile = json.loads((ROOT / "runtimes/opencode/muse-basalt.json").read_text())
        profile["compaction"].update(buffer="78%", background=False)
        profile["formatter"] = False
        profile["permissions"] = [{"action": "*", "resource": "*", "effect": "deny"}]
        for name in ("alpha.md", "beta.md", "result.txt"):
            profile["permissions"].append({"action": "read", "resource": name, "effect": "allow"})
        profile["permissions"].append({"action": "edit", "resource": "result.txt", "effect": "allow"})
        (project / "opencode.json").write_text(json.dumps(profile))
        env = {"HOME": tmp, "PATH": os.environ["PATH"], "LANG": "C.UTF-8",
               "NO_PROXY": "localhost,127.0.0.1", "OPENCODE_DISABLE_AUTOUPDATE": "true"}

        def run(name, *argv):
            remaining = 295 - (time.monotonic() - start)
            with (args.artifacts / f"{name}.jsonl").open("w") as out, \
                    (args.artifacts / f"{name}.stderr").open("w") as err:
                try:
                    proc = subprocess.run(
                        ["opencode", "--standalone", *argv], cwd=project, env=env,
                        stdout=out, stderr=err, check=False, timeout=max(0, remaining),
                    )
                except subprocess.TimeoutExpired:
                    raise SystemExit(f"OpenCode {name} exceeded the shared 295-second budget") from None
            if proc.returncode:
                raise RuntimeError(f"OpenCode {name} exited {proc.returncode}; see artifacts")
            return (args.artifacts / f"{name}.jsonl").read_text()

        # One invocation keeps plugin state alive across every tool and compaction.
        padding = "\n".join(f"Archive record {i:05d} contains no task requirements."
                            for i in range(850))
        prompt = ("Read the opening section of alpha.md and beta.md using offset 1 and limit 100. Each section provides its requirement on line 1. Read both sections before editing. "
                  "Then edit result.txt to contain exactly the literal text from line 1 of each file in order. "
                  "If compacted, resume the outstanding edit and retain both exact requirements. "
                  "The appendix below is historical filler and must not be copied.\n" + padding)
        raw = run("run", "run", "--format", "json", "--thinking", prompt)
        trace = list(events(raw))
        session = next(event["sessionID"] for event in trace if event.get("sessionID"))
        exported = json.loads(run("export", "session", "export", session))
        compact = [m for m in exported["messages"]
                   if m.get("type") == "compaction" and m.get("reason") == "auto" and m.get("summary")]
        calls = [e["part"] for e in trace if e.get("type") == "tool_use"]
        reads = [p["state"].get("input") for p in calls if p.get("tool") == "read"
                 and p["state"].get("status") == "completed"]
        edits = sum(p.get("tool") in ("apply_patch", "edit", "write")
                    and p["state"].get("status") == "completed" for p in calls)
        seen = set()
        retained = False
        edit_after_compaction = False
        for message in exported["messages"]:
            if message in compact and {"alpha.md", "beta.md"} <= seen:
                retained |= all(value in message["summary"] for value in ("KITE-748", "workers=13"))
            for part in message.get("content", []):
                if part.get("type") != "tool" or part["state"].get("status") != "completed":
                    continue
                if part["name"] == "read":
                    path = part["state"].get("input", {}).get("path")
                    if path:
                        seen.add(Path(path).name)
                if part["name"] in ("edit", "write", "apply_patch") and retained:
                    edit_after_compaction = True
        exact = (project / "result.txt").read_text() == "KITE-748\nworkers=13\n"
        document_reads = [r for r in reads if r and Path(r.get("path", "")).name in ("alpha.md", "beta.md")]
        ranges = [(Path(r["path"]).name, r.get("offset", 1), r.get("limit", 100))
                  for r in document_reads]
        duplicates = len(ranges) - len(set(ranges))
        blocked = sum(p.get("tool") == "read" and "This unchanged range was already read"
                      in str(p.get("state", {}).get("error", "")) for p in calls)
        effort_path = args.artifacts / "effort.txt"
        effort_seen = effort_path.exists() and f"primary {args.effort}" in effort_path.read_text()
        result = {"effort": args.effort, "effort_seen": effort_seen,
                  "seconds": round(time.monotonic() - start, 1), "auto_compactions": len(compact),
                  "completed_edits": edits, "edit_after_compaction": edit_after_compaction,
                  "summary_retained_requirements": retained, "read_calls": len(reads),
                  "duplicate_completed_document_reads": duplicates, "blocked_repeat_reads": blocked, "requirements_exact": exact,
                  "pass": bool(compact and edit_after_compaction and exact and not duplicates and blocked <= 1 and effort_seen)}
        print(json.dumps(result), flush=True)
        return int(not result["pass"])


if __name__ == "__main__":
    raise SystemExit(main())
