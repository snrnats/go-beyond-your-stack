# Work log

Record the decisions that shaped your solution, and why you made them. Pick real choices you had to weigh, not every small step. Judges and reviewers read this alongside your code, demo and agent files.

Keep it short: a few lines per field is enough. Don't put your name or other personal details in this file.

## Linking decisions to your git history

Every decision must be traceable in your commits. Follow these three rules:

1. **Give each decision an ID**: `D1`, `D2`, `D3`, and so on, in the order you make them.
2. **Log it when you make it.** Add the entry to this file in the same commit as the first code that carries the decision out, or in an earlier commit. Don't write the log at the end.
3. **Tag every commit that carries the decision out** with a trailer on the last line of the commit message:

   ```
   Add retry wrapper for outbound HTTP calls

   Decision: D4
   ```

   A commit that carries out more than one decision gets one trailer line per decision.

Don't squash, rebase or force-push your history, because that removes the link between this log and your code.

Check your links before you submit:

```
git log --grep="Decision: D4" --oneline
git log --oneline -- .worklog/README.md
```

The first command should list the commits for that decision. The second should show this file growing over the five days, not appearing in one commit at the end.

## About your build

| | |
|---|---|
| Stack you built in | Python |
| Interface (API, CLI, UI, other) | API |
| Coding agent(s) and model(s) | Claude Code with Claude Opus 5.5 and Claude Fable 5.2 |
| LLM used in the agent feature | Claude Opus 5.5 at medium effort. The model is a setting, so it can be swapped without a code change. |
| Extensions built, if any | |

## Decisions

One entry per decision, in the order I made them.

### D1. Define the shape of the skill graph

- **When:** day 2
- **Area:** data
- **Context:** Every skill in the source list (`docs/simplified-proxify-skills.json`) comes with a `parent_id`. I had to decide whether the skill graph should keep it.
- **Options considered:** Keep `parent_id` as a hierarchy, turn it into prerequisite edges, keep it only as a display category, or drop it.
- **Choice:** Drop it. Skills now relate to each other in just two ways. A *prerequisite* means you need skill X at level N or higher first. A *transfer* means that knowing X makes Y cheaper to learn, either partly or strongly.
- **Why:** `parent_id` means different things for different skills: "built on" (Next.js → Node.js), "category" (Bootstrap → CSS, Jira → Project Management) and "tool for" (Jest → JavaScript). Gap analysis, path order and deciding what to skip all work from prerequisites and transfers, so nothing actually needs the hierarchy, and keeping it would invite guessing levels from it. The trade-off is that there is no ready-made grouping for browsing skills. If that is ever needed, a display-only category tag that the logic never reads would do the job.
- **Agent's role:** I asked the agent to build an example graph from the source list. It kept `parent_id` as `categoryId` and pointed out that the field mixes several meanings. That made me ask whether the field was needed at all. The agent recommended dropping it, I agreed, and it removed the field from `docs/example-skill-graph.json`.
- **Commits:** `0b8db9a`
- **Looking back:**

### D2. Write a spec and glossary before any code, and pick an AI feature with real value for users

- **When:** day 3
- **Area:** product design
- **Context:** The hackathon brief for the "Go Beyond Your Stack" service was vague. It suggested "an agent that argues with you about the order of the steps" as the AI feature, with no detail on how that should work.
- **Options considered:** For the process, either start coding and let the design emerge, or pin down the requirements first. For the AI feature, either build the suggested agent that argues about step order, or find a feature that is more useful to users.
- **Choice:** Requirements first, and a different AI feature. I explored alternative features with the `/product-management:brainstorm` Claude plugin and chose the Skill Check, called the Proof-of-Skill Checker at the time. It is an optional assessment for a single Skill Increment, generated and graded by AI. The code, not the model, decides the verdict and validates the evidence. Passing verifies the skill level and completes the remaining steps, and the feature keeps working when the LLM fails. I then refined the product spec through a structured interview (`/grill-with-docs`). The result was one stack-agnostic spec, `docs/specs/core-capabilities.md`, covering rules, edge cases, acceptance criteria and a draft API, plus `GLOSSARY.md`.
- **Why:** With coding agents, implementation is the easy part. The brief was too vague to build from reliably, so a clear glossary and clear requirements were the best investment I could make. They keep the product decisions with me instead of leaving them to a coding agent.
- **Agent's role:** The agent ran the interview, proposed a default answer to each question, and wrote the spec and glossary. I chose the Skill Check over the suggested feature and overrode many of the agent's defaults.
- **Commits:** `18bfd29`
- **Looking back:**

### D3. Store the data in PostgreSQL, with `jsonb` for the document-shaped parts

- **When:** day 4
- **Area:** data, architecture
- **Context:** The service stores users' skills, goals, learning paths and skill checks. Some writes have to be all or nothing, such as recalculating a path or erasing a user.
- **Options considered:** PostgreSQL, SQLite or MongoDB. To see which fits better and which copes better with product changes, I had the agent design the same data for both PostgreSQL and MongoDB.
- **Choice:** PostgreSQL, with `jsonb` for the parts that really are documents, such as Rubrics and grading results. A learning path lives in plain tables with a revision number. Writes for one user take a row lock, so they never step on each other.
- **Why:** This is an internal API that returns fine-grained data, and nothing in the spec calls for the kind of volume where a document store shines. Relational tables leave more room to change as the product changes, and `jsonb` still covers the document-shaped data.
- **Agent's role:** The agent listed the architecture components with the options for each, then designed and compared both schemas. I made the decision.
- **Commits:** `c4b59c1`
- **Looking back:**

### D4. API architecture: vertical slices, with business rules kept apart from the database

- **When:** day 4
- **Area:** architecture
- **Context:** Before writing real code, I wanted to settle how the service is organised. Coding agents write most of it, so the layout has to be easy for a person to follow and hard for an agent to get wrong.
- **Options considered:** I gave two agents the same first slice, "Skill profile", and a different architecture each. Both used vertical slices, with one package per feature. Version A wrote each use case as one plain function: lock the user, load the data, run the business rules as pure functions, save, and return the response. It also modelled step states as an explicit state machine. Version B split each slice into commands and queries: a command saves and returns only an id, and a separate query then builds the response.
- **Choice:** A's design with B's file naming. Every slice has the same few files named by role (`router`, `commands`, `queries`, `models`, `schemas`), and the business rules live in modules named after glossary terms, such as `gap.py` and `path.py`.
- **Why:** Both versions passed the same acceptance checks, so the choice came down to structure. A's pure functions and state machine give agents fast unit tests and rule out illegal state changes. That mattered in practice: B quietly moved an obsolete step back to "todo", which the spec doesn't allow. Building the response in the same transaction is also simpler and more correct than committing and reading again, and returning only an id was ceremony with no payoff. B's fixed file names, on the other hand, made it much easier to guess where code lives. The trade-off is that A's functions do a bit more in one place.
- **Agent's role:** I wrote the two architecture briefs. Claude ran two subagents in separate git worktrees without telling them they were being compared, then checked both, ran the same acceptance script against each and compared the results. I picked the hybrid based on its recommendation and asked for the file-naming change.
- **Commits:** `47d5d1e`
- **Looking back:**

### D5. Skill check questions are generated by the model, not taken from an existing dataset

- **When:** day 5
- **Area:** agent feature, data
- **Context:** A skill check needs a bank of questions for each skill and level. Some are multiple choice. Others are explain-back questions, which come with a rubric to grade the answer against. I had to decide where those questions come from.
- **Options considered:** Use an existing question dataset from the web, write the questions by hand, or have the model generate them from the topics in our skill graph and test each one before it is stored.
- **Choice:** The model generates them. An operator runs a command for a skill and level, the model drafts the questions, and each one has to pass a check before it goes into the bank. For a multiple-choice question, a second model call has to pick the right option. For an explain-back question, a strong reference answer has to pass the rubric and a weak one has to fail it.
- **Why:** I went through the public datasets by hand. None of them had rubrics, which the grading depends on, and the questions themselves were poor. The generated questions were clearly better, and they are written for our own skills, levels and topics instead of being mapped onto them. The trade-off is that filling the bank costs LLM calls and the quality depends on the model. That is why every question is checked automatically before it is stored, and why an operator can read the whole bank, keys and rubrics included, to review it.
- **Agent's role:** I compared the datasets with the generated questions myself and made the call. The agent built the generation and the checks and ran them against the real model, and I read the results.
- **Commits:** `b258842`
- **Looking back:**

### D6. Measure the grader with an offline eval before changing it

- **When:** day 6
- **Area:** agent feature, testing, tooling
- **Context:** The tests cover the code around the LLM using scripted models. Nothing told me whether the model itself grades well, so every change to the prompt, the model or its settings was a guess.
- **Options considered:** Adopt an eval framework, build a small harness of our own that calls the real grader, or keep reading traces by eye.
- **Choice:** Our own small harness, starting with the grader. It grades a fixed set of answers that were built to have known labels and then reviewed by a person. It also compares two runs on quality, cost and speed, and says whether a difference is more than noise.
- **Why:** The grader is the call that decides a verdict. The numbers that matter here are how often a criterion is wrongly marked as met, and whether grading the same answer twice gives the same result. Both are specific to this service and easy to compute ourselves. Calling the real grader means the eval measures what ships. The trade-off is that the answers are clear-cut on purpose, so that their labels aren't a matter of opinion. That makes the set better at catching a grader that got worse than at ranking two good ones.
- **Agent's role:** I limited the scope to the grader and decided that the agent writes the labelled answers and I review them. The agent built the harness, drafted the questions with our own generator and wrote the answers. I approved the answers before any scoring run, and I approved the paid runs once a small pilot had shown what they would cost.
- **Commits:** `48903f9`
- **Looking back:**

## Anything else

Optional: known limitations, shortcuts you took because of the five-day window, or what you'd build next.
