# Hackathon submission

The text for the submission form. The demo plan is in [demo-plan.md](demo-plan.md).

## Project name

**Stackshift**

The name says what the user is doing: shifting from the stack they know to the one they want. The product is built around the idea that what you know carries over, so the path starts from there and not from zero.

## Short summary

Stackshift is an internal API that turns a developer's skills and a goal into a learning path that skips what already carries over from their current stack. An AI-graded skill check lets them prove a level instead of just ticking it off, and it keeps working when the LLM is down.

## Stack

Python 3.13, FastAPI, SQLAlchemy 2 with Alembic, PostgreSQL, Procrastinate, pydantic-ai (Claude Opus 5.5), Arize Phoenix.

## Full description

I'm a .NET backend developer. I built Stackshift in Python with FastAPI, which I had never used before.

**Why an API.** Coding agents produce a good-looking UI in minutes, so I put the effort where Python is strongest: the backend. I also wanted something that could plug into an existing product, such as the internal Proxify portal. So Stackshift is an internal API, and the product decisions follow from that: no screens, no login, data kept under the caller's user ids, and one call that erases a user.

**Idiomatic Python, checked by tools.** In a language that's new to me I couldn't rely on my own eye, so the rules came before the first feature. Ruff runs with every rule on and ty checks types, on every commit. The agent instructions name the .NET habits to leave behind: no DI container, repositories, mediator or base-class hierarchies. More than 500 tests run against a real PostgreSQL.

**Vertical slices.** There is one package per feature, each with the same few role-named files, and the business rules are pure functions in modules named after glossary terms, such as `gap.py` and `path.py`. A new feature is a new package, not a change through every layer, so the project stays easy to grow, and a teammate or an agent can guess where code lives.

**From a vague brief to five capabilities.** Before any code, I turned the brief into a spec and a glossary:

- **Skill profile.** Skills with a level, years and a source (stated, or earned on the path), plus one goal picked from role, project and stack templates.
- **Gap analysis.** The skill graph has two relations: prerequisites and transfers. A transfer credits what you know from another stack, and the gap says why. Users can add or exclude skills.
- **Learning path.** Ordered by prerequisites and built from topics of 15 to 25 minutes. Levels covered by a transfer never appear.
- **Progress check.** "What's next" takes a time budget, and with no streaks a missed day breaks nothing. A changed path keeps finished steps and marks unneeded ones obsolete.
- **Agent feature.** The Skill Check.

**The AI feature: Skill Check.** The brief suggested an agent that argues about step order. I chose proof instead, because self-reported progress is what a portal can't trust. A Skill Check is a short quiz for one level of a skill, and passing it verifies that level. The LLM has two narrow jobs, and code decides the outcome. Ahead of time it drafts questions, and each is tested before it enters the question bank: a strong reference answer must pass the rubric and a weak one must fail. When grading, it judges a free-text answer one criterion at a time and must quote the passage that meets it. Code rejects any quote that isn't in the answer and computes the score and the verdict itself.

**When the LLM fails.** Starting a check never calls the LLM, and multiple-choice answers are scored in code. Invalid model output gets one retry, and what still fails is recorded as "not assessed", never guessed. If the model can't be reached, the answers are saved, the check becomes "pending", and a durable background job retries with growing pauses until it's graded. The user never answers twice.

**Evals.** Tests prove the code around the model, and the eval harness measures the model itself. It runs the production grader over 129 labelled answers, including paraphrases, confidently wrong claims and prompt injections, and reports accuracy, unearned passes, repeat agreement, latency, tokens and cost. Each run is compared with a committed baseline, so a change of prompt, context, model or architecture, and any cost or latency trade-off, is decided on evidence instead of guesswork.

## Demo video

See [demo-plan.md](demo-plan.md) for the script. Link: _to be added_.
