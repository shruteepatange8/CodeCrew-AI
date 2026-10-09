from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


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
