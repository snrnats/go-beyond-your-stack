# Go Beyond Your Stack

A service that takes a developer's current skills and a goal and returns a personal learning path they can work through step by step.

## Skill graph

**Skill**:
A named technology, language, tool or discipline that a developer can know at some **Level** (e.g. TypeScript, Docker, SQL). The unit of the **Skill Graph**.
_Avoid_: Technology, competency, topic

**Skill Graph**:
The curated, versioned catalogue of every **Skill** and the **Prerequisite** and **Transfer** relations between them.
_Avoid_: Skill tree, taxonomy, ontology

**Level**:
How well a developer knows a **Skill**, on an ordinal scale: 0 None, 1 Aware, 2 Working, 3 Proficient, 4 Expert.
_Avoid_: Proficiency, rating, score

**Prerequisite**:
A relation saying one **Skill** requires another **Skill** at a minimum **Level** before it can be learned.
_Avoid_: Dependency, requirement

**Transfer**:
A relation saying knowledge of one **Skill** carries over to another, with a strength of partial or strong, so the second needs less learning. A transfer shortens learning; it never by itself makes a **Skill** known.
_Avoid_: Equivalence, mapping, similarity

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
The list of **Gap Items** between a **User**'s **Skill Profile** and their **Goal**'s **Target Profile**, after **Gap Adjustments**.
_Avoid_: Skill gap report, missing skills

**Gap Item**:
A **Skill** whose **Effective Level** is below the **Level** the **Goal** requires, either directly in the **Target Profile** or through a **Prerequisite** of it.
_Avoid_: Missing skill, deficit

**Assumed Level**:
The **Level** credited to a **Skill** because of a **Transfer** from a **Skill** the **User** already knows. Always derived, never stored in the **Skill Profile**.
_Avoid_: Transferred level, inferred level

**Effective Level**:
The higher of a **User**'s stated **Level** and **Assumed Level** for a **Skill**.
_Avoid_: Real level, computed level

**Gap Adjustment**:
A choice a **User** has made about their **Gap**, kept on the **Goal**: an **Addition** of a **Skill** to the target, or an **Exclusion** of a **Gap Item** as not needed. Saying "I already know it" is not a **Gap Adjustment**; it updates the **Skill Entry**.
_Avoid_: Override, customization

## Learning path

**Learning Path**:
The ordered sequence of **Steps** that closes a **Goal**'s **Gap**.
_Avoid_: Plan, roadmap, curriculum

**Skill Increment**:
Raising one **Skill** from one **Level** to the next, as part of a **Learning Path**. Made of one or more **Steps**.
_Avoid_: Milestone, module

**Topic**:
A curated piece of a **Skill** at a given **Level**, sized to fit a short sitting (about 15–25 minutes). Part of the **Skill Graph**.
_Avoid_: Lesson, chapter, unit

**Step**:
One item of a **Learning Path**: working through one **Topic**, or, where a **Skill** has no **Topics** yet, one placeholder for its whole **Skill Increment**.
_Avoid_: Task, lesson, item

## Progress

**Completion**:
A **User**'s own report that they finished a **Step**. Self-reported; it needs no evidence. When every **Step** of a **Skill Increment** is completed or skipped, the **Skill Entry** rises to the increment's target **Level**.
_Avoid_: Verification, pass, check-off

**Skip**:
A **User**'s choice not to do a **Step** while still counting its **Skill Increment** towards being finished. Limited to a small share of each **Skill Increment**'s **Steps**.
_Avoid_: Exclusion (which removes a whole **Gap Item**)

**Obsolete Step**:
A **Step** not yet done whose **Gap Item** disappeared when the **Learning Path** was recalculated. Kept for history, no longer in the order.
_Avoid_: Deleted step, removed step

**Path Revision**:
A numbered version of a **Learning Path**, made each time it is recalculated.
_Avoid_: Path version, snapshot

**Path Diff**:
What changed between two **Path Revisions**: **Steps** added, made obsolete or moved, and whether the next **Step** changed.
_Avoid_: Changelog, delta

**Resume**:
A summary for a returning **User**: the last completed **Step**, what comes next, and how long since they were last active.
_Avoid_: Catch-up, recap, streak

## Proof of skill

**Proof-of-Skill Checker**:
The agent feature: an optional, AI-graded self-evaluation a **User** may take for a **Skill Increment** in their **Learning Path**. **Completion** never depends on it.
_Avoid_: Verifier, exam, quiz

**Check**:
One sitting of the **Proof-of-Skill Checker** for one **Skill Increment**, made of **Questions** and ending in a score and a pass or fail.
_Avoid_: Test, quiz, assessment

**Attempt**:
One **User**'s answers to one **Check**, with their scores. A **User** may make any number of **Attempts** for the same **Skill Increment**.
_Avoid_: Try, submission, session

**Pending**:
An **Attempt** whose explain-back answers are saved but not yet graded because the LLM was unavailable; the service regrades it by itself, without the **User** answering or asking again.
_Avoid_: Failed, incomplete

**Verification**:
The record that a **User** passed a **Check** for a **Skill** at a **Level**. Belongs to the **User**, **Skill** and **Level**, not to a **Learning Path**; a later failed **Attempt** never removes it.
_Avoid_: Certificate, badge, proof

**Grading Review**:
An operator-facing flag on an **Attempt** whose grader output stayed invalid after one retry, meaning the grading pipeline needs attention. The affected **Criteria** count as not met.
_Avoid_: Error, failed grading

**Test-out**:
Marking a **Skill Increment**'s remaining **Steps** done because the **User** earned a **Verification** for it.
_Avoid_: Skip, auto-complete

**Question**:
One item of a **Check**: either multiple choice, whose wrong options each name a **Misconception**, or explain-back, a free-text answer graded against a **Rubric**.
_Avoid_: Item, exercise, task

**Rubric**:
The 3–5 single-idea **Criteria** an explain-back **Question** is graded against, each worth points.
_Avoid_: Marking scheme, answer key

**Evidence**:
A quote from the **User**'s own answer that shows a **Criterion** is met. A **Criterion** counts as met only if its **Evidence** really appears in the answer.
_Avoid_: Justification, citation

**Criterion**:
One single idea in a **Rubric**, worth points. Graded as met, with **Evidence**, or not met, with a reason shown to the **User**.
_Avoid_: Rubric item, check point

**Misconception**:
The wrong belief a multiple-choice distractor stands for, shown to the **User** when they choose it.
_Avoid_: Wrong answer explanation

**Question Bank**:
The validated **Questions** kept per **Skill** and **Level**, from which **Checks** are assembled. Only operators fill it.
_Avoid_: Item bank, question pool

**Check Length**:
How many **Questions** of each kind a **Check** has; one service-wide setting applies to every **User**.
_Avoid_: Preset, check size

**Pass Mark**:
The weighted score at or above which an **Attempt** passes.
_Avoid_: Threshold, cut-off
