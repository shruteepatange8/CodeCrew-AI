from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.agents.debugger_agent import (
    MAX_DEBUG_ITERATIONS,
    build_debug_context,
    classify_failure,
    debugger_node,
)
from app.schemas.debugger import DebugPatch, DebuggerResult
from app.services.code_patcher import CodePatchError, CodePatcher
from app.services.debug_patch_service import DebugPatchError, DebugPatchService
from app.schemas.debugger import DebugResponse
from app.database.base import Base
from app.models.project import Project
from app.models.test_run import TestRun
from app.models.test_result import TestResult
from app.models.project_file import ProjectFile
from app.services.agent_service import run_project_debugging
from app.main import app
from app.agents.graph import build_self_correction_graph
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


client = TestClient(app)


def test_debugger_schema_and_valid_llm_response():
    result = DebuggerResult(
        status="fix_available",
        failure_type="assertion_failure",
        root_cause="Wrong total",
        patches=[DebugPatch(file_path="backend/app.py", original_code="return 10", replacement_code="return 15", reason="fix")],
        confidence=0.9,
        should_retry=True,
    )
    assert result.patches[0].replacement_code == "return 15"
    with pytest.raises(ValueError):
        DebuggerResult(status="fix_available", confidence=2)


def test_debugger_rejects_malformed_llm_response():
    class FakeLLM:
        def generate_structured(self, *args, **kwargs):
            raise ValueError("invalid schema")

    result = debugger_node(
        {"failed_tests": [{"test_name": "test_total", "error_message": "AssertionError"}]},
        llm_service=FakeLLM(),
    )
    assert result["debugger_result"]["status"] == "analysis_failed"


def test_failure_classification_and_relevant_context():
    assert classify_failure("ModuleNotFoundError: passlib") == "dependency_error"
    assert classify_failure("assert 10 == 15") == "assertion_failure"
    context = build_debug_context(
        {"test_name": "test_total", "error_message": "assert 10 == 15", "node_id": "tests/test_total.py::test_total"},
        [{"path": "backend/app.py", "content": "return 10"}],
        [{"path": "tests/test_total.py", "content": "assert calculate_total() == 15"}],
    )
    assert "FAILURE" in context
    assert "return 10" in context
    assert "assert calculate_total" in context


def test_patch_path_security_and_missing_file(tmp_path, monkeypatch):
    monkeypatch.setattr("app.services.debug_patch_service.ProjectGenerator.get_workspace_root", lambda _: tmp_path)
    monkeypatch.setattr(
        "app.services.debug_patch_service.ProjectGenerator.resolve_workspace_path",
        lambda _, path: (tmp_path / path).resolve(),
    )
    patch = DebugPatch(file_path="../outside.py", original_code="x", replacement_code="y", reason="x")
    with pytest.raises(DebugPatchError):
        DebugPatchService.validate_and_apply("project", patch)
    patch.file_path = str(tmp_path / "outside.py")
    with pytest.raises(DebugPatchError):
        DebugPatchService.validate_and_apply("project", patch)


def test_patch_rejects_stale_and_invalid_python(tmp_path, monkeypatch):
    monkeypatch.setattr("app.services.debug_patch_service.ProjectGenerator.get_workspace_root", lambda _: tmp_path)
    monkeypatch.setattr(
        "app.services.debug_patch_service.ProjectGenerator.resolve_workspace_path",
        lambda _, path: (tmp_path / path).resolve(),
    )
    target = tmp_path / "app.py"
    target.write_text("return 10\n", encoding="utf-8")
    with pytest.raises(DebugPatchError, match="stale"):
        DebugPatchService.validate_and_apply("project", DebugPatch(file_path="app.py", original_code="return 9", replacement_code="return 15", reason="fix"))
    with pytest.raises(DebugPatchError, match="invalid"):
        DebugPatchService.validate_and_apply("project", DebugPatch(file_path="app.py", original_code="return 10", replacement_code="def total(:", reason="fix"))
    assert target.read_text(encoding="utf-8") == "return 10\n"


def test_patch_applies_exact_python_replacement(tmp_path, monkeypatch):
    monkeypatch.setattr("app.services.debug_patch_service.ProjectGenerator.get_workspace_root", lambda _: tmp_path)
    monkeypatch.setattr(
        "app.services.debug_patch_service.ProjectGenerator.resolve_workspace_path",
        lambda _, path: (tmp_path / path).resolve(),
    )
    target = tmp_path / "app.py"
    target.write_text("def total():\n    return 10\n", encoding="utf-8")
    applied = DebugPatchService.apply_all(
        "project",
        [DebugPatch(file_path="app.py", original_code="return 10", replacement_code="return 15", reason="correct total")],
    )
    assert applied == ["app.py"]
    assert "return 15" in target.read_text(encoding="utf-8")
    assert MAX_DEBUG_ITERATIONS == 3


def test_patch_rejects_ambiguous_context_and_test_files(tmp_path, monkeypatch):
    monkeypatch.setattr("app.services.code_patcher.ProjectGenerator.get_workspace_root", lambda _: tmp_path)
    target = tmp_path / "app.py"
    target.write_text("value = 1\nvalue = 1\n", encoding="utf-8")
    patch = DebugPatch(file_path="app.py", original_code="value = 1", replacement_code="value = 2", reason="fix")
    with pytest.raises(CodePatchError, match="ambiguous"):
        CodePatcher.apply_all("project", [patch])
    with pytest.raises(CodePatchError, match="tests"):
        CodePatcher.apply_all(
            "project",
            [DebugPatch(file_path="tests/test_app.py", original_code="x", replacement_code="y", reason="bad")],
        )


def test_patch_rolls_back_when_a_later_patch_fails(tmp_path, monkeypatch):
    monkeypatch.setattr("app.services.code_patcher.ProjectGenerator.get_workspace_root", lambda _: tmp_path)
    first = tmp_path / "first.py"
    second = tmp_path / "second.py"
    first.write_text("value = 1\n", encoding="utf-8")
    second.write_text("value = 2\n", encoding="utf-8")
    patches = [
        DebugPatch(file_path="first.py", original_code="value = 1", replacement_code="value = 10", reason="first"),
        DebugPatch(file_path="second.py", original_code="missing", replacement_code="value = 20", reason="stale"),
    ]
    with pytest.raises(CodePatchError, match="stale"):
        CodePatcher.apply_all("project", patches)
    assert first.read_text(encoding="utf-8") == "value = 1\n"
    assert second.read_text(encoding="utf-8") == "value = 2\n"


def test_patch_rejects_symlink_escape(tmp_path, monkeypatch):
    outside = tmp_path.parent / "phase5-outside"
    outside.mkdir(exist_ok=True)
    (outside / "app.py").write_text("value = 1\n", encoding="utf-8")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    try:
        (workspace / "linked").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is unavailable in this environment.")
    monkeypatch.setattr("app.services.code_patcher.ProjectGenerator.get_workspace_root", lambda _: workspace)
    with pytest.raises(CodePatchError, match="symlink|escapes"):
        CodePatcher.apply_all(
            "project",
            [DebugPatch(file_path="linked/app.py", original_code="value = 1", replacement_code="value = 2", reason="bad")],
        )


def test_debug_api_returns_structured_response(monkeypatch):
    expected = DebugResponse(
        project_id="project",
        test_run_id="run",
        status="SELF_CORRECTION_EXHAUSTED",
        debug_iterations=3,
        final_test_status="failed",
    )
    monkeypatch.setattr("app.services.agent_service.run_project_debugging", lambda *args: expected)
    response = client.post(
        "/api/projects/project/agents/debug",
        json={"project_id": "project", "test_run_id": "run"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "SELF_CORRECTION_EXHAUSTED"


def test_debug_loop_stops_after_three_iterations(tmp_path, monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    project = Project(id="debug-limit", name="Debug Limit", requirement="failure", technology_stack="Python")
    run = TestRun(id="run-limit", project_id=project.id, status="failed", test_plan="{}")
    db.add_all([project, run])
    db.add(TestResult(test_run_id=run.id, test_name="test_failure", status="failed", error_message="assert 1 == 2"))
    db.commit()
    workspace = tmp_path / project.id
    workspace.mkdir()
    (workspace / "app.py").write_text("value = 1\n", encoding="utf-8")
    monkeypatch.setattr("app.services.code_patcher.ProjectGenerator.get_workspace_root", lambda _: workspace)
    monkeypatch.setattr(
        "app.services.agent_service.debugger_node",
        lambda state: {"debugger_result": DebuggerResult(
            status="fix_available", failure_type="assertion_failure", root_cause="still wrong",
            patches=[DebugPatch(file_path="app.py", original_code="value = 1", replacement_code="value = 1", reason="no-op")],
            should_retry=True,
        ).model_dump()},
    )
    monkeypatch.setattr(
        "app.services.agent_service.TestRunner.run_tests",
        lambda *args, **kwargs: {
            "status": "failed",
            "summary": {"total": 1, "passed": 0, "failed": 1, "errors": 0, "skipped": 0},
            "results": [{"test_name": "test_failure", "status": "failed", "error_message": "assert 1 == 2"}],
        },
    )
    response = run_project_debugging(db, project.id, run.id)
    assert response.status == "SELF_CORRECTION_EXHAUSTED"
    assert response.debug_iterations == MAX_DEBUG_ITERATIONS


def test_self_correction_graph_retests_after_debugger_patch():
    calls = {"tests": 0, "patches": 0}

    def runner(state):
        calls["tests"] += 1
        passed = calls["tests"] == 2
        return {
            "summary": {"failed": 0 if passed else 1, "errors": 0},
            "failed_tests": [] if passed else [{"test_name": "test_total", "error_message": "assertion"}],
        }

    def debugger(state):
        return {"debugger_result": {"patches": [{"file_path": "app.py"}]}}

    def patcher(state, patches):
        calls["patches"] += 1
        return ["app.py"]

    graph = build_self_correction_graph(runner, patcher, debugger=debugger)
    result = graph.invoke({"debug_iteration": 0, "applied_patches": [], "failed_tests": []})
    assert calls == {"tests": 2, "patches": 1}
    assert result["applied_patches"] == ["app.py"]


def test_controlled_debugger_e2e_testing_patch_retest(tmp_path, monkeypatch):
    """A deterministic failed test is patched and passes on the real debug loop."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    project = Project(id="debug-e2e", name="Debug E2E", requirement="calculate total", technology_stack="Python")
    db.add(project)
    run = TestRun(id="run-e2e", project_id=project.id, status="failed", test_plan="{}")
    db.add(run)
    db.add(TestResult(test_run_id=run.id, test_name="test_total", status="failed", error_message="assert 10 == 15", output="AssertionError"))
    db.add(ProjectFile(project_id=project.id, path="backend/app.py", language="python", content="def total():\n    return 10\n"))
    db.commit()

    workspace = tmp_path / project.id
    workspace.mkdir()
    source = workspace / "backend"
    source.mkdir()
    (source / "app.py").write_text("def total():\n    return 10\n", encoding="utf-8")
    monkeypatch.setattr("app.services.debug_patch_service.ProjectGenerator.get_workspace_root", lambda _: workspace)
    monkeypatch.setattr("app.services.debug_patch_service.ProjectGenerator.resolve_workspace_path", lambda _, path: (workspace / path).resolve())

    def fake_debugger(state):
        return {"debugger_result": DebuggerResult(
            status="fix_available", failure_type="assertion_failure", root_cause="wrong total",
            affected_files=["backend/app.py"],
            patches=[DebugPatch(file_path="backend/app.py", original_code="return 10", replacement_code="return 15", reason="correct total")],
            confidence=1, should_retry=True,
        ).model_dump()}

    monkeypatch.setattr("app.services.agent_service.debugger_node", fake_debugger)
    monkeypatch.setattr(
        "app.services.agent_service.TestRunner.run_tests",
        lambda *args, **kwargs: {
            "status": "completed", "summary": {"total": 1, "passed": 1, "failed": 0, "errors": 0, "skipped": 0},
            "results": [{"test_name": "test_total", "status": "passed"}], "timed_out": False,
        },
    )
    response = run_project_debugging(db, project.id, run.id)
    assert response.status == "debugging_completed"
    assert response.debug_iterations == 1
    assert response.patches_applied == ["backend/app.py"]
    assert "return 15" in (source / "app.py").read_text(encoding="utf-8")
