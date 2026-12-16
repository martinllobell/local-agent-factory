# Working on this repository

You are working on the factory itself, not on a project it builds.

- Read `docs/ARCHITECTURE.md` before changing `core/`, and `pipelines/repo-tasks/README.md` before changing that pipeline.
- The rules at the top of `docs/ARCHITECTURE.md` are hard rules. Never weaken a gate, never let a coder see hidden tests,
  never mount the Docker socket, never replace a deterministic decision with a model.
- Every guardrail has a test: in `core/selftest/selftest.py` (runs only in the container) or in `tests/`. A new one must be
  seen failing once.
- Run `python3 -m unittest discover -s tests` after any change. After a change in `core/` or `docker/`, also
  `cd docker && docker compose exec -T factory factory selftest`, or say plainly that you couldn't.
- Don't start a model server or a factory run without asking: they take over the machine.
- Don't read or print `docker/.env` or `docker/secrets/`.
