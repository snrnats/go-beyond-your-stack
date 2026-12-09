import pytest

from go_beyond_your_stack.skill_graph.graph import (
    GoalTemplate,
    Level,
    Prerequisite,
    Skill,
    SkillGraph,
    TargetSkill,
    Topic,
    Transfer,
)


def topic(topic_id: str, skill: int, level: int, order: int) -> Topic:
    return Topic(topic_id, skill, level, order, title=topic_id, minutes=20)


@pytest.fixture
def graph() -> SkillGraph:
    return SkillGraph(
        version="v1",
        levels=(Level(0, "None", "-"), Level(1, "Basic", "-"), Level(2, "Intermediate", "-")),
        skills=(Skill(1, "JavaScript"), Skill(2, "TypeScript"), Skill(3, "Node.js")),
        prerequisites=(Prerequisite(2, 1, 2), Prerequisite(3, 1, 2), Prerequisite(3, 2, 1)),
        transfers=(Transfer(1, 2, "strong", "Same runtime"), Transfer(3, 2, "partial", "Shared")),
        goal_templates=(GoalTemplate("backend", "role", "Backend", (TargetSkill(3, 2),)),),
        topics=(topic("b", 2, 1, 2), topic("c", 2, 2, 1), topic("a", 2, 1, 1)),
    )


def test_skill_by_id(graph):
    assert graph.skill(2) == Skill(2, "TypeScript")
    assert graph.skill(99) is None


def test_prerequisites_of_a_skill(graph):
    assert graph.prerequisites_of(3) == (Prerequisite(3, 1, 2), Prerequisite(3, 2, 1))
    assert graph.prerequisites_of(1) == ()


def test_transfers_into_a_skill(graph):
    assert [t.from_skill for t in graph.transfers_into(2)] == [1, 3]
    assert graph.transfers_into(1) == ()


def test_topics_of_an_increment_are_in_order(graph):
    assert [t.id for t in graph.topics_for(2, 1)] == ["a", "b"]
    assert [t.id for t in graph.topics_for(2, 2)] == ["c"]
    assert graph.topics_for(1, 1) == ()


def test_goal_template_by_id(graph):
    assert graph.goal_template("backend") == graph.goal_templates[0]
    assert graph.goal_template("missing") is None


def test_level_is_found_by_its_number(graph):
    assert graph.level(2) == Level(2, "Intermediate", "-")


def test_topic_by_id(graph):
    assert graph.topic("c") == topic("c", 2, 2, 1)
    assert graph.topic("missing") is None
