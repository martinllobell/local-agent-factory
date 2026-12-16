/**
 * Factory guard: blocks write/edit calls outside the paths a role may touch.
 * FACTORY_WRITE_ALLOW and FACTORY_WRITE_DENY are comma-separated prefixes
 * relative to the project root. "*" means everything.
 * Bash can still write anywhere; the orchestrator reverts those changes after
 * the run. This guard just gives the model the feedback immediately.
 */
import * as path from "node:path";

const list = (v: string | undefined) =>
	(v ?? "").split(",").map((s) => s.trim()).filter(Boolean);

const inside = (rel: string, prefix: string) => {
	if (prefix === "*") return true;
	const bare = prefix.replace(/\/+$/, "");
	return rel === bare || rel.startsWith(bare + "/");
};

export default function (pi: any) {
	const root = process.cwd();
	const role = process.env.FACTORY_ROLE ?? "agent";
	const allow = list(process.env.FACTORY_WRITE_ALLOW);
	const deny = list(process.env.FACTORY_WRITE_DENY);

	pi.on("tool_call", async (event: any) => {
		if (event.toolName !== "write" && event.toolName !== "edit") return undefined;
		const target = String(event.input?.path ?? "");
		const rel = path.relative(root, path.resolve(root, target));

		if (rel === "" || rel.startsWith("..") || path.isAbsolute(rel)) {
			return { block: true, reason: `Blocked: ${target} is outside the project. Write only inside the project.` };
		}
		if (deny.some((d) => inside(rel, d))) {
			return {
				block: true,
				reason: `Blocked: ${rel} is read-only for the ${role}. Don't try another way to change it; solve the task in the files you own.`,
			};
		}
		if (allow.length > 0 && !allow.some((a) => inside(rel, a))) {
			return { block: true, reason: `Blocked: the ${role} may only write in: ${allow.join(", ")}.` };
		}
		return undefined;
	});
}
