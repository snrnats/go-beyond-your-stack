# API: shape and endpoints

Status: draft · Terms in **bold** are defined in [GLOSSARY.md](../../GLOSSARY.md). Rule ids (P1, G2, C7, V16…) point to [core-capabilities.md](core-capabilities.md).

This document fixes the *shape* of the API: who calls it, how it is sliced, and which endpoints each slice has. Request and response payloads are only named here. They are defined in the data contract, which comes next.

---

## 1. Where this API sits

This is an **internal** API for skills, goals and AI-graded skill checks. It runs alongside other internal APIs, such as the one that manages users, and is called by trusted services (an app backend, operator tooling), never directly by a browser.

- **Users live elsewhere.** The user API creates, names, authenticates and deletes **Users**. This API never does. It only keeps learning data per user: **Skill Entries**, **Goals** with their **Learning Paths**, **Attempts** and **Verifications**.
- **User id.** Every user-specific resource is keyed by `userId`, an opaque string issued by the user API. This API doesn't parse it, generate it or check it against the user API.
- **Implicit start.** There is no "create user" call. Data for a `userId` appears on its first write. Reading a `userId` that has no data returns an empty list, not `404`, because "never seen" and "has nothing yet" are the same thing here.
- **Erasure.** When the user API deletes a user, its caller erases that user's data here with one `DELETE` per slice (see [§3](#3-feature-slices)). Nothing else removes a user's data.
- **Trust.** Authentication and per-user authorization happen before a request reaches this API. A caller that passes a `userId` is trusted to act for that user. Operator endpoints have their own paths so the gateway can restrict them to operator callers.

## 2. Conventions

- **Slices.** The API has three feature slices: user skills, user goals and user skill checks. Each slice owns one root without a user id, for data shared by every user (`/skills`, `/goals`, `/skill-checks/…`), and one root per user (`/users/{userId}/skills`, `…/goals`, `…/skill-checks`). Endpoints are granular, so a caller fetches only what it shows.
- **Resources and operations.** Resources are nouns. Anything the user *does* to a step or a check is a named domain operation (`POST …/complete`), so each call reads as the action.
- **Async.** Only question generation and **Attempt** grading call the LLM. They return `202 Accepted`, and the client follows the resource they name. Every other call is synchronous.
- **Path Diff.** Every write that triggers a recalculation (C5, C9) returns the updated goal and its **Path Diff** (C11) as `diff`. `diff` is `null` when nothing changed.
- **Archived goals** are read-only. Writes to them are rejected.
- **Still open** before anyone builds it: versioning, the `userId` format.

### 2.1 Idempotency keys

Creating calls that are expensive or have side effects on repeat take an `Idempotency-Key` header, following the IETF draft [The Idempotency-Key HTTP Header Field](https://datatracker.ietf.org/doc/draft-ietf-httpapi-idempotency-key-header/). Those endpoints are marked `idempotent` in §3:

| Endpoint | What a blind retry would do |
|---|---|
| `POST /users/{userId}/goals` | archive the goal the first call just made (P4) |
| `POST /users/{userId}/skill-checks` | abandon the attempt the first call opened and serve other questions (V8) |
| `POST /users/{userId}/skill-checks/{checkId}/submit` | get `409 skill-check-closed` instead of the `202` the first call earned |
| `POST /skill-checks/question-generations` | start a second generation and pay for its LLM calls twice |

- **Header.** The value is a Structured Field String, e.g. `Idempotency-Key: "8e03978e-40d5-43e8-bc93-6894a57f9324"`. Clients should use a UUID v4. On these endpoints the header is required.
- **Scope.** A key is unique per endpoint and, on user endpoints, per `userId`.
- **Fingerprint.** The service stores a fingerprint of the request (method, path and body) with the key.
- **Replay.** A repeated request with the same key and fingerprint returns the stored response, status and body, without doing the work again. Requests that fail validation (`400`, `422`) aren't stored, so a corrected request can reuse the key.
- **Expiry.** Keys expire 24 hours after the first request. After that the key is unknown and the request is handled as new.
- **Errors**, as Problem Details (§2.3):
  - `400 idempotency-key-missing`: the header is absent or isn't a valid String.
  - `422 idempotency-key-reused`: the key was already used with a different fingerprint.
  - `409 idempotency-key-in-flight`: the first request with this key is still being processed. Retry later.

### 2.2 Pagination

Lists that grow without bound are paginated with an opaque cursor: `GET /users/{userId}/skill-checks` and `GET /skill-checks/questions`, marked `paginated` in §3. Every other list is bounded by the Skill Graph or by one user's goals and is returned whole.

- **Request.** `limit` (default 20, at most 100) and `cursor`. Leave `cursor` out for the first page.
- **Response.** `{items, nextCursor}`. `nextCursor` is `null` on the last page. Pass it unchanged as `cursor` to get the next page.
- **Order.** Stable and keyset-based, so items written between page requests don't shift or repeat pages. Skill-check history is newest first (start time, then id). Questions are by id.
- **Filters** (`skill`, `level`, `kind`) are part of the cursor. Sending a cursor with different filters, or a cursor that is malformed or expired, gives `400 invalid-cursor`.
- **Totals** that don't depend on the page, such as the question counts per skill, level and kind, are returned with every page and cover the whole filtered set.

### 2.3 Errors

Every error response is a Problem Details object as defined in [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457), with media type `application/problem+json`:

- `type`: a URI that identifies the problem, ending in the problem code used in this document (e.g. `…/problems/skip-limit`). The base URI is fixed in the data contract.
- `title`: a short summary that is the same for every occurrence of that `type`.
- `status`: the HTTP status code.
- `detail`: what went wrong in this occurrence.
- `instance`: the request path.
- Extension members, per problem, named below.

Statuses and problem codes:

- `400` for a request that can't be read: malformed JSON, a missing or invalid header, an invalid query parameter or cursor.
- `404 not-found` for an unknown id inside a user's data (goal, step, skill check) or in the Skill Graph, and `404 no-active-goal` when `current` is used and the user has none.
- `422 validation-failed` for a readable request with invalid content: unknown skill or template id, level out of range, the same skill twice in one bulk update, malformed `userId`. It carries an `errors` extension listing every problem found, not only the first: `[{detail, pointer}]` for the body, where `pointer` is a JSON Pointer such as `/2/level`, or `[{detail, parameter}]` for a path or query parameter.
- `409` for a domain rule that refuses the change: `prerequisite-order` (L6, with a `constraint` extension naming the blocking increment), `skip-limit` (C2), `step-obsolete` (C6), `goal-archived`, `not-in-path` (V5), `no-questions` (V6), `skill-check-closed` (answers already submitted, or the check was abandoned).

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

### 3.1 User skills (§1, §2)

```
GET    /skills                                      skills with prerequisites and transfers; graph version and level names   §1
GET    /users/{userId}/skills                       the user's skill entries with source and current Verification; empty for a new userId   P1, P2
PATCH  /users/{userId}/skills                       [{skill, level, years}] → updated entries and diff   P2, P3, P5
DELETE /users/{userId}/skills                       erase all of the user's skill entries → 204     P6
```

The bulk update sets each listed skill and leaves unlisted skills as they are. Level 0 removes an entry. It's all or nothing: one invalid item rejects the whole request, and nothing is saved. A valid request recalculates the gap and the path once and returns a single **Path Diff**. It is a `PATCH` because a `PUT` on the collection would mean replacing it, deleting every skill not in the request.

"I already know it" (G3) is this `PATCH` with one item: the gap item's `requiredLevel`, or a level the user picks.

The user's active goal is not part of this slice. Read it from `GET /users/{userId}/goals/current`.

### 3.2 User goals (§1–§5)

`GET /goals` lists **Goal Templates**: the catalogue a user picks from. `/users/{userId}/goals` holds that user's own **Goals**, each made from a template. `{goalId}` is `current` for the active goal.

```
GET    /goals                                       Goal Templates with their Target Profiles      §1
POST   /users/{userId}/goals                        {templateId} → new active goal; the old one is archived   idempotent · P4, C12
GET    /users/{userId}/goals                        active and archived goals
GET    /users/{userId}/goals/{goalId}               the goal with its gap and path (see below)     §3, §4
DELETE /users/{userId}/goals                        erase all of the user's goals, active and archived, with their adjustments and paths → 204   P6

POST   /users/{userId}/goals/{goalId}/additions     {skill, level}                                 G1
DELETE /users/{userId}/goals/{goalId}/additions/{skillId}                                          G5
POST   /users/{userId}/goals/{goalId}/exclusions    {skill}                                        G2
DELETE /users/{userId}/goals/{goalId}/exclusions/{skillId}                                         G5

POST   /users/{userId}/goals/{goalId}/steps/{stepId}/complete   {note?}                            C1, C4
POST   /users/{userId}/goals/{goalId}/steps/{stepId}/skip                                          C2
POST   /users/{userId}/goals/{goalId}/steps/{stepId}/reopen                                        C3
POST   /users/{userId}/goals/{goalId}/steps/{stepId}/move       {after: stepId|null}               L6
GET    /users/{userId}/goals/{goalId}/next?minutes=20                                              C7, C8
```

A goal holds its gap and its path together:

- `gap`: the **Gap Items** (§3, "What a Gap Item reports"), the skills a transfer covers with their `reason`, and the goal's `additions` and `exclusions`.
- `steps`: in path order, each with its increment `(skill, level)`, Topic, `minutes`, state and completion source, and the increment's current **Verification**, if any.
- `prerequisiteGraph`: the effective **Prerequisites** among the skills this goal needs, so a client can work out which step moves L4 allows before it sends one. Same shape as the `nodes` and `prerequisites` sections of the Skill Graph file ([example](../example-skill-graph.json)):
  - `nodes`: `[{id, name}]`, every skill the goal demands (§3, step 1: target, additions and the prerequisites they pull in), minus its **Exclusions**.
  - `prerequisites`: `[{skill, requires, minLevel, reason?}]`, every Skill Graph prerequisite whose two skills are both in `nodes`. An edge to an excluded skill is left out, because an excluded skill counts as satisfied for ordering (G2).

  Together with each step's increment `(skill, level)`, this is all a client needs to apply L4. The service still checks every move and rejects a bad one with `409 prerequisite-order`.
- `revision` and `graphVersion` of the current **Path Revision**. `prerequisiteGraph` comes from that same graph version.

`next` returns the next step(s) within the budget, `overBudget`, the last completed step, and `daysSinceLastActivity`. That covers both "what's next" and **Resume**.

### 3.3 User skill checks (§6)

Each skill check is one **Attempt**. The **Question Bank** endpoints are for operators only.

```
POST   /users/{userId}/skill-checks                 {skill, level} → skill check + questions, no keys or rubrics   idempotent · V5–V8
POST   /users/{userId}/skill-checks/{checkId}/submit   {answers} → 202; status "grading"          idempotent · V9–V12, V20
GET    /users/{userId}/skill-checks/{checkId}       status, MC results, then criteria, score, verdict, and the Path Diff on a pass   V15–V17
GET    /users/{userId}/skill-checks?skill=&level=&limit=&cursor=   history: date, score, verdict, status   paginated · History
DELETE /users/{userId}/skill-checks                 erase all of the user's attempts with their logs, and their Verifications → 204   P6

POST   /skill-checks/question-generations           {skill, level, mc, eb} → 202 {generationId}   operator · idempotent · V2, V3
GET    /skill-checks/question-generations/{generationId}   status (running, done), then the report {requested, stored, rejected, errors}   operator · V4
GET    /skill-checks/questions?skill=&level=&kind=&limit=&cursor=   questions with keys and rubrics; counts per skill, level and kind   operator · paginated · V4
```

A skill check needs the increment in the user's current path (V5), so a user with no active goal gets `409 not-in-path`.

### 3.4 Erasing a user

Each slice erases only its own data, so erasing a user takes three calls. In this order nothing is recalculated on the way: skill checks first (pending attempts stop being regraded), then goals, then skills. Every erase is idempotent: erasing a slice with no data also returns `204`, so a caller that fails partway can simply repeat all three. A later write with the same `userId` starts from empty.

## 4. Assumptions (please confirm)

1. The user API never reuses a `userId`, so data left under an old id can't leak to a new user.
2. Erasure is a set of direct calls from whoever handles user deletion. Subscribing to a "user deleted" event is left for later.
3. Erasure removes attempt logs too, rather than keeping them anonymised for tuning the weights and the Pass Mark.
4. Operator endpoints carry no user id. Who the operator is, if needed, is the gateway's concern.
