from fastapi.testclient import TestClient

from app.dependencies.auth import get_current_user
from app.main import app


client = TestClient(app)


def test_project_routes_require_authentication():
    app.dependency_overrides.pop(get_current_user, None)
    try:
        response = client.get("/api/projects")
        assert response.status_code == 401
    finally:
        app.dependency_overrides[get_current_user] = lambda: "test-user"


def test_project_routes_reject_malformed_authentication():
    app.dependency_overrides.pop(get_current_user, None)
    try:
        response = client.get(
            "/api/projects",
            headers={"Authorization": "Basic not-a-firebase-token"},
        )
        assert response.status_code == 401
    finally:
        app.dependency_overrides[get_current_user] = lambda: "test-user"


def test_projects_are_isolated_by_owner():
    app.dependency_overrides[get_current_user] = lambda: "owner-a"
    created = client.post(
        "/api/projects",
        json={
            "name": "Owner A project",
            "requirement": "A private project owned by user A.",
        },
    )
    assert created.status_code == 201
    project_id = created.json()["id"]

    app.dependency_overrides[get_current_user] = lambda: "owner-b"
    assert client.get("/api/projects").json() == []
    assert client.get(f"/api/projects/{project_id}").status_code == 404
    assert client.put(
        f"/api/projects/{project_id}",
        json={"name": "Stolen project"},
    ).status_code == 404
    assert client.delete(f"/api/projects/{project_id}").status_code == 404
    assert client.get(f"/api/projects/{project_id}/tests/runs").status_code == 404
