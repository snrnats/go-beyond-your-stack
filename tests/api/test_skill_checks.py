from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from procrastinate.testing import InMemoryConnector

from go_beyond_your_stack.clock import utc_now
from go_beyond_your_stack.skill_checks.tasks import GRADE_SKILL_CHECK
from tests.api.helpers import (
    NOW,
    assert_problem,
    goals_url,
    new_goal,
    run_queued_jobs,
    set_skills,
    start,
)
from tests.grader_models import all_met, judging, met, none_met, not_met, scripted
from tests.question_bank import check_graph_data

# The graph of `check_graph_data`: "check-goal" puts `skill` 1 and 2 and `other_skill` 1 in the
# path. The check length is the default, 2 MC + 3 EB, unless a test says otherwise. In a bank of
# `fill_bank`, option 0 of an MC question is the correct one, and a Rubric has the Criteria K1
# (2 points), K2 and K3 (1 point each).
STARTED_AT = "2026-12-08T10:00:00Z"
OPTIONS = ["Option 0", "Option 1", "Option 2", "Option 3"]
EXPLAINED = "It hashes the key to find the bucket."
UNGRADED = {"score": None, "verdict": None}
NO_RESULT = {"result": None}


@pytest.fixture
def graph_data() -> dict:
    """A Skill Graph of this test's own two skills (see `check_graph_data`)."""
    return check_graph_data()


@pytest.fixture
def skill(graph_data) -> int:
    """The skill "check-goal" targets at level 2."""
    return graph_data["nodes"][0]["id"]


@pytest.fixture
def other_skill(graph_data) -> int:
    """The skill "check-goal" targets at level 1."""
    return graph_data["nodes"][1]["id"]


def checks_url(user_id: str, *path: object) -> str:
    return "/".join([f"/users/{user_id}/skill-checks", *map(str, path)])


def start_check(client, user_id, skill: int, level: int = 1) -> dict:
    response = client.post(checks_url(user_id), json={"skill": skill, "level": level})
    assert response.status_code == 201
    return response.json()


def history(client, user_id, **params) -> dict:
    response = client.get(checks_url(user_id), params=params)
    assert response.status_code == 200
    return response.json()


def read(client, user_id, check: dict) -> dict:
    response = client.get(checks_url(user_id, check["id"]))
    assert response.status_code == 200
    return response.json()


def answers_to(check: dict, *, option: int | None = 0, text: str | None = EXPLAINED) -> list:
    """An answer to every question of the check: `option` for the MC ones, `text` for the EB
    ones. None leaves that kind unanswered."""
    answers = []
    for question in check["questions"]:
        if question["kind"] == "mc" and option is not None:
            answers.append({"question": question["id"], "option": option})
        if question["kind"] == "eb" and text is not None:
            answers.append({"question": question["id"], "text": text})
    return answers


def submit(client, user_id, check: dict, answers: list | None = None) -> dict:
    """Submit `answers`, by default a right answer to every question."""
    answers = answers_to(check) if answers is None else answers
    response = client.post(checks_url(user_id, check["id"], "submit"), json={"answers": answers})
    assert response.status_code == 202
    return response.json()


def grading_jobs(client) -> list[dict]:
    """The grading jobs in the app's queue."""
    jobs = client.app.state.queue.connector.jobs.values()
    return [job for job in jobs if job["task_name"] == GRADE_SKILL_CHECK]


def open_check(client, fill_bank, user_id, skill: int) -> dict:
    """A filled bank, a goal, and a started skill check for `skill` 1."""
    fill_bank(skill)
    new_goal(client, user_id, "check-goal")
    return start_check(client, user_id, skill)


def test_a_started_skill_check_has_its_questions_without_keys_or_rubrics_v7(
    client, fill_bank, user_id, skill
):
    mc1, mc2, eb1, eb2, eb3 = fill_bank(skill)
    new_goal(client, user_id, "check-goal")

    response = client.post(checks_url(user_id), json={"skill": skill, "level": 1})

    assert response.status_code == 201
    check = response.json()
    assert response.headers["location"] == checks_url(user_id, check["id"])
    assert check == {
        "id": check["id"],
        "skill": skill,
        "level": 1,
        "status": "in_progress",
        "startedAt": STARTED_AT,
        **UNGRADED,
        "questions": [
            {"id": str(mc1.id), "kind": "mc", "prompt": "MC question 1", "options": OPTIONS}
            | NO_RESULT,
            {"id": str(mc2.id), "kind": "mc", "prompt": "MC question 2", "options": OPTIONS}
            | NO_RESULT,
            {"id": str(eb1.id), "kind": "eb", "prompt": "EB question 1"} | NO_RESULT,
            {"id": str(eb2.id), "kind": "eb", "prompt": "EB question 2"} | NO_RESULT,
            {"id": str(eb3.id), "kind": "eb", "prompt": "EB question 3"} | NO_RESULT,
        ],
    }
    for hidden in ("correct", "misconception", "criteri", "rubric", "points", "repeat", "answer"):
        assert hidden not in response.text.lower()
    assert client.get(checks_url(user_id, check["id"])).json() == check


def test_a_repeated_question_reads_like_a_new_one_v7(client, fill_bank, user_id, skill):
    fill_bank(skill)
    new_goal(client, user_id, "check-goal")
    first = start_check(client, user_id, skill)

    second = start_check(client, user_id, skill)

    assert second["questions"] == first["questions"]
    assert client.get(checks_url(user_id, first["id"])).json() == {**first, "status": "abandoned"}


def test_the_check_length_is_a_service_setting(settings, fill_bank, user_id, skill):
    fill_bank(skill)
    shorter = settings.model_copy(update={"check_length_mc": 1, "check_length_eb": 2})

    with start(shorter) as client:
        new_goal(client, user_id, "check-goal")
        check = start_check(client, user_id, skill)

    assert [question["kind"] for question in check["questions"]] == ["mc", "eb", "eb"]


def test_an_unknown_skill_is_rejected(client, user_id, other_skill):
    response = client.post(checks_url(user_id), json={"skill": other_skill + 1, "level": 1})

    body = assert_problem(response, 422, "validation-failed")
    assert body["errors"] == [
        {"detail": f"Unknown skill id {other_skill + 1}", "pointer": "/skill"}
    ]


@pytest.mark.parametrize("level", [0, 5])
def test_a_level_outside_1_to_4_is_rejected(client, user_id, skill, level):
    response = client.post(checks_url(user_id), json={"skill": skill, "level": level})

    body = assert_problem(response, 422, "validation-failed")
    assert [error["pointer"] for error in body["errors"]] == ["/level"]


def test_a_user_with_no_active_goal_cant_start_a_skill_check_v5(client, fill_bank, user_id, skill):
    fill_bank(skill)

    response = client.post(checks_url(user_id), json={"skill": skill, "level": 1})

    assert_problem(response, 409, "not-in-path")
    assert history(client, user_id) == {"items": [], "nextCursor": None}


def test_an_increment_outside_the_path_cant_be_checked_v5(client, fill_bank, user_id, skill):
    fill_bank(skill, 3)
    new_goal(client, user_id, "check-goal")

    response = client.post(checks_url(user_id), json={"skill": skill, "level": 3})

    body = assert_problem(response, 409, "not-in-path")
    assert body["detail"] == f"Increment ({skill}, 3) is not in the user's current path"


def test_a_bank_short_of_questions_refuses_the_start_av14(client, fill_bank, user_id, skill):
    fill_bank(skill, mc=2, eb=2)
    new_goal(client, user_id, "check-goal")

    response = client.post(checks_url(user_id), json={"skill": skill, "level": 1})

    body = assert_problem(response, 409, "no-questions")
    assert "holds 2 EB question(s)" in body["detail"]
    assert history(client, user_id) == {"items": [], "nextCursor": None}


def test_an_unknown_skill_check_is_not_found(client, fill_bank, user_id, skill):
    fill_bank(skill)
    new_goal(client, user_id, "check-goal")
    check = start_check(client, user_id, skill)

    assert_problem(client.get(checks_url(user_id, uuid4())), 404, "not-found")
    assert_problem(client.get(checks_url(f"{user_id}-other", check["id"])), 404, "not-found")


def test_a_skill_check_id_must_be_a_uuid(client, user_id):
    body = assert_problem(client.get(checks_url(user_id, "latest")), 422, "validation-failed")

    assert [error["parameter"] for error in body["errors"]] == ["checkId"]


def test_a_new_user_has_an_empty_history(client, user_id):
    assert history(client, user_id) == {"items": [], "nextCursor": None}


@pytest.fixture
def three_checks(client, fill_bank, user_id, skill, other_skill) -> list[dict]:
    """Skill checks for three increments, started a minute apart; the oldest first."""
    increments = [(skill, 1), (skill, 2), (other_skill, 1)]
    new_goal(client, user_id, "check-goal")
    checks = []
    for minutes, increment in enumerate(increments):
        fill_bank(*increment)
        client.app.dependency_overrides[utc_now] = lambda m=minutes: NOW + timedelta(minutes=m)
        checks.append(start_check(client, user_id, *increment))
    return checks


def test_the_history_is_paged_newest_first(client, user_id, skill, other_skill, three_checks):
    oldest, middle, newest = three_checks

    first_page = history(client, user_id, limit=2)
    second_page = history(client, user_id, limit=2, cursor=first_page["nextCursor"])

    assert first_page["items"] == [
        {
            "id": newest["id"],
            "skill": other_skill,
            "level": 1,
            "status": "in_progress",
            "startedAt": "2026-12-08T10:02:00Z",
            **UNGRADED,
        },
        {
            "id": middle["id"],
            "skill": skill,
            "level": 2,
            "status": "in_progress",
            "startedAt": "2026-12-08T10:01:00Z",
            **UNGRADED,
        },
    ]
    assert [item["id"] for item in second_page["items"]] == [oldest["id"]]
    assert second_page["nextCursor"] is None
    assert history(client, user_id)["items"] == first_page["items"] + second_page["items"]


def test_the_history_can_be_narrowed_to_a_skill_and_a_level(
    client, user_id, skill, other_skill, three_checks
):
    oldest, middle, newest = (check["id"] for check in three_checks)

    def found(**filters) -> list[str]:
        return [item["id"] for item in history(client, user_id, **filters)["items"]]

    assert found(skill=skill) == [middle, oldest]
    assert found(level=1) == [newest, oldest]
    assert found(skill=skill, level=2) == [middle]
    assert found(skill=other_skill, level=2) == []
    assert found(skill=other_skill + 1) == []


def test_a_cursor_only_works_with_the_filters_it_was_issued_for(
    client, user_id, skill, three_checks
):
    oldest, _, _ = three_checks
    cursor = history(client, user_id, skill=skill, limit=1)["nextCursor"]

    same_filters = history(client, user_id, skill=skill, limit=1, cursor=cursor)
    other_filters = client.get(checks_url(user_id), params={"level": 1, "cursor": cursor})

    assert [item["id"] for item in same_filters["items"]] == [oldest["id"]]
    assert_problem(other_filters, 400, "invalid-cursor")


def test_a_malformed_cursor_is_rejected(client, user_id):
    response = client.get(checks_url(user_id), params={"cursor": "not-a-cursor"})

    assert_problem(response, 400, "invalid-cursor")


@pytest.mark.parametrize(
    ("parameter", "value"),
    [
        ("limit", 0),
        ("limit", 101),
        ("limit", "many"),
        ("skill", "sql"),
        # More than the skill id column holds: it can't match, and it must not reach the query.
        ("skill", 3_000_000_000),
        ("level", 0),
        ("level", 5),
    ],
)
def test_an_invalid_history_parameter_is_rejected(client, user_id, parameter, value):
    response = client.get(checks_url(user_id), params={parameter: value})

    body = assert_problem(response, 422, "validation-failed")
    assert [error["parameter"] for error in body["errors"]] == [parameter]


def test_the_history_takes_up_to_100_items_a_page(client, user_id):
    assert history(client, user_id, limit=100) == {"items": [], "nextCursor": None}


def test_erasing_the_user_removes_their_skill_checks(client, fill_bank, user_id, skill):
    fill_bank(skill)
    new_goal(client, user_id, "check-goal")
    check = start_check(client, user_id, skill)

    assert client.delete(f"/users/{user_id}").status_code == 204

    assert history(client, user_id) == {"items": [], "nextCursor": None}
    assert_problem(client.get(checks_url(user_id, check["id"])), 404, "not-found")


def test_submit_is_accepted_with_the_mc_results_while_the_answers_are_graded_v9_v15(
    client, fill_bank, user_id, skill
):
    check = open_check(client, fill_bank, user_id, skill)
    mc1, mc2, eb1, eb2, eb3 = check["questions"]
    answers = [
        {"question": eb1["id"], "text": EXPLAINED},
        {"question": mc2["id"], "option": 2},
        {"question": mc1["id"], "option": 0},
        {"question": eb2["id"], "text": ""},
    ]

    response = client.post(checks_url(user_id, check["id"], "submit"), json={"answers": answers})

    assert response.status_code == 202
    assert response.json() == {
        **check,
        "status": "grading",
        "questions": [
            mc1 | {"result": {"chosen": 0, "correct": 0, "misconception": None}},
            mc2 | {"result": {"chosen": 2, "correct": 0, "misconception": "Misconception 2"}},
            eb1 | {"result": {"answer": EXPLAINED, "criteria": None}},
            eb2 | {"result": {"answer": "", "criteria": None}},
            eb3 | {"result": {"answer": None, "criteria": None}},
        ],
    }
    assert read(client, user_id, check) == response.json()
    assert [item["status"] for item in history(client, user_id)["items"]] == ["grading"]
    assert [job["args"] for job in grading_jobs(client)] == [{"check_id": check["id"]}]


def half_right(criterion: str, answer: str) -> dict:
    """K1 and K3 are met, quoted in other case and spacing than the answer has; K2 is not."""
    del answer
    if criterion == "K2":
        return not_met(criterion, "Your answer doesn't say what happens on a collision.")
    return met(criterion, "it  HASHES the key")


def test_a_graded_check_has_its_criteria_its_score_and_its_verdict_v10_v13_v14_v15(
    settings, fill_bank, user_id, skill
):
    with start(settings, judging(half_right)) as client:
        check = open_check(client, fill_bank, user_id, skill)
        submitted = submit(client, user_id, check)

        run_queued_jobs(client)
        response = client.get(checks_url(user_id, check["id"]))
        summaries = history(client, user_id)["items"]

    graded = response.json()
    # 2 MC right, and 3 of the 4 points of each of 3 EB: (2 * 1.0 + 3 * 1.5 * 0.75) / 6.5.
    assert graded == {
        **submitted,
        "status": "graded",
        "score": pytest.approx(43 / 52),
        "verdict": "pass",
        "questions": graded["questions"],
    }
    assert graded["questions"][:2] == submitted["questions"][:2]
    for question, before in zip(graded["questions"][2:], submitted["questions"][2:], strict=True):
        assert question == before | {
            "result": {
                "answer": EXPLAINED,
                "criteria": [
                    {
                        "id": "K1",
                        "text": "Criterion 1",
                        "points": 2,
                        "result": "met",
                        # The passage of the user's own answer, not the model's rendering of it.
                        "evidence": "It hashes the key",
                        "reason": None,
                    },
                    {
                        "id": "K2",
                        "text": "Criterion 2",
                        "points": 1,
                        "result": "not_met",
                        "evidence": None,
                        "reason": "Your answer doesn't say what happens on a collision.",
                    },
                    {
                        "id": "K3",
                        "text": "Criterion 3",
                        "points": 1,
                        "result": "met",
                        "evidence": "It hashes the key",
                        "reason": None,
                    },
                ],
            }
        }
    # What the check log keeps for operators stays there.
    for hidden in ("review", "retr", "overrid", "fallback", "pending"):
        assert hidden not in response.text.lower()
    assert summaries == [
        {
            "id": check["id"],
            "skill": skill,
            "level": 1,
            "status": "graded",
            "startedAt": STARTED_AT,
            "score": pytest.approx(43 / 52),
            "verdict": "pass",
        }
    ]


def test_a_pass_shows_as_a_verified_level_and_verified_steps_until_the_level_is_lowered_v16_v17(
    settings, fill_bank, user_id, skill, other_skill
):
    with start(settings, all_met()) as client:
        check = open_check(client, fill_bank, user_id, skill)
        submit(client, user_id, check)
        run_queued_jobs(client)

        skills = client.get(f"/users/{user_id}/skills").json()
        goal = client.get(goals_url(user_id, "current")).json()
        upcoming = client.get(goals_url(user_id, "current", "next")).json()
        # The user states a higher level, then removes the skill from their profile.
        set_skills(client, user_id, (skill, 3))
        raised = client.get(f"/users/{user_id}/skills").json()
        set_skills(client, user_id, (skill, 0), (other_skill, 1))
        lowered = client.get(f"/users/{user_id}/skills").json()
        steps_after = client.get(goals_url(user_id, "current")).json()["steps"]

    assert steps_of(goal, skill) == [(1, "done", "check", True), (2, "todo", None, False)]
    assert skills == [
        {"skill": skill, "level": 1, "years": 0, "source": "path", "verifiedLevel": 1}
    ]
    assert (skill, 1) not in [(step["skill"], step["level"]) for step in upcoming["steps"]]
    assert all(not step["verified"] for step in upcoming["steps"])
    assert [(entry["skill"], entry["verifiedLevel"]) for entry in raised] == [(skill, 1)]
    assert [(entry["skill"], entry["verifiedLevel"]) for entry in lowered] == [(other_skill, None)]
    assert not any(step["verified"] for step in steps_after)


def steps_of(goal: dict, skill: int) -> list[tuple]:
    """The steps of a skill as (level, state, completion source, verified)."""
    return [
        (
            step["level"],
            step["state"],
            step["completion"]["source"] if step["completion"] else None,
            step["verified"],
        )
        for step in goal["steps"]
        if step["skill"] == skill
    ]


def test_a_fail_changes_nothing_but_the_check_av9(settings, fill_bank, user_id, skill):
    with start(settings, none_met()) as client:
        check = open_check(client, fill_bank, user_id, skill)
        goal = client.get(goals_url(user_id, "current")).json()
        submit(client, user_id, check)

        run_queued_jobs(client)

        graded = read(client, user_id, check)
        assert (graded["status"], graded["verdict"]) == ("graded", "fail")
        # 2 of 2 MC, 0 of 3 EB: (2 * 1.0) / 6.5.
        assert graded["score"] == pytest.approx(2 / 6.5)
        assert graded["questions"][2]["result"]["criteria"][0]["reason"] == "Your answer misses K1."
        assert client.get(goals_url(user_id, "current")).json() == goal
        assert client.get(f"/users/{user_id}/skills").json() == []


def test_an_empty_or_one_word_answer_scores_0_and_is_never_sent_to_the_llm_av6(
    settings, fill_bank, user_id, skill
):
    model, calls = scripted([])
    with start(settings, model) as client:
        check = open_check(client, fill_bank, user_id, skill)
        _, _, eb1, eb2, _ = check["questions"]
        answers = [
            *answers_to(check, text=None),
            {"question": eb1["id"], "text": ""},
            {"question": eb2["id"], "text": "Hashing."},
        ]
        submit(client, user_id, check, answers)

        run_queued_jobs(client)
        graded = read(client, user_id, check)

    assert calls == []
    assert (graded["status"], graded["verdict"]) == ("graded", "fail")
    assert graded["score"] == pytest.approx(2 / 6.5)
    assert [question["result"]["answer"] for question in graded["questions"][2:]] == [
        "",
        "Hashing.",
        None,
    ]
    for question in graded["questions"][2:]:
        assert [
            (criterion["id"], criterion["result"], criterion["evidence"], criterion["reason"])
            for criterion in question["result"]["criteria"]
        ] == [
            ("K1", "not_met", None, None),
            ("K2", "not_met", None, None),
            ("K3", "not_met", None, None),
        ]


def test_an_llm_outage_keeps_the_submit_and_the_check_is_graded_when_it_is_over_av10(
    settings, fill_bank, user_id, skill
):
    queue = InMemoryConnector()
    outage = settings.model_copy(update={"simulate_llm_outage": True})
    with start(outage, all_met(), queue) as client:
        check = open_check(client, fill_bank, user_id, skill)
        submitted = submit(client, user_id, check, answers_to(check, option=3))
        before = datetime.now(UTC)

        run_queued_jobs(client)

        # The submit was accepted, the MC questions are scored, and grading waits for the LLM.
        pending = read(client, user_id, check)
        assert pending == {**submitted, "status": "pending"}
        assert [question["result"] for question in pending["questions"][:2]] == [
            {"chosen": 3, "correct": 0, "misconception": "Misconception 3"}
        ] * 2
        (job,) = grading_jobs(client)
        assert (job["status"], job["attempts"]) == ("todo", 1)
        assert job["scheduled_at"] > before
        # A pending check takes no answers again.
        again = client.post(checks_url(user_id, check["id"], "submit"), json={"answers": []})
        assert_problem(again, 409, "skill-check-closed")

    # The outage is over. The wait before the job's next run passes, and no user asks for
    # anything: the queue grades the check.
    job["scheduled_at"] = None
    with start(settings, all_met(), queue) as client:
        run_queued_jobs(client)

        graded = read(client, user_id, check)
    assert (graded["status"], graded["verdict"]) == ("graded", "fail")
    # 0 of 2 MC, 3 of 3 EB: (3 * 1.5) / 6.5.
    assert graded["score"] == pytest.approx(4.5 / 6.5)
    assert all(question["result"]["criteria"] for question in graded["questions"][2:])
    assert job["status"] == "succeeded"


def test_submitting_twice_is_refused_and_keeps_the_first_answers(client, fill_bank, user_id, skill):
    check = open_check(client, fill_bank, user_id, skill)
    submitted = submit(client, user_id, check)

    response = client.post(
        checks_url(user_id, check["id"], "submit"), json={"answers": answers_to(check, option=1)}
    )

    body = assert_problem(response, 409, "skill-check-closed")
    assert body["title"] == "The skill check takes no answers any more"
    assert body["detail"] == "The skill check is grading: only an in_progress one takes answers"
    assert read(client, user_id, check) == submitted
    assert len(grading_jobs(client)) == 1


def test_an_abandoned_skill_check_takes_no_answers(client, fill_bank, user_id, skill):
    abandoned = open_check(client, fill_bank, user_id, skill)
    start_check(client, user_id, skill)

    response = client.post(
        checks_url(user_id, abandoned["id"], "submit"), json={"answers": answers_to(abandoned)}
    )

    assert_problem(response, 409, "skill-check-closed")
    assert grading_jobs(client) == []


def test_submitting_to_an_unknown_skill_check_is_not_found(client, fill_bank, user_id, skill):
    check = open_check(client, fill_bank, user_id, skill)
    body = {"answers": answers_to(check)}

    unknown = client.post(checks_url(user_id, uuid4(), "submit"), json=body)
    someone_elses = client.post(checks_url(f"{user_id}-other", check["id"], "submit"), json=body)

    assert_problem(unknown, 404, "not-found")
    assert_problem(someone_elses, 404, "not-found")
    assert read(client, user_id, check) == check
    assert grading_jobs(client) == []


def invalid_answers(check: dict) -> dict[str, tuple[list, list]]:
    """Answers the submit refuses, and the pointers of the problems it reports for them."""
    mc, _, eb, *_ = check["questions"]
    stranger = str(uuid4())
    return {
        "a question the check doesn't have": (
            [{"question": mc["id"], "option": 0}, {"question": stranger, "option": 0}],
            ["/answers/1/question"],
        ),
        "the same question twice": (
            [{"question": eb["id"], "text": "A"}, {"question": eb["id"], "text": "B"}],
            ["/answers/1/question"],
        ),
        "a text for a multiple-choice question": (
            [{"question": mc["id"], "text": "Option 0"}],
            ["/answers/0/text"],
        ),
        "an option for an explain-back question": (
            [{"question": eb["id"], "option": 0}],
            ["/answers/0/option"],
        ),
        "both an option and a text": (
            [{"question": mc["id"], "option": 0, "text": "Option 0"}],
            ["/answers/0/text"],
        ),
        "neither an option nor a text": ([{"question": mc["id"]}], ["/answers/0"]),
        "an option after the last": ([{"question": mc["id"], "option": 4}], ["/answers/0/option"]),
        "an option before the first": (
            [{"question": mc["id"], "option": -1}],
            ["/answers/0/option"],
        ),
        "a text over the limit": (
            [{"question": eb["id"], "text": "a" * 10_001}],
            ["/answers/0/text"],
        ),
        "a question id that is no uuid": (
            [{"question": "first", "option": 0}],
            ["/answers/0/question"],
        ),
        "a text with a NUL character": (
            [{"question": mc["id"], "option": 0}, {"question": eb["id"], "text": "It\x00 hashes."}],
            ["/answers/1/text"],
        ),
        "several problems at once": (
            [{"question": stranger, "option": 0}, {"question": eb["id"], "option": 1}],
            ["/answers/0/question", "/answers/1/option"],
        ),
    }


@pytest.mark.parametrize(
    "case",
    [
        "a question the check doesn't have",
        "the same question twice",
        "a text for a multiple-choice question",
        "an option for an explain-back question",
        "both an option and a text",
        "neither an option nor a text",
        "an option after the last",
        "an option before the first",
        "a text over the limit",
        "a question id that is no uuid",
        "a text with a NUL character",
        "several problems at once",
    ],
)
def test_invalid_answers_are_rejected_and_the_check_stays_open(
    client, fill_bank, user_id, skill, case
):
    check = open_check(client, fill_bank, user_id, skill)
    answers, pointers = invalid_answers(check)[case]

    response = client.post(checks_url(user_id, check["id"], "submit"), json={"answers": answers})

    body = assert_problem(response, 422, "validation-failed")
    assert [error["pointer"] for error in body["errors"]] == pointers
    assert read(client, user_id, check) == check
    assert grading_jobs(client) == []


@pytest.mark.parametrize(
    ("body", "pointer"),
    [({}, "/answers"), ({"answers": None}, "/answers"), ({"answers": [7]}, "/answers/0")],
)
def test_a_submit_needs_a_list_of_answers(client, user_id, body, pointer):
    # The body is checked before the skill check is looked up.
    response = client.post(checks_url(user_id, uuid4(), "submit"), json=body)

    problem = assert_problem(response, 422, "validation-failed")
    assert [error["pointer"] for error in problem["errors"]] == [pointer]


def test_the_longest_answer_taken_is_10000_characters(client, fill_bank, user_id, skill):
    check = open_check(client, fill_bank, user_id, skill)
    answer = {"question": check["questions"][2]["id"], "text": "a" * 10_000}

    submitted = submit(client, user_id, check, [answer])

    assert submitted["questions"][2]["result"]["answer"] == "a" * 10_000


def test_erasing_the_user_removes_a_graded_check_and_what_it_verified(
    settings, fill_bank, user_id, skill
):
    with start(settings, all_met()) as client:
        check = open_check(client, fill_bank, user_id, skill)
        submit(client, user_id, check)
        run_queued_jobs(client)

        assert client.delete(f"/users/{user_id}").status_code == 204

        assert history(client, user_id) == {"items": [], "nextCursor": None}
        assert_problem(client.get(checks_url(user_id, check["id"])), 404, "not-found")
        # The same userId starting over has no Verification left.
        set_skills(client, user_id, (skill, 1))
        assert client.get(f"/users/{user_id}/skills").json() == [
            {"skill": skill, "level": 1, "years": 0, "source": "stated", "verifiedLevel": None}
        ]
