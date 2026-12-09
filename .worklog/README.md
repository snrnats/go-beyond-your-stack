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
| Coding agent(s) and model(s) | Claude Code Opus 5.5 |
| LLM used in the agent feature | |
| Extensions built, if any | |

## Decisions

Copy the block below once per decision.

### D1. Skills have no hierarchy: only prerequisite and transfer edges

- **When:** day 2
- **Area:** data
- **Context:** the source skill list (`docs/simplified-proxify-skills.json`) has a `parent_id` on every skill. We had to decide whether the skill graph keeps it.
- **Options considered:** keep `parent_id` as a hierarchy; turn it into prerequisite edges; keep it only as a display category; drop it.
- **Choice:** drop it. A skill relates to other skills in only two ways: a *prerequisite* (needs skill X at level N or higher) and a *transfer* (knowing X makes Y cheaper to learn, partial or strong).
- **Why:** `parent_id` mixes several meanings: "built on" (Next.js → Node.js), "category" (Bootstrap → CSS, Jira → Project Management) and "tool for" (Jest → JavaScript). Gap analysis, path order and "what to skip" all come from prerequisites and transfers, so nothing needs the hierarchy, and keeping it invites guessing levels from it. Trade-off: no ready-made grouping for browsing skills. If we need that, we add a presentation-only category tag that the logic never reads.
- **Agent's role:** I asked the agent to build an example graph from the source list. It kept `parent_id` as `categoryId` and pointed out that the field mixes meanings. I then asked whether we need it at all, agreed with its recommendation to drop it, and had it remove the field from `docs/example-skill-graph.json`.
- **Commits:** 232e7569567f09f81a613aedfbf26181b40debe4
- **Looking back:**

### D2. Refine the vague hackathon service description into a spec and glossary first, and choose an AI feature that provides real user value

- **When:** day 3
- **Area:** product design
- **Context:** the hackathon description of the "Go Beyond Your Stack" service was vague. It also suggested "an agent that argues with you about the order of the steps" as an AI feature, but provided no details on how it should work.
- **Options considered:** start coding and let the design emerge, or refine the requirements first. For the AI feature, either implement an agent that argues about the order of the steps or choose a different feature that delivers real value to users.
- **Choice:** explored alternative AI feature ideas using /product-management:brainstorm (Claude plugin) and chose the Proof-of-Skill Checker. It's an optional, AI-generated and AI-graded assessment for a single Skill Increment. The code determines the verdict and validates the evidence. A passing result verifies the skill level and completes the remaining steps. The feature also continues to work when the LLM fails.
Then, I refined the product spec through a structured interview (/grill-with-docs). The result was a single, stack-agnostic spec, docs/specs/core-capabilities.md, covering rules, edge cases, acceptance criteria, and a draft API, plus GLOSSARY.md.
- **Why:** implementation is relatively easy with coding agents today. The hackathon service description was too vague to implement reliably. Refining the glossary and requirements was the best investment in building a service I could control, rather than letting a coding agent make product decisions for me.
- **Agent's role:** the agent conducted the interview, proposed a default answer for each question, and wrote the spec and glossary. I chose the Proof-of-Skill Checker over the originally suggested feature and overrode many of the agent's default answers.
- **Commits:** 458b219bf84fc14984356d8623b4ee197ecf8e1d
- **Looking back:**

### D3. Data storage

- **When:** day 4
- **Area:** data, architecture
- **Context:** the service needs to store users' skills, goals, learning paths and skill checks. Several writes must be all or nothing, for example recalculating a path or erasing a user.
- **Options considered:** PostgreSQL, SQLite or MongoDB. I had the agent design the same data for both PostgreSQL and MongoDB to see which fits better and copes better with product changes.
- **Choice:** PostgreSQL, using `jsonb` for the parts that are really documents, such as Rubrics and grading results. A learning path is stored as plain tables with a revision number, and writes for one user take a row lock so they never step on each other.
- **Why:** this is an internal API that returns fine-grained data, and nothing in the spec needs the high volume where a document store would shine. Relational tables give more freedom as the product changes, while `jsonb` still covers the document-shaped data.
- **Agent's role:** the agent listed the architecture components with options, then designed and compared both schemas. I made the decision.
- **Commits:** 9b1061bc08649b843d6c680c6539da9e79e1362e
- **Looking back:**

### D4. API architecture: vertical slices, with business rules kept apart from the database

- **When:** day 4
- **Area:** architecture
- **Context:** before writing real code, I wanted to settle how the service is organised. Coding agents will write most of it, so the layout has to be easy for a person to follow and hard for an agent to get wrong.
- **Options considered:** I gave two agents the same first slice, "Skill profile", and a different architecture each. Both used vertical slices, one package per feature. Version A wrote each use case as one plain function: lock the user, load the data, run the business rules as pure functions, save, and return the response. It also modelled step states as an explicit state machine. Version B split each slice into commands and queries: a command saves and returns only an id, then a separate query builds the response.
- **Choice:** A's design, plus B's file naming. Every slice has the same few files named by role (`router`, `commands`, `queries`, `models`, `schemas`), and the business rules live in modules named after glossary terms, like `gap.py` and `path.py`.
- **Why:** both versions passed the same acceptance checks, so the choice came down to structure. With A's pure functions and state machine, agents get fast unit tests and can't make an illegal state change. That mattered in practice: B quietly brought an obsolete step back to "todo", which the spec doesn't allow. Building the response in the same transaction is also simpler and more correct than committing and reading again. Returning only an id was ceremony with no payoff. On the other hand, B's fixed file names made it much easier to guess where code lives. The trade-off is that A's functions do a bit more in one place.
- **Agent's role:** I wrote the two architecture briefs. Claude ran two subagents in separate git worktrees without telling them they were being compared, then checked both, ran the same acceptance script against each, and compared them. I picked the hybrid from its recommendation and asked for the file-naming change.
- **Commits:** 3435c2ac0dc3d2e4464db4b758096bc24fbc34ad
- **Looking back:**

### D5. Skill check questions are generated by the model, not taken from an existing dataset

- **When:** day 5
- **Area:** agent feature, data
- **Context:** a skill check needs a bank of questions for each skill and level: multiple-choice ones, and explain-back ones that come with a rubric to grade the answer against. We had to decide where those questions come from.
- **Options considered:** use an existing question dataset available online; write the questions by hand; have the model generate them from the topics in our skill graph and test each one before it is stored.
- **Choice:** the model generates them. An operator runs a command for a skill and level, the model drafts the questions, and each one must pass a check before it goes into the bank: a second model call has to pick the right option for a multiple-choice question, and for an explain-back question a strong reference answer has to pass its rubric while a weak one must not.
- **Why:** I reviewed the existing public datasets by hand. None of them had rubrics, which the grading depends on, and the quality of the questions was poor. The generated questions were clearly better, and they are written for our own skills, levels and topics instead of being mapped onto them. Trade-off: filling the bank costs LLM calls and the quality depends on the model, so questions are checked automatically before they are stored and an operator can read the whole bank, with keys and rubrics, to review it.
- **Agent's role:** I compared the datasets with generated questions myself and made the call. The agent built the generation and the checks, ran them against the real model, and I read the results.
- **Commits:** b25884233e0450ace9b3ee43b62e5774c28b90184cac7885999b6a1813b8152c
- **Looking back:**

### D6. Measure the grader with an offline eval before changing it

- **When:** day 6
- **Area:** agent feature, testing, tooling
- **Context:** the tests cover the code around the LLM with scripted models. Nothing told us whether the model itself grades well, so every change to the prompt, the model or its settings was a guess.
- **Options considered:** adopt an eval framework; build a small harness of our own that calls the real grader; keep reading traces by eye.
- **Choice:** our own small harness, for the grader first. It grades a fixed set of answers that were built to have known labels and reviewed by a person, and it compares two runs on quality, cost and speed, saying whether a difference is more than noise.
- **Why:** the grader is the call that decides a verdict. The numbers we care about, a criterion wrongly marked met and the same result when grading twice, are specific to us and easy to compute ourselves. Calling the real grader means we measure what ships. Trade-off: the answers are clear-cut on purpose so their labels aren't a matter of opinion, which makes the set better at catching a grader that got worse than at ranking two good ones.
- **Agent's role:** I set the scope to the grader and decided the agent writes the labelled answers and I review them. The agent built the harness, drafted the questions with our own generator and wrote the answers. I approved the answers before any scoring run, and the paid runs after a small pilot showed what they would cost.
- **Commits:** 48903f967b34599fd1d9e0c1dbd1807f3fe5d6e20cf6416f959bd5f1bd5f8ab6
- **Looking back:**

### D1. Title of the decision

- **When:** day 1, 2, 3, 4 or 5
- **Area:** for example architecture, data, testing, tooling, interface, agent setup
- **Context:** what problem or question you faced
- **Options considered:** the alternatives you weighed, at least two
- **Choice:** what you went with
- **Why:** the reasons, including trade-offs you accepted
- **Agent's role:** what you asked your coding agent to do here, and where you steered, corrected or overruled it
- **Commits:** short hashes of the commits tagged `Decision: D1`, filled in as you go
- **Looking back:** would you decide the same way? What would you change with more time?

---

### Example

*Delete this example before you submit.*

### D1. Use one shared formatter config instead of editor defaults

- **When:** day 2
- **Area:** tooling
- **Context:** files written by the agent and by me were formatted differently, which made diffs noisy.
- **Options considered:** rely on editor defaults; add a formatter with a config file in the repo.
- **Choice:** a formatter with a config file, run before every commit.
- **Why:** clean diffs make the agent's changes easier to review. Trade-off: one extra setup step.
- **Agent's role:** I asked the agent to add the config and reformat the repo, then checked that only whitespace changed.
- **Commits:** `a1b2c3d`, `e4f5a6b`
- **Looking back:** same choice. I'd set it up before the first commit next time.

## Anything else

Optional: known limitations, shortcuts you took because of the five-day window, or what you'd build next.
