# Changelog

## 0.1.0 (unreleased)

First public version, taken from a private repository without its history.

- `core/`: the factory. Planner, test writer, test auditor, coder and judge, with gates and hidden tests, in a sealed
  container.
- `pipelines/repo-tasks/`: the light runner, rewritten to be configured with files instead of being tied to one project.
  It comes with a model profile, a check of the model before any attempt, the coder's `check` tool, a scoreboard and an
  example.
- `tools/hillclimb/`: accepts or rejects a change to a prompt or a tool. Not used with a real model yet.
- Unit tests and CI for everything that works without a model or Docker.

Not verified in this version:

- The container hasn't been built from this copy, and `factory selftest` hasn't been run on it. `core/` differs from the
  private version in comments, messages, default values and one unused package removed from the image; the Compose file
  also gained a host entry for plain Linux.
- The rewritten runner has been tested with scripted agents and a fake model server, not with a real model.
