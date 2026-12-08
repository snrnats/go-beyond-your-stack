"""End-to-end smoke: one user's journey across the slices, on the real example graph."""

from tests.api.helpers import (
    assert_problem,
    change_step,
    goals_url,
    item_skills,
    new_goal,
    run_queued_jobs,
    set_skills,
)

# Skill ids on the example graph (docs/example-skill-graph.json).
JAVASCRIPT, TYPESCRIPT, EXPRESS = 7, 26, 49


def test_skills_goal_progress_skill_check_and_erasure(example_client, fill_bank, user_id):
    client = example_client
    # A JavaScript developer who knows some Express.js wants to become a backend Node.js engineer.
    set_skills(client, user_id, (JAVASCRIPT, 3), (EXPRESS, 2))
    goal = new_goal(client, user_id, "backend-nodejs-engineer")

    # Strong JavaScript transfer: TypeScript is assumed at 2, so only its 2 -> 3 increment is left.
    typescript = next(i for i in goal["gap"]["items"] if i["skill"] == TYPESCRIPT)
    assert (typescript["assumedLevel"], typescript["requiredLevel"]) == (2, 3)
    typescript_steps = [s for s in goal["steps"] if s["skill"] == TYPESCRIPT]
    assert len(typescript_steps) > 1
    assert {s["level"] for s in typescript_steps} == {3}

    # Twenty minutes today: one step that fits.
    today = client.get(goals_url(user_id, "current", "next"), params={"minutes": 20}).json()
    assert len(today["steps"]) == 1
    assert not today["overBudget"]

    # They work through the first TypeScript 3 step, and then prove the rest in a skill check:
    # every MC answer right, and every explain-back answer good enough for the grader.
    change_step(client, user_id, typescript_steps[0], "complete")
    fill_bank(TYPESCRIPT, 3)
    checks = f"/users/{user_id}/skill-checks"
    check = client.post(checks, json={"skill": TYPESCRIPT, "level": 3}).json()
    answers = [
        {"question": question["id"], "option": 0}
        if question["kind"] == "mc"
        else {"question": question["id"], "text": "A generic type takes a type parameter."}
        for question in check["questions"]
    ]
    submitted = client.post(f"{checks}/{check['id']}/submit", json={"answers": answers})
    assert (submitted.status_code, submitted.json()["status"]) == (202, "grading")
    run_queued_jobs(client)
    graded = client.get(f"{checks}/{check['id']}").json()
    assert (graded["status"], graded["score"], graded["verdict"]) == ("graded", 1.0, "pass")

    # The pass finishes the increment: its steps are done, the profile is raised and verified,
    # and TypeScript is out of the gap.
    goal = client.get(goals_url(user_id, "current")).json()
    typescript_steps = [s for s in goal["steps"] if s["skill"] == TYPESCRIPT]
    assert [s["state"] for s in typescript_steps] == ["done"] * len(typescript_steps)
    assert [s["completion"]["source"] for s in typescript_steps][:2] == ["user", "check"]
    assert all(s["verified"] for s in typescript_steps)
    skills = client.get(f"/users/{user_id}/skills").json()
    assert {
        "skill": TYPESCRIPT,
        "level": 3,
        "years": 0,
        "source": "path",
        "verifiedLevel": 3,
    } in skills
    assert TYPESCRIPT not in item_skills(goal)
    next_steps = client.get(goals_url(user_id, "current", "next")).json()["steps"]
    assert next_steps
    assert next_steps[0]["skill"] != TYPESCRIPT
    assert next_steps[0]["state"] == "todo"

    # The user is deleted upstream: everything here goes with them.
    assert client.delete(f"/users/{user_id}").status_code == 204
    assert client.get(f"/users/{user_id}/skills").json() == []
    assert client.get(goals_url(user_id)).json() == []
    assert client.get(checks).json() == {"items": [], "nextCursor": None}
    assert_problem(client.get(f"{checks}/{check['id']}"), 404, "not-found")
    assert_problem(client.get(goals_url(user_id, "current")), 404, "no-active-goal")
