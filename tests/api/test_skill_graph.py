def test_skill_graph_returns_the_public_contract(client):
    response = client.get("/skill-graph")

    assert response.status_code == 200
    assert response.json() == {
        "version": "tiny-1",
        "levels": [
            {"level": 0, "name": "None"},
            {"level": 1, "name": "Aware"},
            {"level": 2, "name": "Working"},
            {"level": 3, "name": "Proficient"},
            {"level": 4, "name": "Expert"},
        ],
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
