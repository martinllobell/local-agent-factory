// Pi extension: keeps the file tools inside the repository, and the writes inside the task's files.
// run_task.py reverts stray writes anyway; this tells the model at once. Reads outside the repository are blocked so
// the hidden tests, which live next to it, can't be opened. It covers Pi's file tools only: it is not a sandbox, so
// don't give the coder a shell in this pipeline.
//   FACTORY_WRITE_ALLOW  JSON list of files or folders ("src/") the task may write, relative to the repository
//   FACTORY_READ_ROOTS   JSON list of extra folders it may read (skills)
import { realpathSync } from "node:fs";
import { homedir } from "node:os";
import * as path from "node:path";

const FILE_TOOLS = ["read", "grep", "find", "ls", "write", "edit"];

const list = (name: string): string[] => JSON.parse(process.env[name] ?? "[]");

// The real location of a path that may not exist yet: links are resolved on its deepest existing folder.
const real = (p: string): string => {
  try {
    return realpathSync(p);
  } catch {
    const parent = path.dirname(p);
    return parent === p ? p : path.join(real(parent), path.basename(p));
  }
};

// The path Pi will really open: it drops a leading "@", turns odd spaces into plain ones and expands "~".
const expand = (p: string): string => {
  const plain = p.replace(/^@/, "").replace(/[  -   　]/g, " ");
  return plain === "~" || plain.startsWith("~/") ? homedir() + plain.slice(1) : plain;
};

const within = (root: string, target: string): boolean => {
  const rel = path.relative(root, target);
  return rel === "" || (rel !== ".." && !rel.startsWith(`..${path.sep}`) && !path.isAbsolute(rel));
};

export default function (pi: any) {
  const root = real(process.cwd());
  const allow = list("FACTORY_WRITE_ALLOW");
  const readRoots = [root, ...list("FACTORY_READ_ROOTS").map(real)];

  pi.on("tool_call", async (event: any) => {
    if (!FILE_TOOLS.includes(event.toolName)) return undefined;
    const asked = String(event.input?.path ?? ".");
    const target = real(path.resolve(root, expand(asked)));
    const rel = path.relative(root, target);

    if (event.toolName === "write" || event.toolName === "edit") {
      const ok = within(root, target) && allow.some((a) => (a.endsWith("/") ? rel.startsWith(a) : rel === a));
      return ok ? undefined : { block: true, reason: `Blocked: this task may only write in: ${allow.join(", ")}.` };
    }
    if (!readRoots.some((r) => within(r, target)) || within(path.join(root, ".git"), target)) {
      return { block: true, reason: `Blocked: ${asked} is outside the files you may read.` };
    }
    return undefined;
  });
}
