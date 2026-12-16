# repo-tasks

Runs small, closed tasks against an existing repository with a local model. You write the task; the model edits only the
files it lists; gates and hidden tests decide; each task that passes becomes a commit.

> **This is not a sandbox.** The gates run code and tests the model wrote, on your machine, with your permissions. The
> runner also reverts and deletes files. Give it a clone of your repository that nobody else edits.

## Try the example

`example/` is a small made-up Python project with three tasks, their gates and their hidden tests.

```bash
example/setup.sh                                                              # makes example/.work/repo
python3 run_batch.py 01 02 03 --config example/factory.toml --agent scripted  # no model: copies reference solutions
python3 scoreboard.py --config example/factory.toml
```

To try it with a model, delete `example/.work`, run `setup.sh` again and leave out `--agent scripted`.

## Files

| | |
|---|---|
| `models/*.toml` | The **model profile**: server, model, context, thinking, time limit, attempts. `*.local.toml` is gitignored |
| `factory.toml` | The **project**: repository, allowed files, gates, hidden tests. [The example](example/factory.toml) explains every setting |
| `tasks/<id>-<name>.md` | One task each |
| `hidden/<id>/` | That task's hidden tests. They must be outside the repository |
| `prompts/coder.md` | The prompt |
| `state/` | `attempts.jsonl`, `checks.jsonl`, logs and failed patches |

## A task file

```markdown
# Parse a duration                        <- becomes the commit's title

Gates: python                             <- a [gates.<name>] table in factory.toml
Skills: forms                             <- optional, names from the [skills] table

## Goal
## Files (you may create or edit only these)
- `timebox/durations.py`                  <- a file, or a folder ending in "/"

## Interface                              <- exact signatures, so the model doesn't guess
## Acceptance                             <- exact values; the hidden tests check these rules with other inputs
## Notes
```

Only the `Gates:` line and the paths in `## Files` are required. The rest is what worked: see
[docs/local-models.md](../../docs/local-models.md).

## What happens in an attempt

1. Before the first attempt, the model gets a one-token request with the thinking level of its profile. If the server
   refuses it (HTTP 4xx), that is a configuration error and no attempt is spent.
2. The model works with file tools and `check`, which runs the gates named in `[check]` (all of them by default). It has no
   shell. `pi/path-guard.ts` blocks writes outside the task's files and reads outside the repository.
3. Changes outside the task's files are reverted, even if they were committed.
4. Every gate of the scope runs, then the hidden tests. They are copied in for that moment and removed. The coder learns
   only that they failed, unless you set `hidden_tests.show`.
5. If something failed, the next attempt gets the failures, and the files stay as they are.

An attempt that changes nothing fails even when the gates pass. An attempt that changes nothing because the server went
down isn't counted.

## Commands

```
run_task.py 01 --config C                  one task; leaves the result uncommitted
run_batch.py 01 02 --config C              in order; commits what passes; stops at the first failure
run_batch.py ... --unattended              a failed task gets a second round, then is undone, saved as a patch and skipped
scoreboard.py --config C                   pass@1, pass@3, time and failing gates
run_task.py 01 --config C --eval --base REF --out F     measures on a throwaway copy; tools/hillclimb uses this
```

Exit codes of `run_task.py`: 0 passed, 1 failed, 2 configuration error, 3 the model server is down.

## Another agent

Pi is the default. Any command that edits the files in the current directory works:

```toml
[agents.mine]
command = ["my-agent", "--model", "{model}", "{prompt}"]
```

`{prompt}`, `{skills}`, `{tools}`, `{model}`, `{thinking}`, `{task_id}`, `{repo}`, `{config_dir}` and `{pipeline}` are filled
in. The path guard and `check` are Pi extensions, so another agent doesn't have them. The reverts, the gates and the hidden
tests work the same, but an agent with a shell could read the hidden tests.
