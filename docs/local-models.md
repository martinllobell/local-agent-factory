# Configuring the factory for a local model

What worked, and what is still a guess, for this class of setup: a mixture-of-experts model of about 35B parameters with
3B active, on a PC with an 8 GB GPU and 32 GB of RAM, served by llama.cpp with one slot and 64k tokens of context.

The numbers come from the logs of a private Expo/TypeScript monorepo, 35 tasks, in December 2026. Each section says whether
it was **measured** there or is **still to test**. Each task ran once, so take the small
differences lightly. The runner used was an earlier version of `pipelines/repo-tasks`.

## In short

The model does well when the task is small, its files are listed, and it can **check its own work before saying it is
done**. It does badly when it has to decide a design, explore a repository or guess types. The configuration should give
it the first and take away the second.

## Measured

### Letting it run the checks made the biggest difference

The coder has no shell. Partway through, it got one extra tool, `check`, which runs a fixed command (the type checker, and
the unit tests for logic tasks) and returns the errors.

| | Tasks | Passed at the first attempt |
|---|---|---|
| Without `check` | 26 | 10 (38 %) |
| With `check` | 9 | 9 (100 %) |

- **The tasks are different**, so this table alone proves little, and 9 is a small sample.
- What supports it: 8 of those 9 tasks have their `check` calls on record, and in 5 of them the first call reported an
  error that the model then fixed by itself. Without the tool those 5 would probably have been failed attempts, which
  leaves 3 of 8, the same 38 %.

The tool is on by default in `pipelines/repo-tasks`.

### The errors are mostly types, and they repeat

17 of the 20 failed attempts failed the type checker. The usual ones:

- values that can be `undefined`, such as an item of a list in strict mode;
- names that don't exist, imported from a package that doesn't export them;
- style objects with the wrong type;
- `readonly` lists in tests.

### Fixing is cheap, starting is expensive

Second and third attempts, with the exact error in the prompt, took 43 to 246 seconds. First attempts took 129 to 1,656.
So return the exact error, keep the files, and don't start over.

### It gets lost when it explores

One task reached the 25-minute limit searching the repository. It didn't happen again once the tasks listed their files
and the signatures they needed.

### Server settings

On llama.cpp, with the hardware above:

- It writes 23 to 24 tokens per second and reads long prompts at about 1,100.
- `--fit on`, without `-ngl` or `-ot`. Splitting the layers by hand filled the GPU and froze the machine.
- `-b 4096 -ub 4096` reads prompts 2 to 3 times faster than the defaults.
- One request at a time (`-np 1`) with 64k of context.
- Multi-token prediction, `--load-mode none` and `-t 8` were tried and didn't help here.
- The model's template **refuses the thinking level `medium`** with HTTP 400. It accepts off, `low`, `high` and `xhigh`.

The last one cost a run: every step failed at once and it looked like the model's fault. Now `run_task.py` calls the model
once before starting, with the level in the profile. If the server refuses it, you get a configuration error and no attempt
is spent.

### Sample data hides server errors

An app built by tasks like these passed every check with sample data. Connected to its real server, with an empty
database, it showed six errors: it asked for more rows than the server allows, deleted rows kept counting, two equal
entries counted as one, two currencies were added together, the first start could crash, and a rejected upload was
reported as already loaded.

If a task touches the connection between an app and a server, its check has to run the real client against the real
server. Make sure that check fails on the version with the errors: one that has never failed proves nothing.

### Leave memory for the rest of the computer

On a PC with 32 GB, the Linux side (model included) took about 22 GB, and the rest of the system ran out. A background
process was stopped and the overnight queue ended with it. Before an unattended night, close everything else, don't run
heavy builds at the same time, and measure free memory with the model loaded.

### Passing the checks is not the same as good

Screens passed every check with a generic design. A person, and a stronger model looking at screenshots, saw it. No
automatic check did.

## Recommended starting point

| | Value | Why |
|---|---|---|
| Planning and design | A stronger model, or you | This one handles open questions badly |
| Writing the code | The local model | Closed tasks, most of them 200 to 700 words |
| Tools | Read, write, edit, search and `check` | Without a shell it doesn't wander off |
| Thinking | `low` for code | The numbers above were measured with it |
| Files | A closed list; the rest is reverted | No side changes |
| Attempts | 3, each with the previous errors | Every recorded task passed within 3 |
| Time per attempt | 25 minutes | Longer than that, it was going in circles |
| Context | 64k, a new session per attempt | One request at a time |
| Hidden tests | Yes (12 of the 35 tasks had them), built from the task's examples | It can't write code for the tests |
| Screens | Review with screenshots | See the previous section |

The server's address, the model's name, context, thinking, time and attempts are in one file, the model profile:
[`pipelines/repo-tasks/models/example.toml`](../pipelines/repo-tasks/models/example.toml).

**Good tasks for it:** logic with examples, screens that copy an existing one, tests, texts, the same change in many files.

**Bad tasks for it:** inventing a screen, choosing an architecture, changes across a backend and an app, bugs with no known
cause.

## Still to test

None of this has been tried. One change at a time, on the same tasks, with repetitions: see
[hill-climbing.md](hill-climbing.md).

1. `check` again, on the same tasks, with and without it.
2. A short list of the frequent errors in the prompt. Measure: how many `check` calls fail before the first that passes.
3. The types a task needs pasted into the task, instead of letting the model look for them. Measure: minutes per task.
4. Thinking `high` only for hard logic, `low` for the rest.
5. A lower temperature for code: 0.6 instead of 1.0, the value its model card recommends.
6. Different fine-tuned builds of the same model. They were never compared in the factory.
7. A `check` that also opens the page. 3 of the 20 failed attempts failed when the built app was opened in a browser.

**Choose the goal with care.** After 9 of 9, "passes at the first attempt" has almost no room to grow on tasks like these.
To keep improving you need harder tasks or another measure, such as minutes per task or corrections asked for in review.
