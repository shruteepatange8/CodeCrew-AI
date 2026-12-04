from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

from app.database.session import SessionLocal
from app.agents.graph import build_agent_graph
from app.models.agent_run import AgentRun
from app.models.project import Project
from app.models.test_run import TestRun
from app.models.workflow_execution import WorkflowExecution
from app.schemas.agent_run import AgentAnalysisResponse
from app.services import agent_service
from app.services.project_file_service import persist_generated_files
from app.services.project_generator import ProjectGenerator
from app.models.project_file import ProjectFile
from app.main import app
from fastapi.testclient import TestClient


client = TestClient(app)


def _create_project(name="Execution Test"):
    db = SessionLocal()
    project = Project(
        name=name,
        description="workflow execution test",
        requirement="Build a small application.",
        technology_stack="React, FastAPI",
        status="draft",
        owner_id="test-user",
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    project_id = project.id
    db.close()
    return project_id


def test_backend_tests_use_an_isolated_database():
    from app.database.session import engine

    database_path = Path(engine.url.database)
    assert database_path.name == "backend-tests.sqlite3"
    assert database_path.parent.name.startswith("codecrew-pytest-")


def test_duplicate_submission_returns_existing_execution(monkeypatch):
    project_id = _create_project("Duplicate Execution")
    monkeypatch.setattr(agent_service._workflow_executor, "submit", lambda *args, **kwargs: None)

    first = client.post(f"/api/projects/{project_id}/agents/analyze")
    assert first.status_code == 202
    execution_id = first.json()["execution_id"]

    second = client.post(f"/api/projects/{project_id}/agents/analyze")
    assert second.status_code == 202
    assert second.json()["execution_id"] == execution_id


def test_execution_status_poll_and_terminal_failure(monkeypatch):
    project_id = _create_project("Failed Execution")
    monkeypatch.setattr(agent_service._workflow_executor, "submit", lambda *args, **kwargs: None)

    submitted = client.post(f"/api/projects/{project_id}/agents/analyze")
    execution_id = submitted.json()["execution_id"]

    db = SessionLocal()
    execution = agent_service.get_project_execution(db, project_id, execution_id, "test-user")
    execution.status = "failed"
    execution.progress = 100
    execution.error = "Gemini returned HTTP 503"
    execution.messages = ["[System]: Workflow failed.", "[Error]: Gemini returned HTTP 503"]
    db.commit()
    db.close()

    polled = client.get(f"/api/projects/{project_id}/agents/executions/{execution_id}")
    assert polled.status_code == 200
    assert polled.json()["status"] == "failed"
    assert polled.json()["progress"] == 100
    assert "503" in polled.json()["error"]


def test_execution_status_returns_incremental_execution_scoped_agent_outputs():
    project_id = _create_project("Incremental Agent Output")
    other_project_id = _create_project("Separate Agent Output")
    db = SessionLocal()
    first_execution = WorkflowExecution(
        project_id=project_id,
        owner_id="test-user",
        status="running",
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    latest_execution = WorkflowExecution(
        project_id=project_id,
        owner_id="test-user",
        status="running",
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=1),
    )
    db.add_all([first_execution, latest_execution])
    db.flush()

    db.add_all([
        AgentRun(
            project_id=project_id,
            agent_name="phase_architect",
            status="completed",
            output={
                "workflow_execution_id": first_execution.id,
                "workflow_step": 2,
                "architecture_result": {"architecture_summary": "First execution"},
            },
        ),
        AgentRun(
            project_id=project_id,
            agent_name="phase_planner",
            status="completed",
            output={
                "workflow_execution_id": first_execution.id,
                "workflow_step": 1,
                "planning_result": {"project_summary": "First plan"},
            },
        ),
        AgentRun(
            project_id=project_id,
            agent_name="phase_planner",
            status="completed",
            output={
                "workflow_execution_id": latest_execution.id,
                "workflow_step": 1,
                "planning_result": {"project_summary": "Latest plan"},
            },
        ),
        AgentRun(
            project_id=other_project_id,
            agent_name="phase_planner",
            status="completed",
            output={
                "workflow_execution_id": first_execution.id,
                "workflow_step": 1,
                "planning_result": {"project_summary": "Other project"},
            },
        ),
    ])
    db.commit()
    first_execution_id = first_execution.id
    latest_execution_id = latest_execution.id
    db.close()

    initial = client.get(
        f"/api/projects/{project_id}/agents/executions/{first_execution_id}"
    )
    assert initial.status_code == 200
    assert initial.json()["output_revision"] == 2
    assert [item["agent_name"] for item in initial.json()["agent_updates"]] == [
        "phase_planner",
        "phase_architect",
    ]
    assert initial.json()["agent_updates"][0]["output"]["planning_result"]["project_summary"] == "First plan"

    next_update = client.get(
        f"/api/projects/{project_id}/agents/executions/{first_execution_id}"
        "?after_output_revision=1"
    )
    assert next_update.status_code == 200
    assert next_update.json()["output_revision"] == 2
    assert [item["agent_name"] for item in next_update.json()["agent_updates"]] == [
        "phase_architect",
    ]
    assert next_update.json()["agent_updates"][0]["revision"] == 2

    latest = client.get(f"/api/projects/{project_id}/agents/executions")
    assert latest.status_code == 200
    assert latest.json()["execution_id"] == latest_execution_id
    assert [
        item["output"]["planning_result"]["project_summary"]
        for item in latest.json()["agent_updates"]
    ] == ["Latest plan"]

    isolated = client.get(
        f"/api/projects/{other_project_id}/agents/executions/{first_execution_id}"
    )
    assert isolated.status_code == 404


def test_patch_stage_persists_corrected_files_without_relabeling_debugger():
    project_id = _create_project("Patch Stage Output")
    generated_files = [{"path": "app.py", "content": "app = corrected\n"}]
    db = SessionLocal()

    agent_service._persist_agent_stage_run(
        db,
        project_id,
        "patch",
        {
            "current_agent": "debugger",
            "persisted_stage": "patch",
            "agent_status": "completed",
            "debugging_status": "patched",
            "generated_files": generated_files,
            "applied_patches": ["app.py"],
            "errors": [],
        },
        workflow_execution_id="execution-patch",
        workflow_step=3,
    )
    db.commit()
    patch_run = (
        db.query(AgentRun)
        .filter(AgentRun.project_id == project_id, AgentRun.agent_name == "phase_patch")
        .one()
    )

    assert patch_run.status == "completed"
    assert patch_run.output["current_agent"] == "debugger"
    assert patch_run.output["workflow_step"] == 3
    assert patch_run.output["generated_files"] == generated_files
    assert patch_run.output["applied_patches"] == ["app.py"]
    db.close()


def test_monitor_only_reviewer_does_not_create_execution_record():
    project_id = _create_project("Reviewer Is Presentation Only")
    db = SessionLocal()

    agent_service._persist_agent_stage_run(
        db,
        project_id,
        "reviewer",
        {
            "current_agent": "reviewer",
            "agent_status": "completed",
            "quality_status": "monitor_only",
            "review_findings": [],
            "errors": [],
        },
        workflow_execution_id="execution-reviewer",
        workflow_step=4,
    )
    db.commit()

    assert db.query(AgentRun).filter(
        AgentRun.project_id == project_id,
        AgentRun.agent_name == "phase_reviewer",
    ).count() == 0
    db.close()


def test_resumed_execution_restores_prior_completed_agent_outputs():
    project_id = _create_project("Resume Checkpoint Outputs")
    db = SessionLocal()
    previous_execution = WorkflowExecution(
        project_id=project_id,
        owner_id="test-user",
        status="failed",
        current_agent="documentation",
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    resumed_execution = WorkflowExecution(
        project_id=project_id,
        owner_id="test-user",
        status="running",
        current_agent="documentation",
        resume_from="documentation",
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=1),
    )
    db.add_all([previous_execution, resumed_execution])
    db.flush()
    checkpoint = {
        "project_id": project_id,
        "planning_result": {"project_summary": "Saved plan"},
        "architecture_result": {"architecture_summary": "Saved architecture"},
        "developer_result": {
            "project_summary": "Saved implementation",
            "files": [{
                "path": "app.py",
                "language": "python",
                "purpose": "Application entry point",
                "content": "app = True",
            }],
        },
        "generated_files": [{"path": "app.py", "content": "app = True"}],
        "review_summary": "Review passed",
        "review_findings": [{"description": "Saved finding"}],
        "quality_status": "passed",
    }
    db.add(AgentRun(
        project_id=project_id,
        agent_name="phase2_graph",
        status="failed",
        output={
            "workflow_execution_id": previous_execution.id,
            "workflow_checkpoint": checkpoint,
        },
    ))
    db.commit()
    resumed_execution_id = resumed_execution.id
    db.close()

    response = client.get(
        f"/api/projects/{project_id}/agents/executions/{resumed_execution_id}"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["output_revision"] == 3
    assert [item["agent_name"] for item in body["agent_updates"]] == [
        "phase_planner",
        "phase_architect",
        "phase_developer",
    ]
    assert all(item["inherited"] for item in body["agent_updates"])
    assert all(
        item["execution_id"] == resumed_execution_id
        and item["source_execution_id"] != resumed_execution_id
        for item in body["agent_updates"]
    )
    assert body["agent_updates"][2]["output"]["generated_files"][0]["content"] == "app = True"

    after_revision = client.get(
        f"/api/projects/{project_id}/agents/executions/{resumed_execution_id}"
        "?after_output_revision=2"
    )
    assert [item["revision"] for item in after_revision.json()["agent_updates"]] == [3]


def test_retry_creates_new_execution_only_after_terminal(monkeypatch):
    project_id = _create_project("Retry Execution")
    monkeypatch.setattr(agent_service._workflow_executor, "submit", lambda *args, **kwargs: None)

    first = client.post(f"/api/projects/{project_id}/agents/analyze")
    first_id = first.json()["execution_id"]

    db = SessionLocal()
    execution = agent_service.get_project_execution(db, project_id, first_id, "test-user")
    execution.status = "failed"
    execution.error = "Developer Agent Error: The LLM API is temporarily unavailable (HTTP 503)."
    execution.completed_at = None
    db.commit()
    db.close()

    retried = client.post(f"/api/projects/{project_id}/agents/analyze?retry=true")
    assert retried.status_code == 202
    assert retried.json()["execution_id"] != first_id
    assert retried.json()["resume_from"] == "developer"


def test_architect_retry_resumes_from_architect_checkpoint(monkeypatch):
    project_id = _create_project("Architect Retry Execution")
    monkeypatch.setattr(agent_service._workflow_executor, "submit", lambda *args, **kwargs: None)

    first = client.post(f"/api/projects/{project_id}/agents/analyze")
    db = SessionLocal()
    execution = agent_service.get_project_execution(db, project_id, first.json()["execution_id"], "test-user")
    execution.status = "failed"
    execution.error = "Architect Agent Error: temporary provider failure"
    db.commit()
    db.close()

    retried = client.post(f"/api/projects/{project_id}/agents/analyze?retry=true")
    assert retried.status_code == 202
    assert retried.json()["resume_from"] == "architect"


def test_interrupted_retry_resumes_from_developer_when_output_is_missing(monkeypatch):
    project_id = _create_project("Interrupted Checkpoint Retry")
    monkeypatch.setattr(agent_service._workflow_executor, "submit", lambda *args, **kwargs: None)
    db = SessionLocal()
    execution = WorkflowExecution(
        project_id=project_id,
        owner_id="test-user",
        status="interrupted",
        current_agent="reviewer",
    )
    db.add(execution)
    db.add(AgentRun(
        project_id=project_id,
        agent_name="phase2_graph",
        status="failed",
        output={
            "workflow_checkpoint": {
                "project_id": project_id,
                "current_agent": "developer",
            },
        },
    ))
    db.commit()
    db.close()

    retried = client.post(f"/api/projects/{project_id}/agents/analyze?retry=true")
    assert retried.status_code == 202
    assert retried.json()["resume_from"] == "developer"


def test_interrupted_retry_keeps_reviewer_start_with_valid_developer_checkpoint(monkeypatch):
    project_id = _create_project("Valid Developer Checkpoint Retry")
    monkeypatch.setattr(agent_service._workflow_executor, "submit", lambda *args, **kwargs: None)
    generated_file = {
        "path": "app.py",
        "file_type": "source",
        "language": "python",
        "purpose": "entry point",
        "content": "def main():\n    return 1\n",
    }
    developer_result = {
        "project_summary": "Generated application",
        "files": [{
            "path": "app.py",
            "type": "source",
            "language": "python",
            "purpose": "entry point",
            "content": generated_file["content"],
        }],
    }
    db = SessionLocal()
    db.add(WorkflowExecution(
        project_id=project_id,
        owner_id="test-user",
        status="interrupted",
        current_agent="reviewer",
    ))
    db.add(AgentRun(
        project_id=project_id,
        agent_name="phase2_graph",
        status="interrupted",
        output={"workflow_checkpoint": {
            "project_id": project_id,
            "current_agent": "reviewer",
            "agent_status": "running",
            "developer_result": developer_result,
            "generated_files": [generated_file],
            "errors": [],
        }},
    ))
    db.commit()
    db.close()

    retried = client.post(f"/api/projects/{project_id}/agents/analyze?retry=true")

    assert retried.status_code == 202
    assert retried.json()["resume_from"] == "reviewer"


@pytest.mark.parametrize("legacy_stage", ["debugger", "patch"])
def test_legacy_debugger_retry_resumes_at_test_runner(monkeypatch, legacy_stage):
    project_id = _create_project(f"Legacy {legacy_stage.title()} Retry")
    monkeypatch.setattr(agent_service._workflow_executor, "submit", lambda *args, **kwargs: None)
    generated_file = {
        "path": "app.py",
        "file_type": "source",
        "language": "python",
        "purpose": "entry point",
        "content": "def main():\n    return 1\n",
    }
    developer_result = {
        "project_summary": "Generated application",
        "files": [{
            "path": "app.py",
            "type": "source",
            "language": "python",
            "purpose": "entry point",
            "content": generated_file["content"],
        }],
    }
    db = SessionLocal()
    execution = WorkflowExecution(
        project_id=project_id,
        owner_id="test-user",
        status="interrupted",
        current_agent=legacy_stage,
    )
    db.add(execution)
    db.flush()
    db.add(AgentRun(
        project_id=project_id,
        agent_name="phase2_graph",
        status="interrupted",
        output={"workflow_execution_id": execution.id, "workflow_checkpoint": {
            "project_id": project_id,
            "current_agent": legacy_stage,
            "agent_status": "running",
            "developer_result": developer_result,
            "generated_files": [generated_file],
            "test_plan": {"test_suites": []},
            "test_files": [{"path": "tests/test_app.py", "content": "def test_ok(): pass"}],
            "debugger_result": {"root_cause": "stale diagnosis"},
            "applied_patches": ["app.py"],
            "errors": [],
        }},
    ))
    db.commit()
    db.close()

    retried = client.post(f"/api/projects/{project_id}/agents/analyze?retry=true")

    assert retried.status_code == 202
    assert retried.json()["resume_from"] == "test_runner"


def test_developer_retry_resumes_remaining_workflow(monkeypatch):
    project_id = _create_project("Developer Retry Workflow")
    db = SessionLocal()
    execution = WorkflowExecution(
        project_id=project_id,
        owner_id="test-user",
        status="queued",
        current_agent="developer",
        resume_from="developer",
        progress=40,
    )
    db.add(execution)
    db.commit()
    execution_id = execution.id
    db.close()

    calls = []

    def resume_workflow(db, project_id, owner_id=None, resume_from=None, workflow_execution_id=None):
        calls.append((project_id, owner_id, resume_from))
        checkpoint = {
            "project_id": project_id,
            "current_agent": "test_runner",
            "agent_status": "completed",
            "errors": [],
            "planning_result": {"tasks": []},
            "architecture_result": {"components": []},
            "developer_result": {
                "project_summary": "Complete generated project",
                "files": [{
                    "path": "backend/app.py",
                    "language": "python",
                    "purpose": "Application",
                    "content": "def main(): return 1",
                }],
            },
            "generated_files": [{
                "path": "backend/app.py",
                "language": "python",
                "content": "def main(): return 1",
            }],
            "quality_status": "passed",
            "documentation_status": "completed",
            "deployment_status": "completed",
            "testing_status": "completed",
            "test_files": [{
                "path": "tests/test_app.py",
                "content": "def test_health():\n    assert True\n",
            }],
            "test_results": {"total": 1, "passed": 1, "failed": 0, "errors": 0, "skipped": 0},
            "failed_tests": [],
        }
        test_run = TestRun(
            project_id=project_id,
            status="completed",
            completed_at=datetime.now(timezone.utc),
            total_tests=1,
            passed_tests=1,
            failed_tests=0,
            error_tests=0,
            skipped_tests=0,
            exit_code=0,
        )
        db.add(test_run)
        db.flush()
        checkpoint["test_run_id"] = test_run.id
        db.add(AgentRun(
            project_id=project_id,
            agent_name="phase2_graph",
            status="completed",
            output={
                "workflow_execution_id": workflow_execution_id,
                "workflow_checkpoint": checkpoint,
            },
        ))
        db.commit()
        return AgentAnalysisResponse(
            project_id=project_id,
            status="completed",
            planner={"tasks": []},
            architect={"components": []},
            agent_messages=["Reviewer, deployment, and testing completed."],
        )

    monkeypatch.setattr(agent_service, "run_project_analysis", resume_workflow)
    agent_service._execute_project_analysis(execution_id)

    assert calls == [(project_id, "test-user", "developer")]
    db = SessionLocal()
    completed = db.query(WorkflowExecution).filter(WorkflowExecution.id == execution_id).one()
    assert completed.status == "completed"
    assert completed.current_agent == "completed"
    assert completed.progress == 100
    assert completed.result["documentation_status"] is None
    persisted_project = db.query(Project).filter(Project.id == project_id).one()
    assert persisted_project.status == "completed"
    db.close()
    listed_projects = client.get("/api/projects")
    assert listed_projects.status_code == 200
    listed_project = next(
        item for item in listed_projects.json() if item["id"] == project_id
    )
    assert listed_project["status"] == "completed"


def test_failed_workflow_does_not_persist_completed_project_status(monkeypatch):
    project_id = _create_project("Failed Workflow Status")
    db = SessionLocal()
    execution = WorkflowExecution(
        project_id=project_id,
        owner_id="test-user",
        status="queued",
        current_agent="planner",
        progress=10,
    )
    db.add(execution)
    db.commit()
    execution_id = execution.id
    db.close()

    def failed_workflow(db, project_id, owner_id=None, resume_from=None, workflow_execution_id=None):
        return AgentAnalysisResponse(
            project_id=project_id,
            status="failed",
            planner={"tasks": []},
            architect={"components": []},
            error="Required workflow stage failed.",
        )

    monkeypatch.setattr(agent_service, "run_project_analysis", failed_workflow)
    agent_service._execute_project_analysis(execution_id)

    db = SessionLocal()
    failed = db.query(WorkflowExecution).filter(WorkflowExecution.id == execution_id).one()
    persisted_project = db.query(Project).filter(Project.id == project_id).one()
    assert failed.status == "failed"
    assert persisted_project.status == "failed"
    assert persisted_project.status != "completed"
    db.close()


def test_completed_response_without_persisted_final_stage_is_not_success(monkeypatch):
    project_id = _create_project("Missing Final Checkpoint")
    db = SessionLocal()
    execution = WorkflowExecution(
        project_id=project_id,
        owner_id="test-user",
        status="queued",
        current_agent="planner",
    )
    db.add(execution)
    db.commit()
    execution_id = execution.id
    db.close()

    def unpersisted_success(db, project_id, owner_id=None, resume_from=None, workflow_execution_id=None):
        return AgentAnalysisResponse(
            project_id=project_id,
            status="completed",
            planner={"tasks": []},
            architect={"components": []},
        )

    monkeypatch.setattr(agent_service, "run_project_analysis", unpersisted_success)
    agent_service._execute_project_analysis(execution_id)

    db = SessionLocal()
    failed = db.query(WorkflowExecution).filter(WorkflowExecution.id == execution_id).one()
    persisted_project = db.query(Project).filter(Project.id == project_id).one()
    assert failed.status == "failed"
    assert failed.result["status"] == "failed"
    assert "persist a successful terminal test-run checkpoint" in failed.error
    assert persisted_project.status == "failed"
    db.close()


def test_completed_execution_cannot_be_submitted_again(monkeypatch):
    project_id = _create_project("Completed Execution Is Idempotent")
    db = SessionLocal()
    project = db.query(Project).filter(Project.id == project_id).one()
    project.status = "completed"
    execution = WorkflowExecution(
        project_id=project_id,
        owner_id="test-user",
        status="completed",
        current_agent="completed",
        progress=100,
    )
    db.add(execution)
    db.commit()
    execution_id = execution.id
    db.close()

    def unexpected_submit(*_args, **_kwargs):
        raise AssertionError("A completed workflow must not be re-enqueued.")

    monkeypatch.setattr(agent_service._workflow_executor, "submit", unexpected_submit)
    response = client.post(f"/api/projects/{project_id}/agents/analyze")

    assert response.status_code == 202
    assert response.json()["execution_id"] == execution_id
    assert response.json()["status"] == "completed"


def test_failed_developer_retry_clears_stale_outputs_and_preserves_upstream_checkpoint(
    tmp_path, monkeypatch
):
    project_id = _create_project("Developer Checkpoint Preservation")
    workspace = tmp_path / project_id
    monkeypatch.setattr(ProjectGenerator, "get_workspace_root", lambda _: workspace)
    file_payload = [{
        "path": "backend/app.py",
        "file_type": "source",
        "language": "python",
        "purpose": "main",
        "content": "def main(): return 'preserved'\n",
    }]
    stale_file_payload = [{
        "path": "backend/previous.py",
        "file_type": "source",
        "language": "python",
        "purpose": "previous Developer output",
        "content": "def previous(): return 'stale'\n",
    }]
    unrelated_file_payload = [{
        "path": "docs/notes.md",
        "file_type": "documentation",
        "language": "markdown",
        "purpose": "unrelated project file",
        "content": "# Preserve this document\n",
    }]
    developer_output = {
        "project_summary": "Previously generated service",
        "files": [{
            "path": "backend/app.py",
            "type": "source",
            "language": "python",
            "purpose": "main",
            "content": file_payload[0]["content"],
        }, {
            "path": stale_file_payload[0]["path"],
            "type": "source",
            "language": stale_file_payload[0]["language"],
            "purpose": stale_file_payload[0]["purpose"],
            "content": stale_file_payload[0]["content"],
        }],
    }
    retry_file_payload = [{
        **file_payload[0],
        "content": "def main(): return 'freshly generated'\n",
    }]
    retry_developer_output = {
        "project_summary": "Freshly generated service",
        "files": [{
            **developer_output["files"][0],
            "content": retry_file_payload[0]["content"],
        }],
    }
    checkpoint = {
        "project_id": project_id,
        "project_name": "Developer Checkpoint Preservation",
        "requirement": "Build a small application.",
        "technology_stack": "FastAPI",
        "planning_result": {"project_summary": "Saved plan"},
        "architecture_result": {"architecture_summary": "Saved architecture"},
        "developer_result": developer_output,
        "workspace_path": "saved-workspace",
        "current_agent": "developer",
        "agent_status": "failed",
        "errors": ["Developer Agent Error: HTTP 503"],
        "generated_files": file_payload + stale_file_payload,
    }

    monkeypatch.setattr(
        "app.services.project_file_service.safe_index_project",
        lambda *args, **kwargs: None,
    )
    db = SessionLocal()
    all_existing_files = file_payload + stale_file_payload + unrelated_file_payload
    persist_generated_files(db, project_id, all_existing_files)
    ProjectGenerator.generate_project_files(project_id, all_existing_files)
    db.add(WorkflowExecution(
        project_id=project_id,
        owner_id="test-user",
        status="failed",
        current_agent="developer",
        error="Developer Agent Error: HTTP 503",
    ))
    db.add(AgentRun(
        project_id=project_id,
        agent_name="phase2_graph",
        status="failed",
        output={"workflow_checkpoint": checkpoint},
    ))
    db.commit()
    monkeypatch.setattr(agent_service._workflow_executor, "submit", lambda *args, **kwargs: None)

    retry = agent_service.submit_project_analysis(db, project_id, "test-user", retry=True)
    assert retry.resume_from == "developer"
    retry_id = retry.id
    db.close()

    observed = {}

    class _ResumedGraph:
        def stream(self, initial_state, stream_mode):
            observed["initial_state"] = dict(initial_state)
            observed["stream_mode"] = stream_mode
            resumed_state = dict(initial_state)
            ProjectGenerator.generate_project_files(project_id, retry_file_payload)
            resumed_state.update({
                "developer_result": retry_developer_output,
                "generated_files": retry_file_payload,
                "current_agent": "test_runner",
                "agent_status": "completed",
                "errors": [],
                "generation_errors": [],
                "quality_status": "passed",
                "review_summary": "Review passed",
                "documentation_status": "completed",
                "deployment_status": "completed",
                "testing_status": "completed",
                "test_files": [{
                    "path": "tests/test_app.py",
                    "content": "def test_health():\n    assert True\n",
                }],
                "test_results": {"total": 1, "passed": 1, "failed": 0, "errors": 0},
                "exit_code": 0,
                "failed_tests": [],
            })
            yield resumed_state

    def build_resumed_graph(**kwargs):
        observed["start_at"] = kwargs["start_at"]
        return _ResumedGraph()

    monkeypatch.setattr(agent_service, "build_agent_graph", build_resumed_graph)
    agent_service._execute_project_analysis(retry_id)

    assert observed["start_at"] == "developer"
    assert observed["stream_mode"] == "values"
    assert observed["initial_state"]["planning_result"] == checkpoint["planning_result"]
    assert observed["initial_state"]["architecture_result"] == checkpoint["architecture_result"]
    assert observed["initial_state"]["developer_result"] is None
    assert observed["initial_state"]["generated_files"] == []
    assert observed["initial_state"]["workspace_path"] is None

    db = SessionLocal()
    persisted_files = db.query(ProjectFile).filter(ProjectFile.project_id == project_id).all()
    persisted_by_path = {item.path: item for item in persisted_files}
    assert set(persisted_by_path) == {
        "backend/app.py",
        "docs/notes.md",
        "tests/test_app.py",
    }
    assert persisted_by_path["backend/app.py"].content == retry_file_payload[0]["content"]
    assert persisted_by_path["docs/notes.md"].content == unrelated_file_payload[0]["content"]
    assert (workspace / "backend" / "app.py").read_text(encoding="utf-8") == retry_file_payload[0]["content"]
    assert not (workspace / "backend" / "previous.py").exists()
    assert (workspace / "docs" / "notes.md").read_text(encoding="utf-8") == unrelated_file_payload[0]["content"]
    completed = db.query(WorkflowExecution).filter(WorkflowExecution.id == retry_id).one()
    assert completed.status == "completed"
    assert completed.result["generated_files"][0]["path"] == "backend/app.py"
    saved_run = db.query(AgentRun).filter(
        AgentRun.project_id == project_id,
        AgentRun.agent_name == "phase2_graph",
    ).order_by(AgentRun.started_at.desc()).first()
    assert saved_run.output["workflow_checkpoint"]["developer_result"] == retry_developer_output
    db.close()


def test_agent_graph_can_start_at_developer_checkpoint():
    graph = build_agent_graph(start_at="developer")
    assert graph is not None


def test_backend_restart_marks_persisted_execution_and_agent_run_stale(monkeypatch):
    project_id = _create_project("Restart Recovery")
    monkeypatch.setattr(agent_service._workflow_executor, "submit", lambda *args, **kwargs: None)
    db = SessionLocal()
    project = db.query(Project).filter(Project.id == project_id).one()
    project.status = "planning"
    execution = agent_service.submit_project_analysis(db, project_id, "test-user")
    execution_id = execution.id
    db.commit()
    agent_service.mark_stale_workflow_executions(db)
    db.close()

    db = SessionLocal()
    persisted = agent_service.get_project_execution(db, project_id, execution_id, "test-user")
    assert persisted.status == "interrupted"
    assert "retry" in (persisted.messages or [""])[-1].lower()
    db.close()


def test_developer_retry_upserts_generated_file_without_duplicates():
    project_id = _create_project("Developer File Upsert")
    db = SessionLocal()
    file_payload = [{
        "path": "backend/app.py",
        "file_type": "source",
        "language": "python",
        "purpose": "main",
        "content": "def main(): return 1",
    }]

    persist_generated_files(db, project_id, file_payload)
    persist_generated_files(db, project_id, file_payload)

    rows = db.query(ProjectFile).filter(ProjectFile.project_id == project_id).all()
    assert len(rows) == 1
    assert rows[0].path == "backend/app.py"
    db.close()


def test_generated_file_empty_update_is_rejected_without_erasing_persisted_content():
    project_id = _create_project("Empty File Update")
    db = SessionLocal()
    persist_generated_files(db, project_id, [{
        "path": "README.md",
        "file_type": "documentation",
        "language": "markdown",
        "purpose": "readme",
        "content": "# Keep this content",
    }])
    with pytest.raises(ValueError, match="Generated file content is empty or invalid"):
        persist_generated_files(db, project_id, [{
            "path": "README.md",
            "file_type": "documentation",
            "language": "markdown",
            "purpose": "readme",
            "content": "",
        }])

    row = db.query(ProjectFile).filter(
        ProjectFile.project_id == project_id,
        ProjectFile.path == "README.md",
    ).one()
    assert row.content == "# Keep this content"
    db.close()


def test_resume_clears_failed_stage_and_downstream_outputs():
    checkpoint = {
        "planning_result": {"project_summary": "Saved plan"},
        "architecture_result": {"architecture_summary": "Saved architecture"},
        "developer_result": {"project_summary": "Saved code", "files": [{"path": "app.py"}]},
        "generated_files": [{"path": "app.py", "content": "print('saved')"}],
        "review_summary": "Stale review",
        "review_findings": [{"description": "Stale finding"}],
        "quality_status": "passed",
        "documentation_summary": "Stale docs",
        "documentation_files": [{"path": "README.md", "content": "stale"}],
        "documentation_status": "completed",
        "deployment_summary": "Stale deployment",
        "deployment_files": [{"path": "Dockerfile", "content": "stale"}],
        "deployment_status": "completed",
        "test_plan": {"test_suites": [{"name": "stale"}]},
        "test_files": [{"path": "tests/test_old.py", "content": "stale"}],
        "test_results": {"failed": 1},
        "testing_status": "completed",
        "failed_tests": [{"test_name": "stale"}],
        "debugger_result": {"root_cause": "stale"},
        "debugging_status": "completed",
        "errors": ["Reviewer failed"],
        "agent_status": "failed",
        "current_agent": "reviewer",
    }

    agent_service._reset_state_for_resume(checkpoint, "reviewer")

    assert checkpoint["planning_result"]["project_summary"] == "Saved plan"
    assert checkpoint["architecture_result"]["architecture_summary"] == "Saved architecture"
    assert checkpoint["developer_result"]["project_summary"] == "Saved code"
    assert checkpoint["generated_files"][0]["content"] == "print('saved')"
    assert checkpoint["review_summary"] is None
    assert checkpoint["documentation_files"] == []
    assert checkpoint["deployment_files"] == []
    assert checkpoint["test_plan"] is None
    assert checkpoint["test_results"] is None
    assert checkpoint["debugger_result"] is None
    assert checkpoint["errors"] == []
    assert checkpoint["current_agent"] == "reviewer"
    assert checkpoint["agent_status"] == "running"


@pytest.mark.parametrize("legacy_stage", ["debugger", "patch"])
def test_legacy_debugger_resume_clears_agent_outputs_and_starts_at_test_runner(legacy_stage):
    checkpoint = {
        "current_agent": legacy_stage,
        "debugger_result": {"root_cause": "stale diagnosis"},
        "debug_history": [{"iteration": 1}],
        "applied_patches": ["app.py"],
        "debugging_status": "patched",
        "last_error": "stale error",
        "test_results": {"failed": 1},
    }

    agent_service._reset_state_for_resume(checkpoint, legacy_stage)

    assert checkpoint["current_agent"] == "test_runner"
    assert checkpoint["debugger_result"] is None
    assert checkpoint["debug_history"] == []
    assert checkpoint["applied_patches"] == []
    assert checkpoint["debugging_status"] is None
    assert checkpoint["last_error"] is None
    assert checkpoint["test_results"] is None


def test_workflow_resume_uses_checkpoint_for_matching_execution():
    project_id = _create_project("Execution-scoped Checkpoints")
    db = SessionLocal()
    db.add_all([
        AgentRun(
            project_id=project_id,
            agent_name="phase2_graph",
            status="failed",
            output={
                "workflow_execution_id": "execution-old",
                "workflow_checkpoint": {"current_agent": "architect"},
            },
        ),
        AgentRun(
            project_id=project_id,
            agent_name="phase2_graph",
            status="failed",
            output={
                "workflow_execution_id": "execution-new",
                "workflow_checkpoint": {"current_agent": "reviewer"},
            },
        ),
        AgentRun(
            project_id=project_id,
            agent_name="phase2_graph",
            status="failed",
            output={"workflow_checkpoint": {"current_agent": "planner"}},
        ),
    ])
    db.commit()

    old_run = agent_service._latest_graph_run(db, project_id, "execution-old")
    new_run = agent_service._latest_graph_run(db, project_id, "execution-new")

    assert old_run.output["workflow_checkpoint"]["current_agent"] == "architect"
    assert new_run.output["workflow_checkpoint"]["current_agent"] == "reviewer"
    assert agent_service._latest_graph_run(db, project_id, "missing-execution") is None
    db.close()


def test_reviewer_handoff_continues_to_documentation():
    assert agent_service._next_workflow_node({
        "current_agent": "reviewer",
        "agent_status": "completed",
        "errors": [],
    }) == "documentation"


def test_worker_rolls_back_failed_transaction_before_persisting_failure(monkeypatch):
    project_id = _create_project("Workflow Transaction Recovery")
    db = SessionLocal()
    execution = WorkflowExecution(
        project_id=project_id,
        owner_id="test-user",
        status="queued",
        current_agent="planner",
    )
    db.add(execution)
    db.commit()
    execution_id = execution.id
    db.close()

    def fail_with_database_integrity_error(session, project_id, owner_id, **_kwargs):
        session.execute(
            text(
                "INSERT INTO workflow_executions "
                "(id, project_id, owner_id, status) "
                "VALUES (:id, :project_id, :owner_id, 'queued')"
            ),
            {
                "id": execution_id,
                "project_id": project_id,
                "owner_id": owner_id,
            },
        )

    monkeypatch.setattr(
        agent_service,
        "run_project_analysis",
        fail_with_database_integrity_error,
    )

    agent_service._execute_project_analysis(execution_id)

    db = SessionLocal()
    persisted = db.query(WorkflowExecution).filter(
        WorkflowExecution.id == execution_id,
    ).one()
    assert persisted.status == "failed"
    assert "Workflow exception" in persisted.error
    db.close()
