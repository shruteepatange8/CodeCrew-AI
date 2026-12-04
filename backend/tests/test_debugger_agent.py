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
from app.models.debug_session import DebugSession
from app.services.agent_service import run_project_debugging
from app.main import app
from app.agents.graph import (
    build_agent_graph,
    build_self_correction_graph,
)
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
    assert result["debugging_status"] == "failed"
    assert result["agent_status"] == "failed"
    assert "Debugger Agent Error" in result["errors"][0]
    assert "Analysis failed" in result["agent_messages"][-1]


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


def test_debug_iteration_limit_is_configurable_and_bounded(monkeypatch):
    from app.agents.graph import debug_decision
    from app.agents.debugger_agent import get_debug_iteration_limit
    from app.core.config import settings

    monkeypatch.setattr(settings, "DEBUG_MAX_ITERATIONS", 1)
    retry_state = {
        "test_run_id": "test-run",
        "debuggable": True,
        "debug_iteration": 0,
        "failed_tests": [{"test_name": "test_total"}],
        "test_results": {"total": 1, "failed": 1, "errors": 0},
    }
    exhausted_state = {**retry_state, "debug_iteration": 1}

    assert debug_decision(retry_state) == "end"
    assert debug_decision(exhausted_state) == "end"

    monkeypatch.setattr(settings, "DEBUG_MAX_ITERATIONS", 100)
    assert get_debug_iteration_limit() == 8


def test_self_correction_graph_does_not_invoke_debugger_or_patch():
    test_result = {
        "status": "failed",
        "summary": {"total": 1, "passed": 0, "failed": 1, "errors": 0},
        "results": [{
            "test_name": "test_get_departments",
            "node_id": "tests/test_api.py::test_get_departments",
            "status": "failed",
            "error_message": "Expected 200, got 404",
            "traceback": "AssertionError: 404 != 200",
            "output": "GET /api/admin/departments returned 404",
        }],
    }
    generated_files = [{
        "path": "backend/app/api/admin.py",
        "content": "@router.get('/departments')\ndef get_departments(): pass",
    }]
    test_files = [{
        "path": "tests/test_api.py",
        "content": "def test_get_departments(client):\n"
        "    response = client.get('/api/admin/departments')\n",
    }]
    observed = {"debugger": 0, "patcher": 0}

    def test_runner(_):
        observed["test_result"] = test_result
        return test_result

    def debugger(state):
        observed["debugger"] += 1
        raise AssertionError("Debugger must not run in the workflow")

    def patcher(*_args):
        observed["patcher"] += 1
        raise AssertionError("Patch application must not run in the workflow")

    graph = build_self_correction_graph(
        test_runner=test_runner,
        patch_applier=patcher,
        debugger=debugger,
    )
    result = graph.invoke({
        "test_run_id": "run",
        "generated_files": generated_files,
        "test_files": test_files,
    })

    assert result["test_results"]["failed"] == 1
    assert observed["debugger"] == 0
    assert observed["patcher"] == 0


def test_auth_failure_context_includes_security_auth_and_manifests():
    context = build_debug_context(
        {
            "test_name": "test_register_user",
            "node_id": "tests/test_auth.py::test_register_user",
            "error_message": "ValueError: password cannot be longer than 72 bytes",
        },
        [
            {"path": "app/utils/security.py", "content": "pwd_context = CryptContext(schemes=['bcrypt'])\ndef get_password_hash(password): ..."},
            {"path": "app/services/auth_service.py", "content": "def register_user(db, user_data): hashed_pwd = get_password_hash(user_data.password)"},
            {"path": "app/routers/auth.py", "content": "@router.post('/register')"},
            {"path": "requirements.txt", "content": "passlib[bcrypt]==1.7.4\nbcrypt==4.1.2"},
            {"path": "pyproject.toml", "content": 'dependencies=["passlib[bcrypt]==1.7.4","bcrypt==4.1.2"]'},
            {"path": ".env", "content": "GEMINI_API_KEY=do-not-expose"},
            {"path": "README.md", "content": "project documentation"},
        ],
        [{"path": "tests/test_auth.py", "content": "def test_register_user(): ..."}],
    )
    assert "app/utils/security.py" in context
    assert "app/services/auth_service.py" in context
    assert "requirements.txt" in context
    assert "GEMINI_API_KEY" not in context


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


def test_debug_endpoint_service_is_disabled_without_running_tests_or_llm(monkeypatch):
    from fastapi import HTTPException

    def unexpected_call(*_args, **_kwargs):
        pytest.fail("Disabled Debugger must not call an LLM or test runner.")

    monkeypatch.setattr("app.services.agent_service.TestRunner.run_tests", unexpected_call)
    with pytest.raises(HTTPException) as error:
        run_project_debugging(None, "project", "test-run")
    assert error.value.status_code == 410


def test_missing_test_run_id_skips_debugger_without_crashing():
    calls = {"debugger": 0}

    def runner(state):
        return {
            "status": "failed",
            "summary": {"total": 0, "passed": 0, "failed": 0, "errors": 1},
            "pre_execution": True,
            "failed_tests": [],
        }

    def debugger(state):
        calls["debugger"] += 1
        return {"debugger_result": {"patches": [{"file_path": "app.py"}]}}

    graph = build_self_correction_graph(runner, lambda state, patches: [], debugger=debugger)
    result = graph.invoke({"debug_iteration": 0, "applied_patches": [], "failed_tests": [], "test_results": None})

    assert calls["debugger"] == 0
    assert result["debugging_status"] == "disabled"


def test_valid_failed_run_does_not_schedule_debugger():
    from app.agents.graph import debug_decision

    state = {
        "test_run_id": "valid-run",
        "pre_execution": False,
        "debuggable": True,
        "debug_iteration": 0,
        "debugging_status": "testing",
        "failed_tests": [{"test_name": "test_login", "error_message": "assert failed"}],
        "test_results": {"total": 1, "failed": 1, "errors": 0},
    }
    assert debug_decision(state) == "end"


def test_self_correction_graph_runs_tests_once_without_patching():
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
    result = graph.invoke({
        "test_run_id": "valid-run",
        "debug_iteration": 0,
        "applied_patches": [],
        "failed_tests": [],
    })
    assert calls == {"tests": 1, "patches": 0}
    assert result.get("applied_patches", []) == []


def test_production_graph_executes_tests_and_ends_on_success(monkeypatch):
    from app.agents import graph as graph_module

    monkeypatch.setattr(graph_module, "planner_node", lambda state: {"planning_result": {"ok": True}, "agent_status": "completed"})
    monkeypatch.setattr(graph_module, "architect_node", lambda state: {"architecture_result": {"ok": True}, "agent_status": "completed"})
    developer_output = {
        "project_summary": "Generated application",
        "files": [{
            "path": "app.py",
            "type": "source",
            "language": "python",
            "purpose": "entry point",
            "content": "def main():\n    return 1\n",
        }],
    }
    monkeypatch.setattr(graph_module, "developer_node", lambda state: {
        "developer_result": developer_output,
        "generated_files": [{"path": "app.py", "content": "def main():\n    return 1\n"}],
        "current_agent": "developer",
        "agent_status": "completed",
    })
    monkeypatch.setattr(graph_module, "reviewer_node", lambda state: {
        "review_summary": "ok",
        "quality_status": "passed",
        "agent_status": "completed",
    })
    monkeypatch.setattr(graph_module, "documentation_node", lambda state: {"documentation_status": "completed", "agent_status": "completed"})
    monkeypatch.setattr(graph_module, "deployment_node", lambda state: {"deployment_status": "completed", "agent_status": "completed"})
    monkeypatch.setattr(graph_module, "testing_node", lambda state: {
        "test_plan": {"test_suites": []},
        "test_files": [{"path": "tests/test_app.py", "content": "def test_ok(): pass"}],
        "testing_status": "completed",
        "agent_status": "completed",
    })
    calls = []
    graph = build_agent_graph(
        test_runner=lambda state: calls.append("test") or {
            "status": "completed",
            "summary": {"total": 1, "passed": 1, "failed": 0, "errors": 0},
            "failed_tests": [],
            "results": [],
        },
        patch_applier=lambda state, patches: [],
    )
    result = graph.invoke({"project_id": "project", "errors": [], "agent_messages": [], "debug_iteration": 0, "applied_patches": []})
    assert calls == ["test"]
    assert result["test_results"]["passed"] == 1


def test_production_graph_does_not_debug_or_retest_failed_execution(monkeypatch):
    from app.agents import graph as graph_module

    monkeypatch.setattr(graph_module, "planner_node", lambda state: {"planning_result": {"ok": True}, "agent_status": "completed"})
    monkeypatch.setattr(graph_module, "architect_node", lambda state: {"architecture_result": {"ok": True}, "agent_status": "completed"})
    developer_output = {
        "project_summary": "Generated application",
        "files": [{
            "path": "app.py",
            "type": "source",
            "language": "python",
            "purpose": "entry point",
            "content": "def main():\n    return 1\n",
        }],
    }
    monkeypatch.setattr(graph_module, "developer_node", lambda state: {
        "developer_result": developer_output,
        "generated_files": [{"path": "app.py", "content": "def main():\n    return 1\n"}],
        "current_agent": "developer",
        "agent_status": "completed",
    })
    monkeypatch.setattr(graph_module, "reviewer_node", lambda state: {
        "review_summary": "ok",
        "quality_status": "passed",
        "agent_status": "completed",
    })
    monkeypatch.setattr(graph_module, "documentation_node", lambda state: {"documentation_status": "completed", "agent_status": "completed"})
    monkeypatch.setattr(graph_module, "deployment_node", lambda state: {"deployment_status": "completed", "agent_status": "completed"})
    monkeypatch.setattr(graph_module, "testing_node", lambda state: {
        "test_plan": {"test_suites": []}, "test_files": [], "testing_status": "completed", "agent_status": "completed",
    })
    counts = {"tests": 0, "patches": 0}

    def runner(state):
        counts["tests"] += 1
        if counts["tests"] == 1:
            return {"status": "failed", "summary": {"total": 1, "passed": 0, "failed": 1, "errors": 0}, "failed_tests": [{"test_name": "test_fix"}]}
        return {"status": "completed", "summary": {"total": 1, "passed": 1, "failed": 0, "errors": 0}, "failed_tests": []}

    graph = build_agent_graph(
        test_runner=runner,
        patch_applier=lambda state, patches: counts.__setitem__("patches", counts["patches"] + 1) or ["app.py"],
        debugger=lambda state: {"debugger_result": {"patches": [{"file_path": "app.py"}]}},
    )
    result = graph.invoke({
        "project_id": "project",
        "test_run_id": "valid-run",
        "errors": [],
        "agent_messages": [],
        "debug_iteration": 0,
        "applied_patches": [],
    })
    assert counts == {"tests": 1, "patches": 0}
    assert result["test_results"]["failed"] == 1


def test_debug_api_returns_gone_without_execution():
    response = client.post(
        "/api/projects/project/agents/debug",
        json={"project_id": "project", "test_run_id": "test-run"},
    )
    assert response.status_code == 410
    assert response.json()["detail"] == "Debugger execution is not available."
