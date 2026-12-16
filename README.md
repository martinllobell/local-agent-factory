# Local agent factory

[![CI](https://github.com/martinllobell/local-agent-factory/actions/workflows/ci.yml/badge.svg)](https://github.com/martinllobell/local-agent-factory/actions/workflows/ci.yml)

A small software factory for local language models. You write a request or a task file; a model running on your own
machine writes the tests and the code; plain code decides whether the result is good enough to commit.

The idea behind it: **a deterministic gate is worth more than a model's opinion.** A small model often believes its code
works when it doesn't. So nothing here asks the model whether it is done. Linters, type checkers, tests it can see and
tests it can't see decide, and when one fails, its output goes back to the model for another try.

There are two pipelines. They share the idea, not the code.

| | `core/`: the factory | `pipelines/repo-tasks/`: the light runner |
|---|---|---|
| Input | A request in plain words | Task files you (or a stronger model) wrote |
| Output | A new small program, one commit per task | Commits on an existing repository |
| Roles | Planner, test writer, test auditor, coder, judge | Coder |
| Isolation | Docker, no network except the model and the judge | **None.** Runs on your machine, as your user |
| Needs | Docker, a model server | Python 3.11+, git, [Pi](https://www.npmjs.com/package/@mariozechner/pi-coding-agent), a model server |

## How it works

```
 core:        request -> plan -> tests (visible + hidden) -> code -> gates -> judge -> commit
                          ^ checked       ^ checked, must         |        |
                            by code         fail first            +--retry-+   (3 attempts, then it asks or skips)

 repo-tasks:  task file -> code (only the listed files) -> gates + hidden tests -> commit
                             ^                                   |
                             +------- exact failures ------------+
```

- **Hidden tests.** Some tests are kept where the coder can't read them. They catch code that only satisfies the
  visible ones.
- **A list of files per task.** A change outside it is reverted by git, not by asking.
- **A judge that is a different model** (core only). The same local model writes the code and the tests, so it can
  misunderstand both the same way. Claude reads each finished task, read-only. Without a Claude token, the local model
  reviews instead and the report says so.
- **An orchestrator in plain Python.** It runs the steps, the limits and the retries. No model decides what runs next.

[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) has the rules the code must not break, the roles, the gates and the security
model.

## Quickstart

### See the light pipeline without a model

This runs the example with a scripted agent that copies a reference solution, so you can see the gates and the format:

```bash
cd pipelines/repo-tasks
example/setup.sh
python3 run_batch.py 01 02 03 --config example/factory.toml --agent scripted
python3 scoreboard.py --config example/factory.toml
```

### Use it with your model

Copy `models/example.toml` to `models/mine.local.toml`, set the server's address and the model's name, and install Pi
(`npm install -g @mariozechner/pi-coding-agent@0.73.1`). Then, with the example set up as above but not solved yet:

```bash
python3 run_task.py 01 --config example/factory.toml --model models/mine.local.toml
```

[pipelines/repo-tasks/README.md](pipelines/repo-tasks/README.md) explains how to point it at your own repository. Use a
separate clone: the runner reverts and deletes files.

### Run the factory

```bash
cp docker/.env.example docker/.env     # the model server's address and the model's name
./start.sh                             # builds the image the first time, then opens the screen
```

In the pane called *You*: `factory selftest` checks the guardrails, `factory new hello` creates a project and opens its
request, `factory help` lists the rest. To let Claude judge, run `./set-judge-token.sh` (it needs Claude Code and a
subscription).

## Requirements

- Linux, or Windows with WSL 2. Not tried on macOS.
- An OpenAI-compatible model server: llama.cpp's `llama-server`, LM Studio or similar. A mixture-of-experts model of
  about 35B with 3B active runs on an 8 GB GPU with 32 GB of RAM; [docs/local-models.md](docs/local-models.md) has the
  settings.
- For `core/`: Docker with Compose. The container may use up to 8 GB of memory.

## What has been measured

These numbers come from the light pipeline, used by the author on a private Expo/TypeScript monorepo in December 2026:
35 tasks, each a closed change with its files listed, done by one 35B mixture-of-experts model on one consumer PC. You
can't reproduce them, because that repository is not public.

| | Tasks | Passed at the first attempt | Passed within 3 attempts |
|---|---|---|---|
| Before the coder had the `check` tool | 26 | 10 (38 %, 95 % interval 22 % to 57 %) | 26 |
| After | 9 | 9 (100 %, 95 % interval 70 % to 100 %) | 9 |

- **The two rows are different tasks**, done one after the other, not a controlled experiment.
- 17 of the 20 failed attempts failed the type checker. The mean time to pass was a little under 10 minutes.
- **Passing is not the same as good.** Most tasks were screens, checked by types, a build and a page that opens without
  errors; 12 of the 35 had hidden tests. The screens passed all of that with a generic design, and no gate saw it.
- The runner in this repository is a rewrite of the one that was measured. One difference matters: that one showed the
  coder which assertions of the hidden tests failed; this one only says that they failed, unless you change it.
- Each task ran once. Nothing here says how much the result changes from run to run.
- An early version counted one interrupted attempt that changed nothing as a pass. It is counted as a failure here, and
  an attempt that changes nothing can't pass any more.

There are no equivalent numbers for `core/`.

[docs/hill-climbing.md](docs/hill-climbing.md) describes how to measure a change to the factory properly. **No experiment
has been run with it yet.**

## What it does not do

- It doesn't design or plan well with a small model. The light pipeline expects tasks that are already thought out.
- It doesn't judge how a screen looks, or whether the tests ask for the right thing. Your examples in the request, and
  your review, are still the only independent truth.
- The light pipeline is not a sandbox. It runs tests written by a model on your machine, with your permissions.
- It doesn't push, open pull requests or merge.
- It does one task at a time.

## Repository

```
core/                  the factory: orchestrator, roles, guards, test helpers, self-test
docker/                its image and its sealed network
pipelines/repo-tasks/  the light runner, with an example project
tools/hillclimb/       measures a change and accepts or rejects it
tests/                 what can be tested without a model or Docker
scripts/               a watchdog for unattended factory runs
docs/
```

Made by Martin Llobell. MIT license. [CONTRIBUTING.md](CONTRIBUTING.md) · [CHANGELOG.md](CHANGELOG.md)
