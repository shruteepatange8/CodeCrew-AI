from fastapi.testclient import TestClient
from app.main import app
from app.services import project_service

client = TestClient(app)

PROJECT_PAYLOAD = {
    "name": "Idempotent Project",
    "description": "Ensure repeated saves are safe.",
    "requirement": "Create a project with an idempotent save request.",
    "technology_stack": "React, FastAPI",
}


def test_repeated_project_creation_request_returns_the_same_project():
    headers = {"Idempotency-Key": "project-save-request-1"}
    first = client.post("/api/projects", json=PROJECT_PAYLOAD, headers=headers)
    second = client.post("/api/projects", json=PROJECT_PAYLOAD, headers=headers)

    assert first.status_code == 201
    assert second.status_code == 201
    assert second.json()["id"] == first.json()["id"]
    projects = client.get("/api/projects").json()
    assert sum(project["id"] == first.json()["id"] for project in projects) == 1


def test_project_creation_key_cannot_be_reused_for_different_details():
    headers = {"Idempotency-Key": "project-save-request-2"}
    first = client.post("/api/projects", json=PROJECT_PAYLOAD, headers=headers)
    changed_payload = {**PROJECT_PAYLOAD, "name": "Different Project"}
    second = client.post("/api/projects", json=changed_payload, headers=headers)

    assert first.status_code == 201
    assert second.status_code == 409
    assert "different project details" in second.json()["detail"]


def test_retry_after_post_commit_index_failure_does_not_duplicate_project(monkeypatch):
    headers = {"Idempotency-Key": "project-save-request-3"}

    def fail_indexing(*_args, **_kwargs):
        raise RuntimeError("index store unavailable")

    monkeypatch.setattr(project_service, "safe_index_project", fail_indexing)
    failed_response = client.post("/api/projects", json=PROJECT_PAYLOAD, headers=headers)

    assert failed_response.status_code == 500
    assert "could not be confirmed" in failed_response.json()["detail"].lower()

    monkeypatch.setattr(project_service, "safe_index_project", lambda *_args, **_kwargs: None)
    retry_response = client.post("/api/projects", json=PROJECT_PAYLOAD, headers=headers)

    assert retry_response.status_code == 201
    projects = client.get("/api/projects").json()
    assert sum(project["id"] == retry_response.json()["id"] for project in projects) == 1


def test_project_crud_lifecycle():
    # 1. Create Project
    payload = {
        "name": "Test Student Portal",
        "description": "Integration test requirement",
        "requirement": "Create a Student Management System with authentication and admin dashboard.",
        "technology_stack": "React, FastAPI, PostgreSQL"
    }
    create_res = client.post("/api/projects", json=payload)
    assert create_res.status_code == 201, create_res.text
    project_data = create_res.json()
    project_id = project_data["id"]

    assert project_data["name"] == payload["name"]
    assert project_data["requirement"] == payload["requirement"]
    assert project_data["status"] == "draft"

    # 2. List Projects
    list_res = client.get("/api/projects")
    assert list_res.status_code == 200
    projects_list = list_res.json()
    assert len(projects_list) >= 1
    assert any(p["id"] == project_id for p in projects_list)

    # 3. Get Project Details
    get_res = client.get(f"/api/projects/{project_id}")
    assert get_res.status_code == 200
    assert get_res.json()["id"] == project_id

    # 4. Update Project
    update_payload = {
        "name": "Updated Student Portal",
        "status": "in_progress"
    }
    update_res = client.put(f"/api/projects/{project_id}", json=update_payload)
    assert update_res.status_code == 200
    updated_data = update_res.json()
    assert updated_data["name"] == "Updated Student Portal"
    assert updated_data["status"] == "in_progress"

    # 5. Delete Project
    delete_res = client.delete(f"/api/projects/{project_id}")
    assert delete_res.status_code == 204

    # 6. Verify Deletion
    get_after_delete = client.get(f"/api/projects/{project_id}")
    assert get_after_delete.status_code == 404
