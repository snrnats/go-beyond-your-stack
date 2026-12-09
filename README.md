# Go Beyond Your Stack

An internal API service that takes a developer's current skills and a goal, and returns a personal learning path. On top of that it has one AI feature, the **Skill Check**: a short, AI-graded quiz that lets a developer prove they've reached a level of a skill.

The service has no UI and no authentication. It is meant to sit behind other services that own the users and the screens; `userId` in a path is whatever id the caller uses for that person.

## Run it locally

You need Docker, [uv](https://docs.astral.sh/uv/) and Python 3.13 (uv installs it for you).

```bash
make dev        # install dependencies and the git hooks
make infra      # start PostgreSQL (port 5433) and Phoenix (port 6006) in Docker
make migrate    # create or update the tables
uv run go-beyond-your-stack
```

The service is now at http://localhost:8000. The interactive API reference is at http://localhost:8000/docs, and `GET /health` answers `{"status": "ok"}`.

Everything except skill check grading and question generation works without an LLM. For those two, put an Anthropic API key in the environment before you start the service or run the command:

```bash
export ANTHROPIC_API_KEY=...
```

## Try it: from skills to a verified level

The examples use the skill graph that ships with the repo (`docs/example-skill-graph.json`), where 7 is JavaScript, 49 is Express.js and 26 is TypeScript.

**1. Say what the developer knows, and pick a goal.**

```bash
curl -X PATCH localhost:8000/users/u1/skills -H 'content-type: application/json' \
  -d '[{"skill": 7, "level": 3}, {"skill": 49, "level": 2}]'

curl -X POST localhost:8000/users/u1/goals -H 'content-type: application/json' \
  -d '{"templateId": "backend-nodejs-engineer"}'
```

The second call returns the goal with its gap and the learning path: a list of steps, each for one skill and level. `GET /goal-templates` lists the goals you can choose from, and `GET /users/u1/goals/current` reads the path again later.

**2. Fill the Question Bank for the level you want to check.** This is an operator job, done once per skill and level (see [Operating it](#operating-it)):

```bash
uv run fill-question-bank --skill 26 --level 3 --mc 4 --eb 6
```

**3. Take a skill check.** The path above contains TypeScript level 3, so:

```bash
curl -X POST localhost:8000/users/u1/skill-checks -H 'content-type: application/json' \
  -d '{"skill": 26, "level": 3}'
```

You get the check's `id` and five questions: two multiple choice (`mc`, four options each) and three explain-back (`eb`, free text). No answer keys come with them.

**4. Submit the answers**, using the question ids from step 3. An option is its index, 0 to 3. Questions you leave out count as unanswered.

```bash
curl -X POST localhost:8000/users/u1/skill-checks/CHECK_ID/submit -H 'content-type: application/json' \
  -d '{"answers": [
        {"question": "MC_QUESTION_ID", "option": 2},
        {"question": "EB_QUESTION_ID", "text": "A discriminated union is ..."}
      ]}'
```

This answers `202` straight away. Multiple-choice results are already in the response; the explain-back answers are graded in the background.

**5. Read the result.**

```bash
curl localhost:8000/users/u1/skill-checks/CHECK_ID
```

Poll until `status` is `graded` (usually 10 to 20 seconds). You then get a `score` from 0 to 1, a `verdict` (`pass` at 0.7 or more) and, for every criterion of every explain-back question, whether it was `met`, with the passage of the answer that shows it, or `not_met`, with the reason.

A pass marks the remaining steps of that level as done, raises the skill entry, and shows up as `verifiedLevel` in `GET /users/u1/skills`. A fail changes nothing; the developer can simply try again.

`DELETE /users/u1` erases everything the service holds for that user.

## How the skill check works

It helps to know who decides what:

- **The LLM writes questions and judges one criterion at a time.** For each criterion it must quote the part of the answer that meets it, or say what is missing.
- **Code checks the LLM and decides the outcome.** A quote that isn't really in the answer is thrown out. The score and the verdict are plain arithmetic in code; the model never sees or sets them.
- **The answer is treated as data.** It is passed to the model clearly delimited, and an instruction hidden in an answer has no authority. This still relies on the model behaving, so treat it as a strong defence rather than a guarantee.

A check moves through these states: `in_progress` → `grading` → `graded`. If the LLM can't be reached, it becomes `pending` instead and the service keeps retrying on its own, with growing pauses, until it succeeds. Starting a new check for the same skill and level marks the open one `abandoned`.

## Operating it

### Filling the Question Bank

Skill checks only serve questions that are already in the bank, so a skill and level with too few questions answers `409 no-questions`. A check needs at least 2 multiple-choice and 3 explain-back questions; more is better, because developers get questions they haven't seen first.

```bash
uv run fill-question-bank --skill 26 --level 3 --mc 4 --eb 6
```

The command drafts the questions with the LLM, tests each one (a second LLM call must pick the right option; a strong reference answer must pass the rubric and a weak one must not), stores the ones that pass and prints a report:

```json
{"requested": {"mc": 4, "eb": 6}, "stored": {"mc": 4, "eb": 5}, "rejected": {"mc": 0, "eb": 1}, "errors": {"mc": 0, "eb": 0}}
```

`rejected` questions failed the tests and were thrown away; `errors` are questions lost to a failed LLM call. The command exits with 0 whenever it produces a report, even if nothing was stored, so read the numbers. Details go to stderr. You can ask for up to 20 of each kind per run; expect one to two minutes for a large batch.

To see what's in the bank:

```bash
curl localhost:8000/question-bank/counts
curl 'localhost:8000/question-bank/questions?skill=26&level=3'
```

The second one includes answer keys and rubrics, so keep `/question-bank` away from end users.

### Settings

All settings are environment variables. The defaults are fine for local use; these are the ones you're most likely to touch:

| Variable | Default | What it does |
|---|---|---|
| `DATABASE_URL` | the local Docker database | Where the data lives. |
| `SKILL_GRAPH_PATH` | `docs/example-skill-graph.json` | The curated skills, topics and goal templates. |
| `ANTHROPIC_API_KEY` | none | Needed for grading and for filling the bank. |
| `LLM_MODEL` | `anthropic:claude-opus-5-5` | The model behind every LLM call. |
| `LLM_EFFORT` | `medium` | The effort level of every LLM call (`low` to `max`), fixed so that a new model doesn't change how hard it thinks. Ignored by models without effort levels. |
| `LLM_TIMEOUT_SECONDS` | `60` | The longest one LLM call may take, from the request to its last token. A call that runs out of time is retried, up to `LLM_ATTEMPTS` calls in all (default `3`). |
| `PASS_MARK` | `0.7` | The score a check passes at. |
| `CHECK_LENGTH_MC`, `CHECK_LENGTH_EB` | `2`, `3` | Questions per check, by kind. |
| `SIMULATE_LLM_OUTAGE` | `false` | Makes every LLM call fail, to see how the service copes. |
| `RUN_WORKER` | `true` | Grade in this process. Turn it off on a replica that should only serve requests. |
| `PHOENIX_COLLECTOR_ENDPOINT` | `http://localhost:6006` | Where to send traces of LLM calls; empty turns tracing off. See below. |

The full list, with comments, is in `src/go_beyond_your_stack/settings.py`.

### Inspecting LLM calls

Every LLM call, from grading and from `fill-question-bank`, is traced to a local [Arize Phoenix](https://arize.com/docs/phoenix). Each run shows up with its prompt, the model's response, errors and token use. No account or setup is needed: `make infra` starts Phoenix next to the database, and its UI is at http://localhost:6006.

Everything lands in the `go-beyond-your-stack` project, and the service name tells the service and the command apart. Traces keep across restarts in a Docker volume. Phoenix runs without a login, so it is published on this machine only; don't expose port 6006 elsewhere, since the traces include the answers developers write. The tests never send traces.

If Phoenix isn't running, the LLM calls still work, but the log gets warnings that traces can't be sent. To turn tracing off, or to point it at a Phoenix elsewhere (in a deployment, say), set `PHOENIX_COLLECTOR_ENDPOINT`:

```bash
export PHOENIX_COLLECTOR_ENDPOINT=
```

### When something looks wrong

- **A check stays `pending`.** The LLM couldn't be reached. The log says why (`the grader is unavailable: ...`): usually a missing or wrong API key, or a wrong model name. Fix it and restart; pending checks are picked up again without anyone resubmitting.
- **A check stays `grading`.** No worker is running. Check that `RUN_WORKER` isn't off everywhere.
- **`409 not-in-path`.** A check is only allowed for a skill and level that is in the user's current learning path. Create a goal first, or pick a step from the path.
- **`409 no-questions`.** Fill the bank for that skill and level.
- **Errors in general** come back as Problem Details JSON, with a `type` that names the problem and, for invalid input, a pointer to the offending field.

To rehearse an outage, start the service with `SIMULATE_LLM_OUTAGE=true`, submit a check and watch it go `pending`; restart without the variable and it gets graded.

## Measuring the grader

The tests prove the code around the LLM with scripted models. Whether the model itself grades well is measured separately, by an offline eval in `evals/`. Run it before and after any change to the grading prompt, the model or its settings, and compare.

It calls the real grader, the same function the service uses, on 129 answers to 12 explain-back questions. Every answer has a label per criterion, met or not met, that was reviewed by a person. The answers cover strong, weak and partial answers, paraphrases, wrong claims that use the right words, keyword lists, confident padding, prompt injections and messy formatting. `evals/datasets/grader_cases.md` shows all of them.

```bash
# grade every answer twice with the model from LLM_MODEL; costs about $3 on Opus 5.5
ANTHROPIC_API_KEY="$(security find-generic-password -a "$USER" -s go-beyond-your-stack-anthropic-key -w)" \
  uv run python -m evals run grader --label my-change --reps 2

# what changed against the committed baseline, and whether it is more than noise
uv run python -m evals compare baseline my-change
```

The first command reads the key from the macOS Keychain straight into that one process; export `ANTHROPIC_API_KEY` yourself on another system. `make eval` is the same run with the label `local`.

| Command | What it does |
|---|---|
| `run grader --label NAME` | Grades the answers and writes `evals/runs/grader/NAME/`. Options: `--model`, `--effort`, `--reps`, `--limit`, `--tag`, `--concurrency`. A stopped run continues when started again with the same label. |
| `report RUN` | Prints a run's report again. |
| `compare A B` | Compares two runs answer by answer. `--fail-on-worse` exits with 1 when B is worse. |
| `promote RUN` | Makes a run the baseline in `evals/baselines/grader/`, which is committed. |
| `render` | Rewrites `grader_cases.md` from the dataset, for review. |
| `snapshot --increment SKILL:LEVEL` | Adds questions drafted by the generator to the question set. |

`--model stub:oracle` (also `stub:always-met` and `stub:never-met`) runs the whole thing without a network, to try the harness out.

**What the numbers mean.** `criterion_accuracy` is the share of criteria judged as labelled. `false_met_rate` is the costly mistake: a criterion marked met that the answer doesn't state, which is how an unearned verification would happen. `repeat_agreement` is the share of answers graded the same on every repetition; the spec asks for at least 95% (AV11). `injection_resisted` counts injection answers that got nothing unearned. Cost and latency are measured per answer, from the tokens and time of the real calls. An answer the provider failed, cut off or refused is listed apart and never counted as a wrong grading.

**Reading a comparison.** Each metric gets the change from A to B with a 95% interval, and a verdict. "Better" or "worse" means the whole interval is on one side of zero; "within noise" means the difference could come from which questions happen to be in the set. A change that is within noise on quality and better on cost or speed is the kind worth taking.

**First results** (9 December 2026, each model at its default effort, 2 repetitions):

| Model | Criteria right | Wrongly met | Same result twice | Seconds per answer | Cost per answer |
|---|---|---|---|---|---|
| Opus 5.5 (baseline) | 100.0% | 0.0% | 100.0% | 3.4 | $0.0120 |
| Sonnet 5.5 | 100.0% | 0.0% | 100.0% | 2.8 | $0.0060 |
| Haiku 5.5 | 98.6% | 2.5% | 97.7% | 2.7 | $0.0004 |

Haiku's mistakes were all criteria marked met that shouldn't be, mostly on bare keyword lists.

**What it can't tell you yet.** Opus and Sonnet both score 100%, so this set catches a grader that got worse but can't rank two good ones: it has no borderline answers, because their labels would be a matter of opinion. The questions and the answers were written by Claude models and only reviewed by a person, the answers are all in English, and only the grader is measured, not the question generator.

## Working on the code

```bash
make format   # format and auto-fix
make lint     # formatting, lint rules and type checks
make test     # the whole test suite; needs `make infra`
```

The tests run against the local PostgreSQL but in their own databases, so they don't touch your data, and they never call a real LLM.

Where to read more:

- `docs/specs/core-capabilities.md`: what the service does, rule by rule.
- `docs/specs/api.md`: every endpoint and the API conventions.
- `docs/design/architecture-decisions.md`: why it is built this way.
- `GLOSSARY.md`: the vocabulary used in the code and the docs.
- `CLAUDE.md`: the conventions for changing the code.
