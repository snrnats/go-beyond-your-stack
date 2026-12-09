from tests.skill_graph_levels import LEVELS


def test_skill_graph_returns_the_public_contract(client):
    response = client.get("/skill-graph")

    assert response.status_code == 200
    assert response.json() == {
        "version": "tiny-1",
        "levels": [{"level": int(number), **level} for number, level in LEVELS.items()],
        "skills": [
            {"id": 1, "name": "JavaScript"},
            {"id": 2, "name": "TypeScript"},
            {"id": 3, "name": "Node.js"},
        ],
        "prerequisites": [
            {"skill": 2, "requires": 1, "minLevel": 2},
            {"skill": 3, "requires": 1, "minLevel": 2},
        ],
        "transfers": [{"from": 1, "to": 2, "strength": "strong", "reason": "Same runtime"}],
    }
