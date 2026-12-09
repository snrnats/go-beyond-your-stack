import json
from collections.abc import Callable

import pytest
from hypothesis import given
from hypothesis import strategies as st

from go_beyond_your_stack.settings import Settings
from go_beyond_your_stack.skill_graph.graph import TargetSkill
from go_beyond_your_stack.skill_graph.loader import (
    SkillGraphError,
    load_skill_graph,
    parse_skill_graph,
)

type Mutation = Callable[[dict], object]


def problems_of(data: object) -> list[str]:
    with pytest.raises(SkillGraphError) as raised:
        parse_skill_graph(data)
    return raised.value.problems


def test_valid_graph_loads_every_section(graph_data):
    graph = parse_skill_graph(graph_data)

    assert graph.version == "tiny-1"
    assert [s.name for s in graph.skills] == ["JavaScript", "TypeScript", "Node.js"]
    assert len(graph.prerequisites) == 2
    assert graph.transfers[0].strength == "strong"
    assert graph.goal_templates[0].target_profile == (TargetSkill(3, 3), TargetSkill(2, 2))
    assert {t.id for t in graph.topics} == {"ts-types", "ts-why"}
    assert graph.topics[1].resources[0].url == "https://www.typescriptlang.org/docs/"


@pytest.mark.parametrize("section", ["goalTemplates", "topics"])
def test_goal_templates_and_topics_are_required(graph_data, section):
    del graph_data[section]

    assert problems_of(graph_data) == [f"{section}: Field required"]


@pytest.mark.parametrize(
    ("mutate", "expected"),
    [
        pytest.param(
            lambda g: g["nodes"].append({"id": 1, "name": "Again"}),
            "nodes: duplicate id 1",
            id="duplicate skill id",
        ),
        pytest.param(
            lambda g: g["goalTemplates"].append(g["goalTemplates"][0]),
            "goalTemplates: duplicate id 'backend-node'",
            id="duplicate goal template id",
        ),
        pytest.param(
            lambda g: g["topics"].append(g["topics"][0]),
            "topics: duplicate id 'ts-types'",
            id="duplicate topic id",
        ),
        pytest.param(
            lambda g: g["prerequisites"][0].update(requires=99),
            "prerequisites[0].requires: unknown skill id 99",
            id="prerequisite to unknown skill",
        ),
        pytest.param(
            lambda g: g["transfers"][0].update({"from": 98}),
            "transfers[0].from: unknown skill id 98",
            id="transfer from unknown skill",
        ),
        pytest.param(
            lambda g: g["goalTemplates"][0]["target"][1].update(skill=97),
            "goalTemplates[0].target[1].skill: unknown skill id 97",
            id="target of unknown skill",
        ),
        pytest.param(
            lambda g: g["topics"][0].update(skill=96),
            "topics[0].skill: unknown skill id 96",
            id="topic of unknown skill",
        ),
        pytest.param(
            lambda g: g["prerequisites"].append({"skill": 1, "requires": 2, "minLevel": 1}),
            "prerequisites: cycle (skill -> requires) 2 -> 1 -> 2",
            id="prerequisite cycle",
        ),
        pytest.param(
            lambda g: g["prerequisites"].append({"skill": 3, "requires": 3, "minLevel": 1}),
            "prerequisites: cycle (skill -> requires) 3 -> 3",
            id="skill requires itself",
        ),
        pytest.param(
            lambda g: g["goalTemplates"][0]["target"].append({"skill": 3, "level": 1}),
            "goalTemplates[0].target: duplicate skill 3",
            id="same skill twice in a target profile",
        ),
        pytest.param(
            lambda g: g["transfers"].append(
                {"from": 3, "to": 3, "strength": "strong", "reason": "r"}
            ),
            "transfers[1]: transfer from a skill to itself",
            id="transfer to itself",
        ),
        pytest.param(
            lambda g: g["prerequisites"].append({"skill": 2, "requires": 1, "minLevel": 1}),
            "prerequisites: duplicate (skill, requires) (2, 1)",
            id="duplicate prerequisite",
        ),
        pytest.param(
            lambda g: g["transfers"].append(
                {"from": 1, "to": 2, "strength": "partial", "reason": "r"}
            ),
            "transfers: duplicate (from, to) (1, 2)",
            id="duplicate transfer",
        ),
        pytest.param(
            lambda g: g["topics"][0].update(order=1),
            "topics: duplicate (skill, level, order) (2, 1, 1)",
            id="duplicate topic order",
        ),
        pytest.param(
            lambda g: g["levels"].pop("4"),
            "levels: must name exactly the levels [0, 1, 2, 3, 4]",
            id="missing level name",
        ),
    ],
)
def test_integrity_problem_is_reported(graph_data, mutate: Mutation, expected: str):
    mutate(graph_data)

    assert expected in problems_of(graph_data)


@pytest.mark.parametrize(
    ("mutate", "location"),
    [
        pytest.param(
            lambda g: g["prerequisites"][0].update(minLevel=0), "prerequisites[0].minLevel"
        ),
        pytest.param(
            lambda g: g["prerequisites"][0].update(minLevel=5), "prerequisites[0].minLevel"
        ),
        pytest.param(
            lambda g: g["goalTemplates"][0]["target"][0].update(level=0),
            "goalTemplates[0].target[0].level",
        ),
        pytest.param(lambda g: g["topics"][0].update(level=5), "topics[0].level"),
        pytest.param(lambda g: g["topics"][0].update(minutes=14), "topics[0].minutes"),
        pytest.param(lambda g: g["topics"][0].update(minutes=26), "topics[0].minutes"),
        pytest.param(lambda g: g["transfers"][0].update(strength="weak"), "transfers[0].strength"),
        pytest.param(lambda g: g["goalTemplates"][0].update(kind="team"), "goalTemplates[0].kind"),
        pytest.param(lambda g: g["goalTemplates"][0].update(target=[]), "goalTemplates[0].target"),
        pytest.param(lambda g: g["nodes"][0].pop("name"), "nodes[0].name"),
        pytest.param(lambda g: g["levels"]["2"].pop("description"), "levels.2.description"),
        pytest.param(lambda g: g["levels"].update({"3": "Advanced"}), "levels.3"),
        pytest.param(lambda g: g.pop("version"), "version"),
    ],
)
def test_shape_problem_is_reported_with_its_location(graph_data, mutate: Mutation, location: str):
    mutate(graph_data)

    assert any(problem.startswith(f"{location}: ") for problem in problems_of(graph_data))


def test_every_problem_is_listed_in_one_error(graph_data):
    graph_data["nodes"].append({"id": 1, "name": "Again"})
    graph_data["transfers"][0]["to"] = 99
    graph_data["topics"][0]["skill"] = 98

    with pytest.raises(SkillGraphError) as raised:
        parse_skill_graph(graph_data)

    assert len(raised.value.problems) == 3
    assert str(raised.value).count("\n  - ") == 3


def test_a_document_that_is_not_an_object_is_rejected():
    assert problems_of([])[0].startswith("<root>: ")


@given(st.sets(st.tuples(st.integers(1, 8), st.integers(1, 8)), max_size=20))
def test_prerequisites_that_point_to_lower_ids_never_form_a_cycle(edges):
    data = {
        "version": "v",
        "levels": {str(n): {"name": str(n), "description": str(n)} for n in range(5)},
        "nodes": [{"id": n, "name": f"S{n}"} for n in range(1, 9)],
        "prerequisites": [
            {"skill": skill, "requires": requires, "minLevel": 1}
            for skill, requires in {(max(a, b), min(a, b)) for a, b in edges if a != b}
        ],
        "goalTemplates": [],
        "topics": [],
    }

    parse_skill_graph(data)


def test_load_reads_a_file(tmp_path, graph_data):
    path = tmp_path / "graph.json"
    path.write_text(json.dumps(graph_data), encoding="utf-8")

    assert load_skill_graph(path).version == "tiny-1"


@pytest.mark.parametrize("content", [None, "{not json"], ids=["missing file", "malformed JSON"])
def test_load_reports_an_unreadable_file(tmp_path, content):
    path = tmp_path / "graph.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")

    with pytest.raises(SkillGraphError, match="cannot read the file") as raised:
        load_skill_graph(path)

    assert str(path) in str(raised.value)


def test_example_skill_graph_loads():
    graph = load_skill_graph(Settings().skill_graph_path)

    assert graph.skills
    assert graph.goal_templates
    assert graph.topics
