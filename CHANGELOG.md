# Changelog

## 0.1.0 (unreleased)

First public version, taken from a private repository without its history.

- `core/`: the factory. Planner, test writer, test auditor, coder and judge, with gates and hidden tests, in a sealed
  container.
- `pipelines/repo-tasks/`: the light runner, rewritten to be configured with files instead of being tied to one project.
  It comes with a model profile, a check of the model before any attempt, the coder's `check` tool, a scoreboard and an
  example.
- `tools/hillclimb/`: accepts or rejects a change to a prompt or a tool. Not used with a real model yet.
- Unit tests, and CI that also builds the container, runs its self-test and checks that the sandbox has no way out.

- `docs/local-models.md`: what one project taught about checks against a real server, and about memory.

Not verified in this version:

- The rewritten runner has been tested with scripted agents and a fake model server, not with a real model.
- A whole run of `core/` with a real model, from this copy. The private version it comes from has done them.
