"""End-to-end smoke: one user's journey across the slices, on the real example graph."""

from tests.api.helpers import (
    assert_problem,
    change_step,
    goals_url,
    item_skills,
    new_goal,
    set_skills,
)

# Skill ids on the example graph (docs/example-skill-graph.json).
JAVASCRIPT, TYPESCRIPT, EXPRESS = 7, 26, 49


def test_skills_goal_progress_and_erasure(example_client, user_id):
    client = example_client
    # A JavaScript developer who knows some Express.js wants to become a backend Node.js engineer.
    set_skills(client, user_id, (JAVASCRIPT, 3), (EXPRESS, 2))
    goal = new_goal(client, user_id, "backend-nodejs-engineer")

    # Strong JavaScript transfer: TypeScript is assumed at 2, so only its 2 -> 3 increment is left.
    typescript = next(i for i in goal["gap"]["items"] if i["skill"] == TYPESCRIPT)
    assert (typescript["assumedLevel"], typescript["requiredLevel"]) == (2, 3)
    typescript_steps = [s for s in goal["steps"] if s["skill"] == TYPESCRIPT]
    assert typescript_steps
    assert {s["level"] for s in typescript_steps} == {3}

    # Twenty minutes today: one step that fits.
    today = client.get(goals_url(user_id, "current", "next"), params={"minutes": 20}).json()
    assert len(today["steps"]) == 1
    assert not today["overBudget"]

    # Working through TypeScript 3 raises the profile and takes TypeScript out of the gap.
    for step in typescript_steps:
        goal = change_step(client, user_id, step, "complete")
    skills = client.get(f"/users/{user_id}/skills").json()
    assert {"skill": TYPESCRIPT, "level": 3, "years": 0, "source": "path"} in skills
    assert TYPESCRIPT not in item_skills(goal)
    next_steps = client.get(goals_url(user_id, "current", "next")).json()["steps"]
    assert next_steps
    assert next_steps[0]["skill"] != TYPESCRIPT
    assert next_steps[0]["state"] == "todo"

    # The user is deleted upstream: everything here goes with them.
    assert client.delete(f"/users/{user_id}").status_code == 204
    assert client.get(f"/users/{user_id}/skills").json() == []
    assert client.get(goals_url(user_id)).json() == []
    assert_problem(client.get(goals_url(user_id, "current")), 404, "no-active-goal")
