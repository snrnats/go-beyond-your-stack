# Go Beyond Your Stack

A service that takes a developer's current skills and a goal and returns a personal learning path they can work through step by step.

## Skill graph

**Skill**:
A named technology, language, tool or discipline that a developer can know at some **Level** (e.g. TypeScript, Docker, SQL). The unit of the **Skill Graph**.
_Avoid_: Technology, competency, topic

**Skill Graph**:
The curated, versioned catalogue of every **Skill**, the **Prerequisite** and **Transfer** relations between them, and their **Topics**.
_Avoid_: Skill tree, taxonomy, ontology

**Level**:
How well a developer knows a **Skill**, on an ordinal scale: 0 None, 1 Basic, 2 Intermediate, 3 Advanced, 4 Expert. Each level has a short description of what a developer at that level can do; the **Skill Graph** holds the text.
_Avoid_: Proficiency, rating, score

**Prerequisite**:
A relation saying one **Skill** requires another **Skill** at a minimum **Level** before it can be learned.
_Avoid_: Dependency, requirement

**Transfer**:
A relation saying knowledge of one **Skill** carries over to another, with a strength of partial or strong, so the second needs less learning. A transfer shortens learning; it never by itself makes a **Skill** known.
_Avoid_: Equivalence, mapping, similarity

**Topic**:
A curated piece of a **Skill** at a given **Level**, sized to fit a short sitting (about 15–25 minutes).
_Avoid_: Lesson, chapter, unit

## Profile and goal

**User**:
A developer whose learning data the service keeps. Users are created, identified and deleted outside the service; it knows a **User** only by the id it is given.
_Avoid_: Learner, account, member

**Skill Profile**:
A **User**'s stated **Skill Entries** plus their one active **Goal**.
_Avoid_: CV, resume, user profile

**Skill Entry**:
One **Skill** in a **Skill Profile**, with the **User**'s stated **Level** and years of experience in it.
_Avoid_: User skill, competency

**Goal**:
What a **User** wants to reach: a role, a project or a new stack. Each kind resolves to a **Target Profile**. A **Skill Profile** has at most one active **Goal**; replaced goals are archived.
_Avoid_: Objective, target, aim

**Goal Template**:
A curated, named **Goal** (e.g. "Backend Node.js engineer") with a predefined **Target Profile**, chosen from a catalogue.
_Avoid_: Preset, role definition

**Target Profile**:
The set of **Skills** and required **Levels** that reaching a **Goal** demands.
_Avoid_: Requirements, job profile

## Gap

**Gap**:
The list of **Gap Items** between a **User**'s **Skill Profile** and their **Goal**'s **Target Profile**, after **Goal Adjustments**.
_Avoid_: Skill gap report, missing skills

**Gap Item**:
A **Skill** whose **Effective Level** is below the **Level** the **Goal** requires, either directly in the **Target Profile** or through a **Prerequisite** of it.
_Avoid_: Missing skill, deficit

**Effective Level**:
The **Level** the service counts a **User** as having in a **Skill**: the higher of their stated **Level** and the assumed level a **Transfer** credits from a **Skill** they already know. The assumed level is always derived, never stored in the **Skill Profile**.
_Avoid_: Real level, computed level, transferred level

**Covered Skill**:
A **Skill** the **Goal** requires where a **Transfer** closes or shortens the **Gap**, so the **User** learns fewer **Levels** of it, or none. It answers "what can I skip because I already know it from another language".
_Avoid_: Skipped skill (a **Skip** is a choice about one **Step**)

**Goal Adjustment**:
A choice a **User** has made about their **Gap**, kept on the **Goal**: an **Addition** of a **Skill** at a **Level** to what the **Goal** requires, or an **Exclusion** of a **Gap Item** as not needed. A **Skill** has at most one **Goal Adjustment** per **Goal**. Saying "I already know it" is not a **Goal Adjustment**; it updates the **Skill Entry**.
_Avoid_: Gap adjustment, override, customization

## Learning path

**Learning Path**:
The ordered sequence of **Steps** that closes a **Goal**'s **Gap**. Each recalculation gives it a new revision number.
_Avoid_: Plan, roadmap, curriculum

**Skill Increment**:
Raising one **Skill** from one **Level** to the next, as part of a **Learning Path**. Made of one or more **Steps**.
_Avoid_: Milestone, module

**Step**:
One item of a **Learning Path**: working through one **Topic**, or, where a **Skill** has no **Topics** yet, one placeholder for its whole **Skill Increment**. A **Step** is `todo`, `done`, `skipped` or `obsolete`; an obsolete step is one not yet done whose **Gap Item** disappeared when the path was recalculated, kept for history but no longer in the order.
_Avoid_: Task, lesson, item

## Progress

**Completion**:
A **Step** marked done. Its source is `user` when the **User** reports it, which needs no evidence, or `check` when a passed **Skill Check** marked the increment's remaining **Steps** done. When every **Step** of a **Skill Increment** is done or skipped, the **Skill Entry** rises to the increment's target **Level**; undoing a **Completion** never lowers it.
_Avoid_: Verification, pass, check-off, test-out

**Skip**:
A **User**'s choice not to do a **Step** while still counting its **Skill Increment** towards being finished. Limited to a small share of each **Skill Increment**'s **Steps**.
_Avoid_: Exclusion (which removes a whole **Gap Item**), Covered Skill (which a **Transfer** makes unnecessary)

## Skill check

**Skill Check**:
The agent feature: an optional, AI-graded self-evaluation, a proof of skill, that a **User** takes for one **Skill Increment** in their **Learning Path**. One **Skill Check** is one sitting: the **Questions** served, the **User**'s answers, their scores, and a pass or fail. A **User** may take any number of them for the same increment, and **Completion** never depends on one. While the LLM is unavailable a submitted **Skill Check** is `pending`: its answers are saved and the service regrades it by itself.
_Avoid_: Attempt, Proof-of-Skill Checker, test, quiz, assessment

**Verification**:
The record that a **User** passed a **Skill Check** for a **Skill** at a **Level**. Belongs to the **User**, **Skill** and **Level**, not to a **Learning Path**; a later failed **Skill Check** never removes it.
_Avoid_: Certificate, badge, proof

**Question**:
One item of a **Skill Check**: either multiple choice, whose wrong options each name the misconception they stand for, shown to the **User** who chooses one, or explain-back, a free-text answer graded against a **Rubric**.
_Avoid_: Item, exercise, task

**Rubric**:
The 3–5 single-idea **Criteria** an explain-back **Question** is graded against.
_Avoid_: Marking scheme, answer key

**Criterion**:
One single idea in a **Rubric**, worth points. Graded as met, with evidence: a quote from the **User**'s own answer that must really appear in it; or not met, with a reason shown to the **User**.
_Avoid_: Rubric item, check point

**Question Bank**:
The validated **Questions** kept per **Skill** and **Level**, from which **Skill Checks** are assembled. Only operators fill it.
_Avoid_: Item bank, question pool
