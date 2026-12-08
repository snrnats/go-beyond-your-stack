import pytest


@pytest.fixture
def graph_data() -> dict:
    """A small valid Skill Graph file (fresh per test): JavaScript, TypeScript and Node.js."""
    return {
        "version": "tiny-1",
        "levels": {"0": "None", "1": "Aware", "2": "Working", "3": "Proficient", "4": "Expert"},
        "nodes": [
            {"id": 1, "name": "JavaScript"},
            {"id": 2, "name": "TypeScript"},
            {"id": 3, "name": "Node.js"},
        ],
        "prerequisites": [
            {"skill": 2, "requires": 1, "minLevel": 2, "_": "TypeScript needs JavaScript"},
            {"skill": 3, "requires": 1, "minLevel": 2},
        ],
        "transfers": [
            {"from": 1, "to": 2, "strength": "strong", "reason": "Same runtime", "_": "JS -> TS"},
        ],
        "goalTemplates": [
            {
                "id": "backend-node",
                "kind": "role",
                "name": "Backend Node.js engineer",
                "target": [{"skill": 3, "level": 3}, {"skill": 2, "level": 2}],
            },
        ],
        "topics": [
            {"id": "ts-types", "skill": 2, "level": 1, "order": 2, "title": "Types", "minutes": 20},
            {
                "id": "ts-why",
                "skill": 2,
                "level": 1,
                "order": 1,
                "title": "Why TypeScript",
                "minutes": 15,
                "summary": "What types buy you",
                "resources": [{"url": "https://www.typescriptlang.org/docs/", "title": "Docs"}],
            },
        ],
    }
