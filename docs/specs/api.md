# API: shape and endpoints

Status: draft · Terms in **bold** are defined in [GLOSSARY.md](../../GLOSSARY.md). Rule ids (P1, G2, C7, V16…) point to [core-capabilities.md](core-capabilities.md).

This document fixes the *shape* of the API: who calls it, how it is sliced, and which endpoints each slice has. Request and response payloads are only named here. They are defined in the data contract, which comes next.

---

## 1. Where this API sits

This is an **internal** API for skills, goals and AI-graded skill checks. It runs alongside other internal APIs, such as the one that manages users, and is called by trusted services (an app backend, operator tooling), never directly by a browser.

- **Users live elsewhere.** The user API creates, names, authenticates and deletes **Users**. This API never does. It only keeps learning data per user: **Skill Entries**, **Goals** with their **Learning Paths**, **Skill Checks** and **Verifications**.
- **User id.** Every user-specific resource is keyed by `userId`, an opaque string issued by the user API. This API doesn't parse it, generate it or check it against the user API.
- **Implicit start.** There is no "create user" call. Data for a `userId` appears on its first write. Reading a `userId` that has no data returns an empty list, not `404`, because "never seen" and "has nothing yet" are the same thing here.
- **Erasure.** When the user API deletes a user, its caller erases that user's data here with one `DELETE` (see [§3.5](#35-erasing-a-user)). Nothing else removes a user's data.
- **Trust.** Authentication and per-user authorization happen before a request reaches this API. A caller that passes a `userId` is trusted to act for that user. Operator endpoints have their own paths so the gateway can restrict them to operator callers.

## 2. Conventions

- **Slices.** The API has four feature slices: the skill graph, user skills, user goals and user skill checks. The skill graph slice holds only shared, read-only data (`/skill-graph`), and the other slices read the graph from it. Each user slice owns one root per user (`/users/{userId}/skills`, `…/goals`, `…/skill-checks`) and may own one root without a user id, for data shared by every user (`/goal-templates`, `/question-bank/…`). Endpoints are granular, so a caller fetches only what it shows.
- **Resources and operations.** Resources are nouns. Anything the user *does* to a step or a check is a named domain operation (`POST …/complete`), so each call reads as the action.
- **Async.** Only **Skill Check** grading calls the LLM from a request. It returns `202 Accepted`, and the client follows the resource it names. Every other call is synchronous. Question generation also calls the LLM, but it is not part of the API: an operator runs it as a command (§3.4).
- **Updated path.** Every goal write that triggers a recalculation (C5, C9) returns the updated goal, with its gap and path (C11). The exception is `PATCH /users/{userId}/skills`: it still recalculates the active goal, but returns only the user's skill entries. A caller that shows the goal reads it from `GET /users/{userId}/goals/current`.
- **Archived goals** are read-only. Writes to them are rejected.
- **No idempotency keys.** Creating calls aren't protected against blind retries. A caller that retries after a lost response may repeat the operation, e.g. archive the goal the first call just created (P4) or abandon the skill check it opened (V8). A caller that isn't sure whether a call went through reads the state first.
- **`userId` format.** 1 to 64 characters, each one of `A–Z a–z 0–9 . _ ~ -` (URL-safe without escaping). Any other `userId` gets `422 validation-failed` with `errors: [{detail, parameter: "userId"}]`.
- **Still open** before anyone builds it: versioning.

### 2.1 Pagination

Lists that grow without bound are paginated with an opaque cursor: `GET /users/{userId}/skill-checks` and `GET /question-bank/questions`, marked `paginated` in §3. Every other list is bounded by the Skill Graph or by one user's goals and is returned whole.

- **Request.** `limit` (default 20, at most 100) and `cursor`. Leave `cursor` out for the first page.
- **Response.** `{items, nextCursor}`. `nextCursor` is `null` on the last page. Pass it unchanged as `cursor` to get the next page.
- **Order.** Stable and keyset-based, so items written between page requests don't shift or repeat pages. Skill-check history is newest first (start time, then id). Questions are newest first too (time stored, then id).
- **Filters** (`skill`, `level`, `kind`) are part of the cursor. Sending a cursor with different filters, or a malformed cursor, gives `400 invalid-cursor`. Cursors don't expire. A filter value that matches nothing, such as a skill that isn't in the Skill Graph, gives an empty page, so skill checks for a skill that later left the graph stay listable.
- **Totals** are not part of a page. The question counts per skill, level and kind have their own endpoint (§3.4).

### 2.2 Errors

Every error response is a Problem Details object as defined in [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457), with media type `application/problem+json`:

- `type`: a URI that identifies the problem, ending in the problem code used in this document (e.g. `…/problems/skip-limit`). The base URI is fixed in the data contract.
- `title`: a short summary that is the same for every occurrence of that `type`.
- `status`: the HTTP status code.
- `detail`: what went wrong in this occurrence.
- `instance`: the request path.
- Extension members, per problem, named below.

Statuses and problem codes:

- `400` for a request that can't be read: malformed JSON, or an invalid cursor (`invalid-cursor`). An invalid query or path parameter is `422 validation-failed`.
- `404 not-found` for an unknown id inside a user's data (goal, step, skill check) or in the Skill Graph, and `404 no-active-goal` when `current` is used and the user has none.
- `422 validation-failed` for a readable request with invalid content: unknown skill or template id, level out of range, the same skill twice in one bulk update, malformed `userId`. It carries an `errors` extension listing every problem found, not only the first: `[{detail, pointer}]` for the body, where `pointer` is a JSON Pointer such as `/2/level`, or `[{detail, parameter}]` for a path or query parameter.
- `409` for a domain rule that refuses the change: `skip-limit` (C2), `step-obsolete` (C6), `invalid-step-transition` (a step change its state doesn't allow, e.g. completing a skipped step), `goal-archived`, `not-in-path` (V5), `no-questions` (V6), `skill-check-closed` (answers already submitted, or the check was abandoned).

Example:

```http
HTTP/1.1 422 Unprocessable Content
Content-Type: application/problem+json

{
  "type": "…/problems/validation-failed",
  "title": "The request has invalid content",
  "status": 422,
  "detail": "2 skill entries are invalid",
  "instance": "/users/u-123/skills",
  "errors": [
    {"pointer": "/0/skill", "detail": "Unknown skill id 9999"},
    {"pointer": "/1/level", "detail": "Level must be 0–4"}
  ]
}
```

## 3. Feature slices

### 3.1 Skill graph (§1)

The curated **Skill Graph**, the same for every user. It is loaded at startup and never changes while the service runs, so this slice only reads. Every other slice uses the graph through it, and it depends on no other slice.

```
GET    /skill-graph                                 skills with prerequisites and transfers; graph version and level names   §1
```

### 3.2 User skills (§2)

```
GET    /users/{userId}/skills                       the user's skill entries with source and current Verification; empty for a new userId   P1, P2
PATCH  /users/{userId}/skills                       [{skill, level, years?}] → the user's updated skill entries   P2, P3, P5
```

The bulk update sets each listed skill and leaves unlisted skills as they are. Level 0 removes an entry. `years` (0–80) is optional: left out, an existing entry keeps its years and a new one starts at 0. It's all or nothing: one invalid item rejects the whole request, and nothing is saved. A valid request recalculates the gap and the path once and returns the user's updated skill entries, the same shape as the `GET`. It doesn't return the goal: read it from `GET /users/{userId}/goals/current`. It is a `PATCH` because a `PUT` on the collection would mean replacing it, deleting every skill not in the request.

"I already know it" (G3) is this `PATCH` with one item: the gap item's `requiredLevel`, or a level the user picks.

The user's active goal is not part of this slice. Read it from `GET /users/{userId}/goals/current`.

### 3.3 User goals (§1–§5)

`GET /goal-templates` lists **Goal Templates**: the catalogue a user picks from. `/users/{userId}/goals` holds that user's own **Goals**, each made from a template. `{goalId}` is `current` for the active goal.

```
GET    /goal-templates                              Goal Templates with their Target Profiles      §1
POST   /users/{userId}/goals                        {templateId} → new active goal; the old one is archived   P4, C12
GET    /users/{userId}/goals                        active and archived goals
GET    /users/{userId}/goals/{goalId}               the goal with its gap and path (see below)     §3, §4

PUT    /users/{userId}/goals/{goalId}/adjustments/{skillId}   {kind: addition|exclusion, level?}  G1, G2, G5
DELETE /users/{userId}/goals/{goalId}/adjustments/{skillId}                                       G5

POST   /users/{userId}/goals/{goalId}/steps/{stepId}/complete   {note?}                            C1, C4
POST   /users/{userId}/goals/{goalId}/steps/{stepId}/skip                                          C2
POST   /users/{userId}/goals/{goalId}/steps/{stepId}/reopen                                        C3
GET    /users/{userId}/goals/{goalId}/next?minutes=20                                              C7, C8
```

A goal holds its gap and its path together:

- `gap`: the **Gap Items** (§3, "What a Gap Item reports"), the **Covered Skills** with their transfer `reason`, and the goal's **Goal Adjustments**.
- `steps`: in path order, each with its increment `(skill, level)`, Topic, `minutes`, state and completion source, and the increment's current **Verification**, if any.
- `revision` and `graphVersion` of the current path (C10).

`next` returns the next step(s) within the budget, `overBudget`, the last completed step, and `daysSinceLastActivity`. That covers both "what's next" and the returning user (C8).

### 3.4 User skill checks (§6)

Each resource here is one **Skill Check**: one sitting for one increment. The **Question Bank** endpoints are for operators only, and they only read: an operator fills the bank with the `fill-question-bank` command, not through the API (V2–V4).

```
POST   /users/{userId}/skill-checks                 {skill, level} → 201; skill check + questions, no keys or rubrics   V5–V8
POST   /users/{userId}/skill-checks/{checkId}/submit   {answers} → 202; the skill check, status "grading"   V9–V12, V20
GET    /users/{userId}/skill-checks/{checkId}       status, MC results, then criteria, score and verdict   V15–V17
GET    /users/{userId}/skill-checks?skill=&level=&limit=&cursor=   history: date, score, verdict, status   paginated · History

GET    /question-bank/questions?skill=&level=&kind=&limit=&cursor=   questions with keys and rubrics, newest first   operator · paginated · V4
GET    /question-bank/counts                        [{skill, level, mc, eb}]: how many questions of each kind the bank holds per increment   operator · V4
```

```
fill-question-bank --skill ID --level N [--mc N] [--eb N]   prints the report {requested, stored, rejected, errors}   operator · V2–V4
```

A skill check needs the increment in the user's current path (V5), so a user with no active goal gets `409 not-in-path`. A pass marks steps done and can change the path (V16); the client reads the updated path from the goal.

### 3.5 Erasing a user

```
DELETE /users/{userId}                              erase all of the user's learning data → 204   P6
```

One call erases everything this API keeps for the user: skill entries, active and archived goals with their adjustments and paths, skill checks with their logs, and Verifications. Regrading of the user's pending skill checks stops with it: a grading job that finds its skill check gone ends without writing anything. Nothing is recalculated on the way. The erase is idempotent: erasing a user with no data also returns `204`, so a caller that fails can simply repeat it. A later write with the same `userId` starts from empty. This API still never creates or manages users; it only drops their learning data.

## 4. Assumptions (please confirm)

1. The user API never reuses a `userId`, so data left under an old id can't leak to a new user.
2. Erasure is a set of direct calls from whoever handles user deletion. Subscribing to a "user deleted" event is left for later.
3. Erasure removes skill check logs too, rather than keeping them anonymised for tuning the weights and the pass mark.
4. Operator endpoints carry no user id. Who the operator is, if needed, is the gateway's concern.
