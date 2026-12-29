import { statSync } from "node:fs";
import { resolve } from "node:path";

const instruction = "Read long documents by relevant line ranges (offset and limit). " +
  "After compaction continue from the recorded next action. Reuse facts from completed reads. " +
  "Once requirements are known, edit and verify before doing more discovery.";

export default {
  id: "muse-progress",
  setup(ctx) {
    const sessions = new Map();
    const isMuse = (event) => event.model.providerID === "basalt-local";
    ctx.session.hook("context", (event) => {
      if (!isMuse(event)) { sessions.delete(event.sessionID); return; }
      if (!sessions.has(event.sessionID)) sessions.set(event.sessionID, new Map());
      event.system.push({ type: "text", text: instruction });
    });
    ctx.session.hook("compaction", (event) => {
      if (!isMuse(event)) return;
      event.system.push({ type: "text", text: instruction +
        " Preserve exact requirements, completed work, facts and ranges already read, " +
        "verification status, and exactly one concrete next action in Next Move." });
    });
    const read = (event) => {
      const reads = sessions.get(event.sessionID);
      if (!reads || event.tool !== "read" || typeof event.input?.path !== "string") return;
      const input = event.input;
      if (input.path.startsWith("skill:")) return;
      let file;
      try { file = statSync(resolve(ctx.location.directory, input.path), { bigint: true }); } catch { return; }
      if (!file.isFile()) return;
      return { reads, file, input };
    };
    const identity = ({ file, input }) => [
      file.dev, file.ino, file.size, file.mtimeNs, file.ctimeNs,
      input.offset ?? 1, input.limit,
    ].join(":");
    const pending = new Map();
    ctx.tool.hook("execute.before", (event) => {
      const entry = read(event);
      if (!entry) return;
      const { file, input, reads } = entry;
      if (file.size > 8192n) input.limit = Math.min(input.limit ?? 100, 100);
      const key = identity(entry);
      if (reads.has(key)) {
        throw new Error("This unchanged range was already read. Use its recorded facts, " +
          "request a different relevant range, or carry out the next edit.");
      }
      pending.set(event.id, key);
    });
    ctx.tool.hook("execute.after", (event) => {
      const key = pending.get(event.id);
      pending.delete(event.id);
      if (key === undefined || event.status !== "completed") return;
      const entry = read(event);
      if (entry && identity(entry) === key) entry.reads.set(key, true);
    });
  },
};
