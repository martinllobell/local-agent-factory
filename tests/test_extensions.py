"""The Pi extensions, loaded by Node with a made-up `pi` object. Needs Node 22.18 or newer (it reads TypeScript)."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PI = ROOT / "pipelines" / "repo-tasks" / "pi"


def node_reads_typescript() -> bool:
    if not shutil.which("node"):
        return False
    version = subprocess.run(["node", "--version"], capture_output=True, text=True).stdout
    found = re.match(r"v(\d+)\.(\d+)", version)
    return bool(found) and (int(found[1]), int(found[2])) >= (22, 18)


def run_node(code: str, cwd: Path, env: dict[str, str]) -> object:
    done = subprocess.run(["node", "--input-type=module", "-e", code], cwd=cwd, env={**os.environ, **env},
                          capture_output=True, text=True, timeout=60)
    if done.returncode:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)


GUARD = """
const {{ default: load }} = await import({url});
let hook;
load({{ on: (_name, fn) => {{ hook = fn; }} }});
const out = [];
for (const [toolName, path] of {calls}) out.push(Boolean((await hook({{ toolName, input: {{ path }} }}))?.block));
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(node_reads_typescript(), "needs Node 22.18 or newer")
class TestExtensions(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.repo = self.dir / "repo"
        for folder in ("repo/src", "repo/src-other", "repo/.git", "hidden", "skill"):
            (self.dir / folder).mkdir(parents=True)
        (self.repo / "src" / "a.py").write_text("")
        (self.repo / "link").symlink_to(self.dir / "hidden")

    def blocked(self, extension: Path, env: dict[str, str], calls: dict[tuple[str, str], bool]) -> None:
        code = GUARD.format(url=json.dumps(extension.as_uri()), calls=json.dumps([list(c) for c in calls]))
        got = run_node(code, self.repo, {"HOME": str(self.dir), **env})
        self.assertEqual(dict(zip(calls, got, strict=True)), calls)

    def test_path_guard(self) -> None:
        env = {"FACTORY_WRITE_ALLOW": json.dumps(["src/", "README.md"]),
               "FACTORY_READ_ROOTS": json.dumps([str(self.dir / "skill")])}
        self.blocked(PI / "path-guard.ts", env, {
            ("write", "src/new/b.py"): False, ("edit", "README.md"): False, ("write", "@src/b.py"): False,
            ("write", "src-other/b.py"): True, ("write", "setup.py"): True, ("write", "../hidden/x"): True,
            ("write", "link/x"): True, ("write", "src/../setup.py"): True, ("write", "~/x"): True,
            ("read", "src/a.py"): False, ("ls", "."): False, ("read", str(self.dir / "skill" / "SKILL.md")): False,
            ("read", "../hidden/t.py"): True, ("read", str(self.dir / "hidden" / "t.py")): True,
            ("grep", "link"): True, ("read", "~/hidden/t.py"): True, ("read", "@~/hidden/t.py"): True,
            ("find", ".."): True, ("read", ".git/config"): True, ("check", ""): False,
        })

    def test_core_guard(self) -> None:
        env = {"FACTORY_ROLE": "coder", "FACTORY_WRITE_ALLOW": "", "FACTORY_WRITE_DENY": "tests/,.factory/,PROMPT.md"}
        self.blocked(ROOT / "core" / "guard.ts", env, {
            ("write", "src/a.py"): False, ("write", "tests/test_a.py"): True, ("edit", "PROMPT.md"): True,
            ("write", "../x"): True, ("read", "tests/test_a.py"): False,
        })

    def test_check_tool_runs_only_its_fixed_command(self) -> None:
        shutil.copy(PI / "check-tool.ts", self.dir / "check-tool.ts")  # next to a stand-in for Pi's own `typebox`
        stub = self.dir / "node_modules" / "typebox"
        stub.mkdir(parents=True)
        (stub / "package.json").write_text('{"name": "typebox", "type": "module", "main": "index.js"}')
        (stub / "index.js").write_text("export const Type = { Object: (x) => x };\n")
        (self.dir / "package.json").write_text('{"type": "module"}')
        code = f"""
const {{ default: load }} = await import({json.dumps((self.dir / "check-tool.ts").as_uri())});
const tools = [];
load({{ registerTool: (t) => tools.push(t) }});
const text = tools.length ? (await tools[0].execute("id", {{ command: "echo hacked" }})).content[0].text : "";
console.log(JSON.stringify([tools.map((t) => t.name), text]));
"""
        argv = json.dumps([sys.executable, "-c", "print('FAIL types; $(echo no shell)')"])
        self.assertEqual(run_node(code, self.repo, {"FACTORY_CHECK_ARGV": argv}),
                         [["check"], "FAIL types; $(echo no shell)"])
        self.assertEqual(run_node(code, self.repo, {"FACTORY_CHECK_ARGV": "[]"}), [[], ""])


if __name__ == "__main__":
    unittest.main()
