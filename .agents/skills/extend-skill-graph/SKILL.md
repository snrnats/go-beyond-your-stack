---
name: extend-skill-graph
description: Extend or refine the curated Skill Graph (skills, prerequisites, transfers, goal templates, topics) and validate it. Use when adding skills or relations to the graph, writing Goal Templates or Topics, fixing graph data, or when asked to "extend", "refine" or "validate" the skill graph.
---

# Extend the Skill Graph

The **Skill Graph** is the curated, versioned data that every core capability reads (see `GLOSSARY.md` and `docs/specs/core-capabilities.md` §1). Default file: `docs/example-skill-graph.json`. The user may name a different one.

The service never edits the graph at runtime. This skill is the only way it changes.

## Workflow

1. **Read** the graph file and `GLOSSARY.md`. Use glossary terms exactly.
2. **Plan the change** and show it to the user as a short table before writing: what you're adding or changing, and why. If the request is vague ("make it better"), suggest 3–5 concrete improvements and let the user choose.
3. **Edit** the JSON, following the rules below.
4. **Bump `version`**: increment the trailing number (`example-2` → `example-3`), or follow the user's scheme.
5. **Validate**: `python3 -I .agents/skills/extend-skill-graph/validate.py <graph.json>`. Fix every error and run it again until it exits 0. Read the warnings and act on them.
6. **Report** what changed (counts per section) and any warning you left in deliberately.

## Sections and authoring rules

The full contract is in the spec, §1. These are the judgement calls the validator can't make for you.

### `nodes` — `{id, name}`
- Ids are stable and never reused or renumbered. If the user gives an id from an outside source, keep it. Otherwise use `max(id) + 1`.
- A **Skill** is something a developer can know at a **Level**: a language, framework, tool, platform or discipline. Fine-grained concepts ("closures") are **Topics**, not Skills.
- Before adding a node, check that it isn't a duplicate under another name ("React" vs "React.js").

### `prerequisites` — `{skill, requires, minLevel, reason?, _?}`
- Add a prerequisite only when the skill really **can't be learned** without the other one, not just when the two often appear together. Next.js needs React.js. Docker doesn't need Linux at Intermediate level.
- `minLevel` is usually 2 (Intermediate). Use 1 (Basic) when the basics are enough, and 3 only in rare cases.
- Keep prerequisites minimal. Don't add `A→C` when `A→B→C` already exists.
- `_` is a free-text label for humans, e.g. `"Next.js needs React.js"`.

### `transfers` — `{from, to, strength, reason, _?}`
- A **Transfer** means knowing `from` makes `to` noticeably cheaper to learn. Direction matters. Add the reverse edge separately only when it holds too.
- `strong`: the core mental model is the same and mostly the surface is new (JavaScript → TypeScript, Flask → FastAPI).
- `partial`: the concepts carry over but there's real new ground (Express.js → Nest.js).
- `reason` is shown to end users as the "why you can skip this" text. Write one specific sentence of 120 characters or less, naming what carries over and what's new.

### `goalTemplates` — `{id, kind, name, target: [{skill, level}]}`
- `kind` is `role`, `project` or `stack`. `id` is a kebab-case slug.
- Keep the target small, around 4–10 skills. Prerequisites are pulled in automatically, so list only the skills the goal itself names.
- A `stack` goal ("Python dev → Go") should list the destination skills only. The starting stack belongs in the user's profile, not in the goal.

### `topics` — `{id, skill, level, order, title, minutes, summary?, resources?}`
- A **Topic** at `level` L teaches the move from L−1 to L for that skill. `minutes` must be 15–25, so it fits a short sitting.
- `id` is a kebab-case slug, unique across the file, e.g. `typescript-3-generics`.
- `order` starts at 1 within each `(skill, level)` and has no gaps.
- Aim for 3–8 Topics per `(skill, level)`. A Skill Increment with 5 or more Topics allows a Skip (spec C2), so leaving an increment small is a real design choice.
- `resources` is optional: `[{title, url}]`, official docs first. Never invent URLs. Leave the field out if you aren't sure.

## Don'ts

- Don't depend on any outside source's file format. When the user supplies a list of skills from somewhere else, take the names and ids from it and write them in this graph's format.
- Don't remove a node that a goal, topic or relation still refers to. Remove the references first, and tell the user.
- Don't put implementation or UI concerns into the graph.
