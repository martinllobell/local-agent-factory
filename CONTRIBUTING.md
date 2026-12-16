# Contributing

Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) first. The rules at its top are not suggestions.

## Run the tests

```bash
python3 -m unittest discover -s tests     # no model, no Docker. Node 22.18+ is needed for the Pi extensions' tests
```

If you change `core/` or `docker/`, also run the self-test. It needs Docker but not a model:

```bash
./start.sh sealed                                     # or docker compose up -d --build, in docker/
cd docker && docker compose exec -T factory factory selftest      # must end with N/N OK
```

CI doesn't run the self-test, so say in the pull request that you did.

## Changes

- **A new or changed guardrail needs a test, and the test must fail without your change.** Try it once.
- Don't loosen a gate because a task is stuck. Fix the gate's logic.
- Fix a mistake where it can't happen again: first make it impossible, then check it in code, and only last add a line to a
  prompt.
- A change to a prompt or a role should come with a measurement: see [docs/hill-climbing.md](docs/hill-climbing.md). If you
  couldn't measure it, say so.
- Python 3.11+, standard library only, for everything outside the image.
- Don't put real data, tokens or private code in examples, tests or issues.

Small pull requests, one idea each. In a bug report, include the command, the output and the model you use.
