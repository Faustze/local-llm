import assert from "node:assert/strict";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import plugin from "../runtimes/opencode/muse-progress.js";

test("limits long reads and suppresses completed duplicates until the file changes", () => {
  const directory = mkdtempSync(join(tmpdir(), "muse-progress-test-"));
  try {
    const hooks = {};
    const domain = { hook: (name, handler) => { hooks[name] = handler; } };
    plugin.setup({ location: { directory }, tool: domain, session: domain });
    const context = { sessionID: "one", model: { providerID: "basalt-local" }, system: [] };
    hooks.context(context);
    const path = join(directory, "doc.md");
    writeFileSync(path, "a\n".repeat(6000));
    const read = (id, sessionID = "one") => ({
      tool: "read", id, sessionID, input: { path: "doc.md", offset: 1 },
    });
    const first = read("first");
    hooks["execute.before"](first);
    assert.equal(first.input.limit, 100);
    hooks["execute.after"]({ ...first, status: "completed" });
    assert.throws(() => hooks["execute.before"](read("second")), /already read/);
    const other = read("other", "two");
    hooks["execute.before"](other);
    assert.equal(other.input.limit, undefined);
    const different = read("different");
    different.input.offset = 101;
    hooks["execute.before"](different);
    writeFileSync(path, "b\n".repeat(6001));
    hooks["execute.before"](read("changed"));
    const compact = { ...context, system: [] };
    hooks.compaction(compact);
    assert.match(compact.system[0].text, /one concrete next action/);
  } finally {
    rmSync(directory, { recursive: true });
  }
});
