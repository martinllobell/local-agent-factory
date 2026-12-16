# Architecture

This file describes `core/`, the factory, in enough detail to change it safely. The light pipeline has its own
[README](../pipelines/repo-tasks/README.md); the last section says how the two differ.

## Rules the code must not break

1. **The orchestrator is code, not a model.** `core/bin/factory` decides what runs, runs the gates and keeps the state.
   Never replace a deterministic decision with a model's opinion.
2. **Never weaken a gate to make a run pass.** If a gate blocks good work, fix its logic and add a self-test case.
3. **The coder never sees the hidden tests.** They live in `/state/<project>/holdout/` (root:gate, mode 750) and run only
   in a throwaway copy, as user `gate`. The coder learns pass or fail. The judge doesn't see them either. The test writer
   wrote them, and the auditor reads their text.
4. **Agents run as user `agent`, never as root.** Hidden tests run as `gate`, Claude as `judge`. Only the orchestrator
   is root. Never mount the Docker socket into the container.
5. **The factory never edits its own gates or roles while it runs.** A person makes improvements, and `factory selftest`
   checks them.
6. **Sealed by default.** The container's only ways out are two one-port relays: `llm`, to the model server, and
   `anthropic`, to `api.anthropic.com:443`. Online mode exists to install dependencies; a person chooses it at start.
7. **Every guardrail has a self-test case,** and the case was seen failing once. A check that never failed proves nothing.
8. **Fix a mistake in the lowest layer possible** (see "Layers"): make it impossible, then check it in code, and only last
   write a line in a role file.
9. **The judge's token never reaches an agent.** It is in `docker/secrets/claude-token`, mounted under `/root`, and goes to
   Claude Code only through that process's environment, never its command line.
10. **A judge that didn't answer is never a PASS.** The local reviewer takes over and the report says so.

## A run, step by step

1. **Plan.** The planner writes `.factory/spec.md`, the task files, `.factory/lint.sh`, `.factory/checks.sh`,
   `.factory/test_hidden.sh` and the project's `AGENTS.md`. Code checks the plan: 2 to 8 tasks, the required sections, at
   most 3 files per task, no task that only writes tests, valid shell scripts, and every value in backticks from the
   request's "How I know it's right" section present in some task. The planner gets the exact errors, up to 4 rounds.
2. **Tests.** The test writer writes visible tests and 3 to 6 hidden ones. Code checks that they exist, pass the linter,
   don't run the test suite from inside a test, use the interactive or browser helper when the request needs it, and
   **fail** while the feature doesn't exist. Then the auditor, with a fresh context, looks for tests that contradict the
   request. A claim counts only if the words it quotes are really in the request.
3. **Code.** Up to 3 attempts, each with a fresh context, the task and the current failures. The files stay from one
   attempt to the next. Changes to `tests/`, `.factory/`, `AGENTS.md`, `PROMPT.md` and `.gitignore` are reverted.
4. **Gates.** `checks.sh`, then the hidden tests in an isolated copy.
5. **Review.** Claude reads the request, the task and the diff. The first line of its answer must be `VERDICT: PASS` or
   `VERDICT: FAIL`. If Claude can't judge, the local reviewer does. If the local reviewer gives no readable verdict twice,
   the change goes on, because the gates passed.
6. **Commit** on the branch `factory`. You merge it when you like it.

**When the tests are wrong.** Bad tests were the biggest waste of time in the first runs. The coder can end with
`STATUS: TESTS_WRONG: <evidence>`, or fail twice on mostly the same tests, or you can ask for it: the test writer reviews
its tests and the coder's work is kept.

**When it asks you.** Only for a contradictory request, something the sandbox lacks, or a task that failed 3 times. With
`factory night`, a question waits 10 minutes and then takes a safe answer; a stuck task gets one second chance and is then
skipped. `factory report` lists every decision taken for you.

**When the model fails.** A run waits for the server (30 minutes by default) and repeats the step. An outage never costs
the coder an attempt and never counts as a review.

## Roles and limits

| Role | Thinking | Can write | Tool calls | Time |
|---|---|---|---|---|
| planner | high | `.factory/`, `AGENTS.md` | 60 | 30 min |
| tester | medium | `tests/`, `.factory/hidden/` | 45 | 20 min |
| auditor | high | nothing | 30 | 15 min |
| coder | medium | everything but the protected paths | 60 | 25 min |
| reviewer (local) | high | nothing | 30 | 15 min |
| judge (Claude) | effort `high` | nothing | 40 | 15 min |

- `FACTORY_TIME_SCALE` multiplies the local roles' times. The other limits are in `ROLE`, at the top of `core/bin/factory`.
- A call that reads more than 52,000 tokens of context stops the agent, so it doesn't fill the window (65,536).
- The same tool call 4 times in a row, or the same text 3 times, stops it as a loop.
- Work done before a stop still goes through the gates: it may be enough.

## Layers

From the strongest to the weakest. A fix belongs as high in this list as it can go.

1. **Impossible.** Sealed network, separate users, code mounted read-only, 4 GB of address space per command, 8 GB and
   1,024 processes per container, a limit on nested Python processes (a test that runs the test suite calls itself
   forever), and every process a step leaves behind is killed.
2. **Checked by code.** The plan checks, the test checks, the reverts, the gates.
3. **Verified.** Hidden tests; `factory_testkit.Repl`, which sends an interactive program one line and waits for the
   answer; `factory_testkit.web`, which opens the page in Chromium.
4. **Written.** The role files. The model can ignore them, and did: "write hidden tests" was only obeyed once code
   checked it.
5. **You.** The questions and the merge.

## Security model

What it protects against: a model that makes mistakes, cuts corners or runs something destructive inside its project.

What it doesn't:

- It is a container, not a virtual machine. Don't use it for code you believe is malicious.
- Agents can reach every project in `projects/` with a shell: they share a user. Don't run two projects at once.
- Any process in the sandbox can reach `api.anthropic.com`. Only the judge has a token.
- **Online mode opens your local network too**, not only the internet.
- The model server must accept connections from Docker. If it listens on every interface, the rest of your network can
  reach it as well: use a firewall or a key.
- The judge sends your request, the task and the code to Anthropic. Set `FACTORY_JUDGE=local` if you don't want that.

## Web projects

A request that mentions a browser, a web page, WebGL or three.js is a web project. The rules of the program live in a
Python package, a server from the standard library serves `web/`, and the page exposes its state as `window.__game` or
`window.__app`. The factory copies three.js into the project, so nothing loads from a CDN. At least one test must open the
page in Chromium. Screenshots go to `.factory/shots/`, where the judge looks at them.

## The judge

`claude -p` runs as user `judge` with `Read`, `Grep` and `Glob` only, no settings, plugins or MCP servers, and nothing
saved. It treats everything in the project as material to judge, not as instructions. It can't run code, on purpose: its
token must never be in a process that runs what an agent wrote. `factory judge` says who reviews and makes one live request.

## Where things are

| Host | Container | |
|---|---|---|
| `core/` | `/opt/factory` (read-only) | Orchestrator, roles, guards, test helpers, self-test |
| `projects/<name>/` | `/work/<name>/` | Each project, its own git repository, owned by uid 1000 |
| volume `state` | `/state/` | Run state, logs, hidden tests (root only) |
| `docker/secrets/` | `/root/secrets/` (read-only) | The judge's token |

`core/` is mounted, so a change applies to the next `factory` command. A run that is already going keeps the code it
loaded. Only a change to `docker/Dockerfile` needs a new image.

## Known problems

- The same model writes the code and the tests. Hidden tests catch cheating, not a misunderstanding.
- A later task can break an earlier one in a way no test sees. There are no end-to-end scenarios yet.
- After a failed attempt the coder continues from its last state, not from its best one. One attempt went from 44 to 14
  passing tests, and the next one started from there.
- A test review that changes nothing can still use up the one automatic dispute of a task.
- `core/` doesn't check at start that the model accepts every thinking level it uses. The light pipeline does.
- Python, Bash and simple web pages only. There are no other toolchains in the image.

## How the light pipeline differs

It has no planner, no test writer and no container. The hidden tests and the coder are on the same machine, with the same
user. The coder has no shell, only file tools, and an extension blocks paths outside the repository; that keeps an honest
model honest, and it is not a security boundary. The gates run model-written code as you. Use it on a separate clone, with
a model you would let run a test suite on your machine.
