// Pi extension: one narrow tool, `check`, so the coder can verify its own work before it says DONE.
// The command is fixed by run_task.py (FACTORY_CHECK_ARGV, a JSON list): the model passes no arguments and no shell
// reads them, so this is not a way to run commands. The full gates and the hidden tests still run afterwards.
import { execFile } from "node:child_process";
import type { ExtensionAPI } from "@mariozechner/pi-coding-agent";
import { Type } from "typebox";

const MAX_CHARS = 6000;

export default function (pi: ExtensionAPI) {
  const [command, ...args]: string[] = JSON.parse(process.env.FACTORY_CHECK_ARGV ?? "[]");
  if (!command) return;
  pi.registerTool({
    name: "check",
    label: "Check",
    description:
      "Run the fast checks on the current files. Call it after writing the files and again after each fix, " +
      "until it prints ALL CHECKS PASS.",
    parameters: Type.Object({}),
    async execute(_id, _params, signal) {
      const text = await new Promise<string>((resolve) => {
        execFile(command, args, { timeout: 600_000, maxBuffer: 4_000_000, signal }, (err, stdout, stderr) => {
          const out = `${stdout}${stderr}`.trim();
          resolve(err && !out ? `check could not run: ${err.message}` : out);
        });
      });
      const clipped = text.length > MAX_CHARS ? `${text.slice(0, MAX_CHARS)}\n… (output cut)` : text;
      return { content: [{ type: "text", text: clipped }], details: {} };
    },
  });
}
