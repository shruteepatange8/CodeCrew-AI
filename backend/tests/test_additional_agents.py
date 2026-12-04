from pathlib import Path

import pytest

from app.agents.deployment_agent import deployment_node
from app.agents.documentation_agent import documentation_node
from app.agents.graph import build_agent_graph
from app.agents.reviewer_agent import reviewer_node
from app.services.agent_service import _is_successful_workflow_state
from app.schemas.deployment import DeploymentArtifact, DeploymentOutput
from app.schemas.documentation import DocumentationArtifact, DocumentationOutput
from app.schemas.review import ReviewFinding, ReviewOutput


def _state():
    return {
        "project_id": "additional-agents",
        "project_name": "Additional Agents",
        "requirement": "Build a secure API.",
        "technology_stack": "Python FastAPI",
        "rag_context": "Prior API convention: use /health and bearer authentication.",
        "planning_result": {"project_summary": "Plan"},
        "architecture_result": {"architecture_summary": "Architecture"},
        "developer_result": {
            "project_summary": "Generated API",
            "files": [{
                "path": "app/main.py",
                "type": "source",
                "language": "python",
                "purpose": "API entry point",
                "content": "from fastapi import FastAPI\napp = FastAPI()\n",
            }],
        },
        "generated_files": [
            {"path": "app/main.py", "content": "from fastapi import FastAPI\napp = FastAPI()\n", "type": "source"}
        ],
        "agent_messages": [],
        "errors": [],
    }


class _AdditionalAgentLLM:
    def __init__(self):
        self.prompts = []

    def generate_structured(self, prompt, response_model, system_instruction=None):
        self.prompts.append(prompt)
        if response_model is ReviewOutput:
            return ReviewOutput(
                review_summary="One security improvement is recommended.",
                quality_status="review_required",
                findings=[ReviewFinding(
                    severity="medium",
                    category="security",
                    description="Authentication configuration is not shown.",
                    suggestion="Document the required authentication configuration.",
                    file_path="app/main.py",
                )],
            )
        if response_model is DocumentationOutput:
            return DocumentationOutput(
                project_summary="Documented API",
                files=[DocumentationArtifact(path="README.md", content="# Additional Agents\n\n## Setup\nRun the API.")],
            )
        return DeploymentOutput(
            deployment_summary="Container-ready FastAPI project.",
            environment_variables=["LLM_API_KEY"],
            missing_configuration=["Production database URL"],
            deployment_instructions=["Build the image locally.", "Review environment variables before deployment."],
            files=[DeploymentArtifact(path="Dockerfile", content="FROM python:3.13-slim")],
        )


def test_reviewer_is_not_executed_while_documentation_and_deployment_receive_rag_context():
    llm = _AdditionalAgentLLM()
    state = _state()

    review = reviewer_node(state, llm)
    documentation = documentation_node(state, llm)
    deployment = deployment_node(state, llm)

    assert review["quality_status"] == "monitor_only"
    assert review["review_findings"] == []
    assert "review_summary" not in review
    assert documentation["documentation_files"][0]["path"] == "README.md"
    assert deployment["deployment_files"][0]["path"] == "Dockerfile"
    assert len(llm.prompts) == 2
    assert all("Prior API convention" in prompt for prompt in llm.prompts)


def test_additional_agents_reject_invalid_deployment_input():
    result = deployment_node(
        {
            "project_name": "",
            "technology_stack": "",
            "generated_files": [],
            "agent_messages": [],
            "errors": [],
        },
        _AdditionalAgentLLM(),
    )
    assert result["agent_status"] == "failed"
    assert result["deployment_status"] == "failed"
    assert "required" in result["errors"][0]


def test_default_graph_runs_documentation_after_review_before_deployment(monkeypatch):
    import app.agents.graph as graph_module

    calls = []
    documentation_calls = []

    def node(name, output):
        def run(state):
            calls.append(name)
            return {**output, "current_agent": name, "agent_status": "completed"}
        return run

    def documentation(state):
        documentation_calls.append("documentation")
        return node("documentation", {"documentation_status": "completed"})(state)

    monkeypatch.setattr(graph_module, "planner_node", node("planner", {"planning_result": {"ok": True}}))
    monkeypatch.setattr(graph_module, "architect_node", node("architect", {"architecture_result": {"ok": True}}))
    developer_output = {
        "project_summary": "Generated API",
        "files": [{
            "path": "app.py",
            "type": "source",
            "language": "python",
            "purpose": "API entry point",
            "content": "app = object()\n",
        }],
    }
    monkeypatch.setattr(
        graph_module,
        "developer_node",
        node("developer", {
            "developer_result": developer_output,
            "generated_files": [{
                "path": "app.py",
                "content": "app = object()\n",
            }],
        }),
    )
    monkeypatch.setattr(
        graph_module,
        "reviewer_node",
        node("reviewer", {
            "quality_status": "passed",
            "review_summary": "Review passed.",
        }),
    )
    monkeypatch.setattr(graph_module, "documentation_node", documentation)
    monkeypatch.setattr(graph_module, "deployment_node", node("deployment", {"deployment_status": "completed"}))
    monkeypatch.setattr(graph_module, "testing_node", node("testing", {"test_plan": {"ok": True}}))

    graph = build_agent_graph(
        test_runner=lambda state: {"status": "completed", "summary": {"total": 1, "passed": 1, "failed": 0, "errors": 0}, "failed_tests": []},
        patch_applier=lambda state, patches: [],
    )
    result = graph.invoke({**_state(), "agent_status": "running", "current_agent": "start"})

    assert calls == [
        "planner",
        "architect",
        "developer",
        "reviewer",
        "documentation",
        "deployment",
        "testing",
    ]
    assert documentation_calls == ["documentation"]
    assert result["documentation_status"] == "completed"
    assert result["current_agent"] == "test_runner"
    assert result["agent_status"] == "completed"
    assert result["testing_status"] == "completed"
    assert result["test_results"]["passed"] == 1


def test_workflow_does_not_execute_debugger_or_retry_tests():
    test_run_count = 0
    debugger_calls = []

    def run_tests(_state):
        nonlocal test_run_count
        test_run_count += 1
        return {
            "status": "failed",
            "summary": {"total": 1, "passed": 0, "failed": 1, "errors": 0},
            "results": [{"test_name": "test_health", "status": "failed"}],
            "failed_tests": [{"test_name": "test_health", "error_message": "Expected 200"}],
        }

    def debug(_state):
        debugger_calls.append(True)
        return {
            "current_agent": "debugger",
            "debugger_result": {"patches": [{"path": "app/main.py"}]},
        }

    def patcher(*_args):
        raise AssertionError("Patch application must not run in the workflow")

    graph = build_agent_graph(
        start_at="test_runner",
        test_runner=run_tests,
        debugger=debug,
        patch_applier=patcher,
    )
    events = list(graph.stream({
        **_state(),
        "current_agent": "testing",
        "agent_status": "completed",
        "test_run_id": "test-run-correction",
        "test_results": {},
        "failed_tests": [],
    }, stream_mode="values"))

    assert [event["current_agent"] for event in events[1:]] == ["test_runner"]
    assert test_run_count == 1
    assert debugger_calls == []


def test_reviewer_rejection_stops_workflow_and_preserves_findings(monkeypatch):
    import app.agents.graph as graph_module

    documentation_calls = []
    finding = {
        "severity": "high",
        "category": "security",
        "description": "Authentication configuration is missing.",
        "suggestion": "Add authentication.",
        "file_path": "app/main.py",
    }
    monkeypatch.setattr(
        graph_module,
        "reviewer_node",
        lambda _state: {
            "current_agent": "reviewer",
            "agent_status": "completed",
            "quality_status": "failed",
            "review_summary": "Security requirements are not met.",
            "review_findings": [finding],
            "errors": [],
        },
    )
    monkeypatch.setattr(
        graph_module,
        "documentation_node",
        lambda _state: documentation_calls.append(True) or {},
    )

    graph = build_agent_graph(start_at="reviewer")
    result = graph.invoke({**_state(), "agent_status": "running"})

    assert documentation_calls == []
    assert result["agent_status"] == "failed"
    assert result["review_findings"] == [finding]
    assert any("did not approve" in error for error in result["errors"])


def test_all_skipped_tests_cannot_complete_workflow(monkeypatch):
    import app.agents.graph as graph_module

    monkeypatch.setattr(
        graph_module,
        "planner_node",
        lambda _state: {},
    )
    monkeypatch.setattr(
        graph_module,
        "reviewer_node",
        lambda _state: {},
    )
    graph = build_agent_graph(
        start_at="test_runner",
        test_runner=lambda _state: {
            "status": "completed",
            "summary": {
                "total": 2,
                "passed": 0,
                "failed": 0,
                "errors": 0,
                "skipped": 2,
            },
            "failed_tests": [],
        },
    )
    state = {
        **_state(),
        "current_agent": "test_runner",
        "agent_status": "completed",
        "quality_status": "passed",
        "review_summary": "Review passed.",
        "documentation_status": "completed",
        "deployment_status": "completed",
        "testing_status": "completed",
        "test_files": [{"path": "tests/test_app.py"}],
        "test_run_id": "test-run",
    }

    result = graph.invoke(state)

    assert result["testing_status"] == "completed"
    assert result["test_results"]["skipped"] == 2
    assert not _is_successful_workflow_state(result)


def test_workflow_completion_requires_active_agent_outputs_not_debugger_or_security():
    state = {
        **_state(),
        "current_agent": "test_runner",
        "agent_status": "completed",
        "quality_status": "monitor_only",
        "documentation_status": "completed",
        "deployment_status": "completed",
        "testing_status": "completed",
        "test_files": [{"path": "tests/test_app.py"}],
        "test_results": {"total": 1, "passed": 1, "failed": 0, "errors": 0, "skipped": 0},
        "failed_tests": [],
    }

    assert _is_successful_workflow_state(state)


@pytest.mark.parametrize(
    "generated_files",
    [
        [],
        [{"path": "app.py", "content": "  "}],
    ],
)
def test_graph_blocks_reviewer_when_generated_code_is_missing_or_empty(
    generated_files, monkeypatch
):
    import app.agents.graph as graph_module

    reviewer_calls = []
    developer_result = {
        "project_summary": "Generated API",
        "files": [{
            "path": "app.py",
            "type": "source",
            "language": "python",
            "purpose": "API entry point",
            "content": "app = object()\n",
        }],
    }
    monkeypatch.setattr(
        graph_module,
        "developer_node",
        lambda state: {
            "developer_result": developer_result,
            "generated_files": generated_files,
            "current_agent": "developer",
            "agent_status": "completed",
            "errors": [],
        },
    )
    monkeypatch.setattr(
        graph_module,
        "reviewer_node",
        lambda state: reviewer_calls.append(state) or {"agent_status": "completed"},
    )

    graph = build_agent_graph(
        start_at="developer",
        test_runner=lambda state: {"status": "completed", "summary": {}, "failed_tests": []},
        patch_applier=lambda state, patches: [],
    )
    result = graph.invoke({
        "current_agent": "developer",
        "agent_status": "running",
        "agent_messages": [],
        "errors": [],
    })

    assert reviewer_calls == []
    assert result["current_agent"] == "developer"
    assert result["agent_status"] == "failed"
    assert any("Developer Agent Error" in error for error in result["errors"])


def test_documentation_remains_available_as_an_explicit_graph_start(monkeypatch):
    import app.agents.graph as graph_module

    calls = []

    def node(name, output):
        def run(state):
            calls.append(name)
            return {**output, "current_agent": name, "agent_status": "completed"}
        return run

    monkeypatch.setattr(graph_module, "documentation_node", node("documentation", {"documentation_status": "completed"}))
    monkeypatch.setattr(graph_module, "deployment_node", node("deployment", {"deployment_status": "completed"}))
    monkeypatch.setattr(graph_module, "testing_node", node("testing", {"test_plan": {"ok": True}}))

    graph = build_agent_graph(
        test_runner=lambda state: {"status": "completed", "summary": {"total": 1, "passed": 1, "failed": 0, "errors": 0}, "failed_tests": []},
        patch_applier=lambda state, patches: [],
        start_at="documentation",
    )
    result = graph.invoke({**_state(), "agent_status": "running", "current_agent": "start"})

    assert calls == ["documentation", "deployment", "testing"]
    assert result["documentation_status"] == "completed"
    assert result["test_results"]["passed"] == 1


def test_additional_agent_llm_failure_is_structured():
    class BrokenLLM:
        def generate_structured(self, *args, **kwargs):
            raise ValueError("malformed response")

    result = documentation_node(_state(), BrokenLLM())
    assert result["agent_status"] == "failed"
    assert result["documentation_status"] == "failed"
    assert result["documentation_files"] == []
