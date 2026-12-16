# Hill-climbing: improving the factory without fooling yourself

> **There are no results yet.** The tool is tested with made-up results and a scripted agent. No experiment has been run
> with a real model.

A prompt change that "seems better" after one good run is usually luck: the same model, task and prompt can pass once and
fail the next time. `tools/hillclimb/hillclimb.py` keeps a change only when the measurement supports it.

## The method

**An experiment is one change** to a prompt, a role or a tool: one idea about why tasks fail, in one patch. With two ideas
in one experiment you can't tell which one helped.

1. **Fix the cases.** A case is a task file and the commit it starts from. `split` divides them at random, once, into
   *train* and *test*, with the same mix of groups on both sides.
2. **Measure the baseline twice.** The second run, the *control*, changes nothing. The difference between the two is luck,
   and shows how much luck there is.
3. **Check there is something to find.** `noise` says how large a gain must be to count, and how much room is left. If the
   baseline already passes almost everything, stop: you need harder cases.
4. **Read train failures only.** `failures` lists them. Describe the behavior that fails, not the content of that task: a
   prompt that names the task will help that task and nothing else. Never open the logs of a test case.
5. **Make one change, measure it, decide.**

A change is accepted only if both are true:

- its gain in pass@1 on the train cases is larger than the noise;
- pass@1 on the test cases is not lower than the baseline's.

Every decision, accepted or rejected, is added to the ledger. Revert what was rejected before trying the next idea.

## The arithmetic

For each case and variant there are R repetitions, each 0 or 1: did the first attempt pass?

- **pass@1** is the mean over cases of each case's share of passes.
- **gain** = pass@1 of the candidate − pass@1 of the baseline.
- **noise** = the larger of:
  - `z` standard errors of the gain (`z` is 1.96 by default). The variance of a case is `p(1 − p) / R`, with
    `p = (passes + 0.5) / (R + 1)`. The added half means that a case that passed 3 of 3 still counts as uncertain, so the
    noise is never zero;
  - the gain that the unchanged control showed, whatever its sign.

With 12 train cases, 3 repetitions and every case always passing or always failing, the noise is about 15 points. Most
wording changes are smaller than that. More cases or more repetitions lower it; so does spending the run on a change big
enough to see.

The test rule is strict and simple: a change that does nothing to the test cases will look slightly worse about half of the
time, and be rejected. That is the price of not keeping noise.

## What it refuses

- fewer than 8 cases per split, fewer than 2 repetitions, or a run that isn't complete;
- a comparison in which the tasks, gates, hidden tests, runner or model profile changed between runs: they are hashed at
  the start of each run;
- a control that isn't identical to the baseline, or a candidate that changes nothing;
- to score a run in which the model was down or the configuration was wrong. It stops, and the same command resumes it.

## Using it

Copy `tools/hillclimb/example.toml` and its cases file, and point them at your tasks. Then, from the repository's root:

```bash
H="python3 tools/hillclimb/hillclimb.py"
C="--config path/to/your-setup.toml"

$H split    $C
$H run      $C --variant base
$H run      $C --variant control
$H noise    $C --baseline base --control control
$H failures $C --variant base
# ... one change to the prompt ...
$H run      $C --variant types-first
$H decide   $C --baseline base --control control --candidate types-first --change "Ask for the types before the code"
$H ledger   $C
```

Each case runs in a throwaway copy of its starting commit, with no later history, so the finished task can't be found
there. Set `run.setup` in the pipeline's configuration if the copy needs dependencies installed.

**What it costs.** Runs = cases × repetitions × variants. In the author's project a first attempt took about 8 minutes on
average, so 24 cases with 3 repetitions would be about 10 hours per variant on one machine, and a first experiment needs
three variants.

## Limits

- It measures pass@1, and passing is not the same as good. Read some of the accepted changes' output yourself.
- The test cases wear out. Each decision looks at them once more, and after many experiments you are choosing what fits
  them. The ledger counts the decisions (`test_looks`); draw new cases from time to time.
- Baseline, control and candidate should run close together. If the server, the model or the drivers changed in between,
  measure the baseline again: only files are hashed, not the machine.
- The noise only covers running the same cases again. It doesn't say the change will help on tasks of another kind.
- The runner works with `pipelines/repo-tasks`. To use it with `core/` you would need to write a runner that builds one
  fixed project and writes the same result file.
