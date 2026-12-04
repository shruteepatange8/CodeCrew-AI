import pytest
import time
from fastapi.testclient import TestClient
from pydantic import BaseModel
from app.main import app
from app.services.llm_service import LLMService, LLMConfigurationError, LLMExecutionError, llm_service
from app.schemas.agent_planning import ProjectPlan, DevelopmentTask
from app.schemas.agent_architecture import ArchitecturePlan, ComponentSpec, DataEntity, APIEndpointSpec
from app.schemas.developer import DeveloperOutput, GeneratedFile
from app.schemas.review import ReviewOutput, ReviewFinding
from app.schemas.documentation import DocumentationOutput, DocumentationArtifact
from app.schemas.deployment import DeploymentOutput, DeploymentArtifact
from app.schemas.agent_testing import TestingOutput, TestSuite, TestCase, GeneratedTestFile
from app.agents.state import AgentState
from app.agents.planner_agent import planner_node
from app.agents.architect_agent import architect_node
from app.agents.developer_agent import developer_node
from app.agents.reviewer_agent import reviewer_node
from app.agents.documentation_agent import documentation_node
from app.services.project_generator import ProjectGenerator

client = TestClient(app)


def wait_for_execution(project_id, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        response = client.get(f"/api/projects/{project_id}/agents/executions")
        if response.status_code == 200:
            status = response.json()
            if status["status"] in {"completed", "failed", "interrupted"}:
                return status
        time.sleep(0.1)
    pytest.fail("Workflow execution did not reach a terminal status")


class _RetryResponse(BaseModel):
    value: str


class _FakeGeminiResponse:
    text = '{"value": "ok"}'


class _DeveloperGeminiResponse:
    text = (
        '{"project_summary":"Developer recovered","files":[{"path":"backend/app.py",'
        '"type":"source","language":"python","purpose":"main","content":"def main(): return 1"}]}'
    )


class _FakeGeminiModels:
    def __init__(self, outcomes):
        self.outcomes = iter(outcomes)
        self.calls = 0

    def generate_content(self, **kwargs):
        self.calls += 1
        outcome = next(self.outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class _FakeGeminiClient:
    def __init__(self, outcomes):
        self.models = _FakeGeminiModels(outcomes)


class MockLLMServiceSuccess(LLMService):
    """Mock LLM Service returning valid Pydantic models for testing."""

    def generate_structured(self, prompt, response_model, system_instruction=None):
        if response_model == ProjectPlan:
            return ProjectPlan(
                project_summary="Mock Student Management System Plan",
                functional_modules=["Authentication", "Student Management", "Attendance", "Admin Dashboard"],
                development_tasks=[
                    DevelopmentTask(
                        id="TASK-001",
                        title="Setup Database Schemas",
                        description="Initialize PostgreSQL tables for users, students, and attendance.",
                        priority="high",
                        dependencies=[]
                    ),
                    DevelopmentTask(
                        id="TASK-002",
                        title="Implement Auth Endpoints",
                        description="Create JWT login and registration endpoints.",
                        priority="high",
                        dependencies=["TASK-001"]
                    )
                ],
                technical_requirements=["FastAPI REST API", "SQLAlchemy ORM", "React + Tailwind UI"]
            )
        elif response_model == ArchitecturePlan:
            # Assert that Architect received Planner context in prompt
            assert "Context from Planner Agent:" in prompt or "TASK-001" in prompt or "Student Management System" in prompt
            return ArchitecturePlan(
                architecture_summary="Mock 3-Tier Web Architecture",
                components=[
                    ComponentSpec(name="React Frontend", description="Single page application", technology="React + Vite"),
                    ComponentSpec(name="FastAPI Backend", description="RESTful API service", technology="FastAPI"),
                    ComponentSpec(name="Database", description="Relational data store", technology="PostgreSQL")
                ],
                data_models=[
                    DataEntity(
                        name="Student",
                        description="Student profile model",
                        fields=[],
                        relationships=[]
                    )
                ],
                api_endpoints=[
                    APIEndpointSpec(
                        method="GET",
                        path="/api/students",
                        summary="List students",
                        response_model="List[Student]"
                    )
                ],
                project_structure=["frontend/", "backend/"],
                technology_decisions=["Use FastAPI for high-performance async APIs"]
            )
        elif response_model == DeveloperOutput:
            assert "Context from Planner Agent" in prompt or "Context from Architect Agent" in prompt or "Student Management System" in prompt
            return DeveloperOutput(
                project_summary="Mock generated Student Management System project",
                files=[
                    GeneratedFile(
                        path="frontend/src/App.jsx",
                        type="source",
                        language="javascript",
                        purpose="Main React application entry",
                        content="export default function App() { return <div>Student Management System</div>; }"
                    ),
                    GeneratedFile(
                        path="frontend/index.html",
                        type="config",
                        language="html",
                        purpose="Vite HTML entry point",
                        content=(
                            '<div id="root"></div>'
                            '<script type="module" src="/src/main.jsx"></script>'
                        ),
                    ),
                    GeneratedFile(
                        path="frontend/src/main.jsx",
                        type="source",
                        language="javascript",
                        purpose="React application entry point",
                        content=(
                            'import React from "react";\n'
                            'import { createRoot } from "react-dom/client";\n'
                            'import App from "./App.jsx";\n'
                            'import "./styles.css";\n'
                            'createRoot(document.getElementById("root")).render(<App />);\n'
                        ),
                    ),
                    GeneratedFile(
                        path="frontend/src/styles.css",
                        type="source",
                        language="css",
                        purpose="Application styles",
                        content="body { font-family: sans-serif; }\n",
                    ),
                    GeneratedFile(
                        path="frontend/package.json",
                        type="config",
                        language="json",
                        purpose="Vite application package configuration",
                        content=(
                            '{"name":"student-management-ui","private":true,"type":"module",'
                            '"scripts":{"build":"vite build"},'
                            '"dependencies":{"react":"^18.2.0","react-dom":"^18.2.0"},'
                            '"devDependencies":{"vite":"^5.4.0"}}'
                        ),
                    ),
                    GeneratedFile(
                        path="backend/app/main.py",
                        type="source",
                        language="python",
                        purpose="FastAPI app entry point",
                        content="from fastapi import FastAPI\napp = FastAPI()\n"
                    )
                ]
            )
        elif response_model == ReviewOutput:
            assert "Review the generated project" in prompt or "quality and security issues" in prompt
            return ReviewOutput(
                review_summary="The generated project is structurally sound and secure for a starter implementation.",
                quality_status="passed",
                findings=[
                    ReviewFinding(
                        severity="low",
                        category="quality",
                        description="The generated entry point is intentionally minimal and should be expanded with real app routes.",
                        suggestion="Add domain-specific routes, validation, and error handling before production use.",
                        file_path="backend/app/main.py",
                    )
                ],
            )
        elif response_model == DocumentationOutput:
            assert "README" in prompt or "architecture notes" in prompt or "Project Name" in prompt
            return DocumentationOutput(
                project_summary="Documentation for the Student Management System project.",
                files=[
                    DocumentationArtifact(
                        path="README.md",
                        content="# Student Management System\n\n## Overview\nThis project provides a student management workflow.\n\n## Run\n1. Start the backend.\n2. Start the frontend.\n",
                    ),
                    DocumentationArtifact(
                        path="docs/architecture.md",
                        content="# Architecture\n\n- React frontend\n- FastAPI backend\n- PostgreSQL database\n",
                    ),
                ],
            )
        elif response_model == DeploymentOutput:
            assert "deployment" in prompt.lower() or "environment variable" in prompt.lower()
            return DeploymentOutput(
                deployment_summary="Deployment configuration is ready for local review.",
                environment_variables=["LLM_API_KEY"],
                missing_configuration=["Production database URL"],
                deployment_instructions=["Build the container locally before deployment."],
                files=[
                    DeploymentArtifact(
                        path="Dockerfile",
                        content="FROM python:3.13-slim\n",
                    )
                ],
            )
        elif response_model == TestingOutput:
            return TestingOutput(
                test_summary="Mock test suite for Student Management System",
                test_suites=[
                    TestSuite(
                        name="Auth Tests",
                        description="Auth endpoint tests",
                        target_module="app.api.v1.auth",
                        test_cases=[
                            TestCase(
                                id="AUTH-001",
                                name="test_login",
                                description="test login",
                                type="integration",
                                target="POST /api/v1/auth/login",
                                expected_result="200 OK",
                                priority="high"
                            )
                        ]
                    )
                ],
                test_files=[
                    GeneratedTestFile(
                        path="tests/test_main.py",
                        type="test",
                        language="python",
                        purpose="Main test",
                        content="def test_sample(): assert 1 + 1 == 2\n"
                    )
                ]
            )
        raise ValueError(f"Unsupported mock response model {response_model}")


def test_llm_service_missing_api_key():
    """Verify LLMService raises LLMConfigurationError when API key is empty."""
    service = LLMService(api_key="")
    with pytest.raises(LLMConfigurationError) as exc_info:
        service.generate_structured("Prompt", ProjectPlan)
    assert "Gemini API Key is missing" in str(exc_info.value)


def test_llm_service_retries_503_then_succeeds(monkeypatch):
    service = LLMService(api_key="mock_key")
    fake_client = _FakeGeminiClient([
        RuntimeError("503 UNAVAILABLE: temporary service unavailable"),
        RuntimeError("503 UNAVAILABLE: temporary service unavailable"),
        _FakeGeminiResponse(),
    ])
    monkeypatch.setattr(service, "_get_genai_client", lambda agent_name=None: fake_client)
    delays = []
    monkeypatch.setattr("app.services.llm_service.time.sleep", delays.append)
    monkeypatch.setattr("app.services.llm_service.random.uniform", lambda *_: 0.0)

    result = service.generate_structured("Prompt", _RetryResponse)

    assert result.value == "ok"
    assert fake_client.models.calls == 3
    assert delays == [0.5, 1.0]


def test_llm_service_preserves_error_after_all_503_retries(monkeypatch):
    service = LLMService(api_key="mock_key")
    original_error = RuntimeError("503 UNAVAILABLE: high demand")
    fake_client = _FakeGeminiClient([original_error] * 4)
    monkeypatch.setattr(service, "_get_genai_client", lambda agent_name=None: fake_client)
    delays = []
    monkeypatch.setattr("app.services.llm_service.time.sleep", delays.append)
    monkeypatch.setattr("app.services.llm_service.random.uniform", lambda *_: 0.0)

    with pytest.raises(LLMExecutionError, match="temporarily unavailable \\(HTTP 503\\)"):
        service.generate_structured("Prompt", _RetryResponse)

    assert fake_client.models.calls == 4
    assert delays == [0.5, 1.0, 2.0]


def test_gemini_503_retry_after_header_is_respected(monkeypatch):
    service = LLMService(api_key="mock_key")

    class _GeminiServiceUnavailable(RuntimeError):
        status_code = 503

        def __init__(self):
            super().__init__("503 UNAVAILABLE: temporary service unavailable")
            self.response = type(
                "Response",
                (),
                {"headers": {"Retry-After": "7"}},
            )()

    fake_client = _FakeGeminiClient([
        _GeminiServiceUnavailable(),
        _FakeGeminiResponse(),
    ])
    monkeypatch.setattr(service, "_get_genai_client", lambda agent_name=None: fake_client)
    delays = []
    monkeypatch.setattr("app.services.llm_service.time.sleep", delays.append)

    result = service.generate_structured("Prompt", _RetryResponse)

    assert result.value == "ok"
    assert fake_client.models.calls == 2
    assert delays == [7.0]


@pytest.mark.parametrize("status_code", [503, 504])
def test_developer_agent_recovers_after_transient_service_error(status_code, monkeypatch):
    service = LLMService(api_key="mock_key")
    fake_client = _FakeGeminiClient([
        RuntimeError(f"{status_code} UNAVAILABLE: temporary service unavailable"),
        _DeveloperGeminiResponse(),
    ])
    monkeypatch.setattr(service, "_get_genai_client", lambda agent_name=None: fake_client)
    monkeypatch.setattr("app.services.llm_service.time.sleep", lambda *_: None)
    monkeypatch.setattr("app.services.llm_service.random.uniform", lambda *_: 0.0)

    state = {
        "project_id": "developer-recovery",
        "project_name": "Recovery Project",
        "requirement": "Build a recovery service.",
        "technology_stack": "FastAPI",
        "planning_result": {"project_summary": "Plan"},
        "architecture_result": {"architecture_summary": "Architecture"},
        "agent_messages": [],
        "errors": [],
    }
    result = developer_node(state, llm_service=service)

    assert result["agent_status"] == "completed"
    assert len(result["generated_files"]) == 1
    assert fake_client.models.calls == 2


@pytest.mark.parametrize("status_code", [503, 504])
def test_developer_agent_persists_exhausted_service_error(status_code, monkeypatch):
    service = LLMService(api_key="mock_key")
    fake_client = _FakeGeminiClient([
        RuntimeError(f"{status_code} UNAVAILABLE: temporary service unavailable"),
    ] * 4)
    monkeypatch.setattr(service, "_get_genai_client", lambda agent_name=None: fake_client)
    monkeypatch.setattr("app.services.llm_service.time.sleep", lambda *_: None)
    monkeypatch.setattr("app.services.llm_service.random.uniform", lambda *_: 0.0)

    state = {
        "project_id": "developer-exhausted",
        "project_name": "Exhausted Project",
        "requirement": "Build a service.",
        "technology_stack": "FastAPI",
        "planning_result": {"project_summary": "Plan"},
        "architecture_result": {"architecture_summary": "Architecture"},
        "agent_messages": [],
        "errors": [],
    }
    result = developer_node(state, llm_service=service)

    assert result["agent_status"] == "failed"
    assert result["generation_status"] == "failed"
    assert any(f"HTTP {status_code}" in error for error in result["errors"])
    assert fake_client.models.calls == 4
    assert result["developer_result"] is None
    assert result["generated_files"] == []


def test_developer_agent_failure_preserves_existing_outputs():
    class _FailingLLMService:
        def generate_structured(self, *args, **kwargs):
            raise LLMExecutionError(
                "The LLM API is temporarily unavailable (HTTP 503).",
                status_code=503,
            )

    existing_file = {
        "path": "backend/app.py",
        "type": "source",
        "language": "python",
        "purpose": "main",
        "content": "def main(): return 1\n",
    }
    existing_result = DeveloperOutput(
        project_summary="Previously generated project",
        files=[GeneratedFile(**existing_file)],
    ).model_dump()
    state = {
        "project_id": "developer-preservation",
        "project_name": "Preserved Project",
        "requirement": "Build a service.",
        "technology_stack": "FastAPI",
        "planning_result": {"project_summary": "Plan"},
        "architecture_result": {"architecture_summary": "Architecture"},
        "developer_result": existing_result,
        "generated_files": [existing_file],
        "workspace_path": "existing-workspace",
        "agent_messages": [],
        "errors": [],
    }

    result = developer_node(state, llm_service=_FailingLLMService())

    assert result["agent_status"] == "failed"
    assert result["developer_result"] == existing_result
    assert result["generated_files"] == [existing_file]
    assert result["workspace_path"] == "existing-workspace"


def test_llm_service_does_not_retry_permanent_error(monkeypatch):
    service = LLMService(api_key="mock_key")
    fake_client = _FakeGeminiClient([RuntimeError("400 INVALID_ARGUMENT")])
    monkeypatch.setattr(service, "_get_genai_client", lambda agent_name=None: fake_client)
    delays = []
    monkeypatch.setattr("app.services.llm_service.time.sleep", delays.append)

    with pytest.raises(LLMExecutionError, match="HTTP 400"):
        service.generate_structured("Prompt", _RetryResponse)

    assert fake_client.models.calls == 1
    assert delays == []


def test_planner_agent_node():
    """Verify Planner Agent node updates state with valid ProjectPlan."""
    mock_llm = MockLLMServiceSuccess(api_key="mock_key")
    initial_state: AgentState = {
        "project_id": "test-123",
        "project_name": "Student Management System",
        "requirement": "Build a student management system with authentication and CRUD.",
        "technology_stack": "React, FastAPI, PostgreSQL",
        "planning_result": None,
        "architecture_result": None,
        "current_agent": "start",
        "agent_status": "running",
        "agent_messages": [],
        "errors": []
    }

    result = planner_node(initial_state, llm_service=mock_llm)
    assert result["agent_status"] == "completed"
    assert result["planning_result"] is not None
    assert result["planning_result"]["project_summary"] == "Mock Student Management System Plan"
    assert len(result["planning_result"]["development_tasks"]) == 2


def test_planner_rejects_missing_requirement_before_llm_call():
    class UnexpectedLLM:
        def generate_structured(self, *args, **kwargs):
            raise AssertionError("LLM must not be called")

    result = planner_node(
        {"project_name": "A project", "requirement": " ", "technology_stack": "FastAPI", "errors": [], "agent_messages": []},
        llm_service=UnexpectedLLM(),
    )
    assert result["agent_status"] == "failed"
    assert "requirement" in result["errors"][0]


def test_architect_rejects_invalid_planner_output():
    result = architect_node(
        {
            "project_name": "A project",
            "requirement": "Build an API",
            "technology_stack": "FastAPI",
            "planning_result": {"not": "a plan"},
            "errors": [],
            "agent_messages": [],
            "agent_status": "completed",
        },
        llm_service=object(),
    )
    assert result["agent_status"] == "failed"
    assert "Invalid Planner output" in result["errors"][0]


def test_architect_agent_node_receives_planner_output():
    """Verify Architect Agent node receives and processes Planner output context."""
    mock_llm = MockLLMServiceSuccess(api_key="mock_key")
    planner_output = {
        "project_summary": "Mock Plan",
        "functional_modules": ["Auth"],
        "development_tasks": [{"id": "TASK-001", "title": "DB Setup", "description": "Setup DB", "priority": "high", "dependencies": []}],
        "technical_requirements": ["FastAPI"]
    }

    state_with_plan: AgentState = {
        "project_id": "test-123",
        "project_name": "Student Management System",
        "requirement": "Build a student management system.",
        "technology_stack": "React, FastAPI, PostgreSQL",
        "planning_result": planner_output,
        "architecture_result": None,
        "current_agent": "planner",
        "agent_status": "completed",
        "agent_messages": [],
        "errors": []
    }

    result = architect_node(state_with_plan, llm_service=mock_llm)
    assert result["agent_status"] == "completed"
    assert result["architecture_result"] is not None
    assert result["architecture_result"]["architecture_summary"] == "Mock 3-Tier Web Architecture"


def test_developer_agent_node_receives_planner_and_architect_output():
    """Verify Developer Agent uses Planner and Architect output to generate structured files."""
    mock_llm = MockLLMServiceSuccess(api_key="mock_key")
    state: AgentState = {
        "project_id": "test-123",
        "project_name": "Student Management System",
        "requirement": "Build a Student Management System with authentication and student CRUD.",
        "technology_stack": "React, FastAPI, PostgreSQL",
        "planning_result": {
            "project_summary": "Mock Plan",
            "functional_modules": ["Authentication", "Student Management"],
            "development_tasks": [{"id": "TASK-001", "title": "DB Setup", "description": "Setup DB", "priority": "high", "dependencies": []}],
            "technical_requirements": ["FastAPI"]
        },
        "architecture_result": {
            "architecture_summary": "Mock Architecture",
            "components": [{"name": "Frontend", "description": "UI", "technology": "React"}],
            "data_models": [],
            "api_endpoints": [],
            "project_structure": ["frontend/", "backend/"],
            "technology_decisions": ["Use React"]
        },
        "current_agent": "architect",
        "agent_status": "completed",
        "agent_messages": [],
        "errors": []
    }

    result = developer_node(state, llm_service=mock_llm)
    assert result["agent_status"] == "completed"
    assert result["generated_files"] is not None
    assert len(result["generated_files"]) >= 2
    assert result["generated_files"][0]["path"] == "frontend/src/App.jsx"


def test_project_generator_rejects_path_traversal():
    """Verify generated file paths are restricted to the generated project workspace."""
    with pytest.raises(ValueError):
        ProjectGenerator.resolve_workspace_path("project-123", "../../evil.py")


def test_project_generator_rejects_empty_generated_content():
    with pytest.raises(ValueError, match="content is empty"):
        ProjectGenerator.generate_project_files(
            "project-123",
            [{"path": "app.py", "content": "  ", "language": "python"}],
        )


def test_project_generator_allows_empty_python_package_initializer():
    generated = ProjectGenerator.generate_project_files(
        "project-123",
        [{"path": "app/__init__.py", "content": "", "language": "python"}],
    )
    assert generated[0]["path"] == "app/__init__.py"
    assert generated[0]["content"] == ""


def test_project_generator_rejects_missing_content():
    with pytest.raises(ValueError, match="content is empty"):
        ProjectGenerator.generate_project_files(
            "project-123",
            [{"path": "app/main.py", "language": "python"}],
        )


def test_developer_agent_returns_clear_error_for_malformed_output():
    class MalformedLLM:
        def generate_structured(self, **kwargs):
            raise ValueError("malformed structured output")

    result = developer_node(
        {
            "project_id": "project-123",
            "project_name": "Test",
            "requirement": "Build an API.",
            "technology_stack": "FastAPI",
            "planning_result": {"project_summary": "Plan"},
            "architecture_result": {"architecture_summary": "Architecture"},
            "agent_messages": [],
            "errors": [],
        },
        llm_service=MalformedLLM(),
    )
    assert result["agent_status"] == "failed"
    assert "malformed structured output" in result["errors"][0]


@pytest.mark.parametrize(
    "invalid_output",
    [
        {
            "files": [{
                "path": "app.py",
                "language": "python",
                "purpose": "entry",
                "content": "def main():\n    return 1\n",
            }],
        },
        {"project_summary": "Missing files"},
        {"project_summary": "Empty files", "files": []},
        {
            "project_summary": "Empty file content",
            "files": [{
                "path": "app.py",
                "language": "python",
                "purpose": "entry",
                "content": "  ",
            }],
        },
    ],
)
def test_developer_agent_rejects_incomplete_output_without_writing(
    invalid_output, monkeypatch
):
    class InvalidLLM:
        def generate_structured(self, **kwargs):
            return invalid_output

    writes = []
    monkeypatch.setattr(
        ProjectGenerator,
        "generate_project_files",
        staticmethod(lambda *args, **kwargs: writes.append(args)),
    )

    result = developer_node(
        {
            "project_id": "invalid-developer-output",
            "project_name": "Invalid output",
            "requirement": "Build an API.",
            "technology_stack": "FastAPI",
            "planning_result": {"project_summary": "Plan"},
            "architecture_result": {"architecture_summary": "Architecture"},
            "agent_messages": [],
            "errors": [],
        },
        llm_service=InvalidLLM(),
    )

    assert result["agent_status"] == "failed"
    assert result["generation_status"] == "failed"
    assert any("DeveloperOutput" in error for error in result["errors"])
    assert result["developer_result"] is None
    assert result["generated_files"] == []
    assert writes == []


def test_developer_agent_prompt_includes_exact_output_schema(monkeypatch):
    captured = {}

    class ValidLLM:
        def generate_structured(self, **kwargs):
            captured.update(kwargs)
            return DeveloperOutput(
                project_summary="Valid application",
                files=[GeneratedFile(
                    path="app.py",
                    language="python",
                    purpose="entry",
                    content="def main():\n    return 1\n",
                )],
            )

    monkeypatch.setattr(
        ProjectGenerator,
        "generate_project_files",
        staticmethod(lambda project_id, files: [
            {"path": item["path"], "content": item["content"]}
            for item in files
        ]),
    )

    result = developer_node(
        {
            "project_id": "developer-schema-prompt",
            "project_name": "Schema prompt",
            "requirement": "Build an API.",
            "technology_stack": "FastAPI",
            "planning_result": {"project_summary": "Plan"},
            "architecture_result": {"architecture_summary": "Architecture"},
            "agent_messages": [],
            "errors": [],
        },
        llm_service=ValidLLM(),
    )

    assert result["agent_status"] == "completed"
    assert "DeveloperOutput Pydantic JSON Schema" in captured["system_instruction"]
    assert '"project_summary"' in captured["system_instruction"]
    assert '"files"' in captured["system_instruction"]


def test_developer_agent_can_regenerate_after_invalid_output():
    class RegeneratingLLM:
        def __init__(self):
            self.calls = 0

        def generate_structured(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return {
                    "project_summary": "Invalid response",
                    "files": [{
                        "path": "app/main.py",
                        "language": "python",
                        "purpose": "entry",
                        "content": "",
                    }],
                }
            return DeveloperOutput(
                project_summary="Valid response",
                files=[GeneratedFile(
                    path="app/main.py",
                    language="python",
                    purpose="entry",
                    content="from fastapi import FastAPI\napp = FastAPI()\n",
                )],
            )

    state = {
        "project_id": "project-123",
        "project_name": "Test",
        "requirement": "Build an API.",
        "technology_stack": "FastAPI",
        "planning_result": {"project_summary": "Plan"},
        "architecture_result": {"architecture_summary": "Architecture"},
        "agent_messages": [],
        "errors": [],
    }
    llm = RegeneratingLLM()
    first = developer_node(state, llm_service=llm)
    assert first["agent_status"] == "failed"
    second = developer_node(state, llm_service=llm)
    assert second["agent_status"] == "completed"
    assert llm.calls == 2


def test_reviewer_agent_stays_monitor_only_with_developer_output():
    class UnexpectedLLM:
        def generate_structured(self, **_kwargs):
            pytest.fail("Reviewer LLM execution must remain disabled.")

    state: AgentState = {
        "project_id": "test-123",
        "project_name": "Student Management System",
        "requirement": "Build a student management system.",
        "technology_stack": "React, FastAPI, PostgreSQL",
        "planning_result": {"project_summary": "Mock Plan"},
        "architecture_result": {"architecture_summary": "Mock Architecture"},
        "developer_result": {
            "project_summary": "Mock project",
            "files": [{
                "path": "backend/app/main.py",
                "type": "source",
                "language": "python",
                "purpose": "entry point",
                "content": "from fastapi import FastAPI\napp = FastAPI()\n"
            }]
        },
        "generated_files": [{
            "path": "backend/app/main.py",
            "file_type": "source",
            "language": "python",
            "purpose": "entry point",
            "content": "from fastapi import FastAPI\napp = FastAPI()\n"
        }],
        "current_agent": "developer",
        "agent_status": "completed",
        "agent_messages": [],
        "errors": []
    }

    result = reviewer_node(state, llm_service=UnexpectedLLM())
    assert result["agent_status"] == "completed"
    assert result["quality_status"] == "monitor_only"
    assert result["review_findings"] == []
    assert "review_summary" not in result


def test_reviewer_monitor_only_does_not_create_findings_without_developer_output():
    class NeverCalledLLM:
        def generate_structured(self, **kwargs):
            pytest.fail("Reviewer LLM execution must remain disabled.")

    result = reviewer_node(
        {
            "project_name": "Missing Developer Output",
            "developer_result": None,
            "generated_files": [],
            "agent_messages": [],
            "errors": [],
        },
        llm_service=NeverCalledLLM(),
    )

    assert result["agent_status"] == "completed"
    assert result["quality_status"] == "monitor_only"
    assert result["review_findings"] == []
    assert "review_summary" not in result


def test_documentation_agent_node_creates_project_docs():
    """Verify Documentation Agent produces project README and architecture summary artifacts."""
    mock_llm = MockLLMServiceSuccess(api_key="mock_key")
    state: AgentState = {
        "project_id": "test-123",
        "project_name": "Student Management System",
        "requirement": "Build a student management system.",
        "technology_stack": "React, FastAPI, PostgreSQL",
        "planning_result": {"project_summary": "Mock Plan"},
        "architecture_result": {"architecture_summary": "Mock Architecture"},
        "developer_result": {"project_summary": "Mock project", "files": []},
        "generated_files": [],
        "current_agent": "reviewer",
        "agent_status": "completed",
        "agent_messages": [],
        "errors": []
    }

    result = documentation_node(state, llm_service=mock_llm)
    assert result["agent_status"] == "completed"
    assert result["documentation_status"] == "completed"
    assert result["documentation_files"][0]["path"] == "README.md"


def test_agent_analyze_api_endpoint_404():
    """Verify POST /api/projects/{id}/agents/analyze returns 404 for non-existent project."""
    res = client.post("/api/projects/non-existent-id-9999/agents/analyze")
    assert res.status_code == 404
    assert "not found" in res.json()["detail"].lower()


def test_agent_analyze_api_endpoint_success(monkeypatch):
    """Verify POST /api/projects/{id}/agents/analyze creates project and runs workflow end-to-end."""
    # 1. Create a project via API first
    create_res = client.post("/api/projects", json={
        "name": "Phase 2 Test System",
        "description": "Integration test project",
        "requirement": "Build a Student Management System with authentication, student CRUD, attendance tracking and an admin dashboard.",
        "technology_stack": "React, FastAPI, PostgreSQL"
    })
    assert create_res.status_code == 201
    project_id = create_res.json()["id"]

    # 2. Patch global llm_service singleton generate_structured method
    mock_service = MockLLMServiceSuccess(api_key="mock_key")
    monkeypatch.setattr("app.services.llm_service.llm_service.generate_structured", mock_service.generate_structured)

    # 3. Call analyze endpoint
    analyze_res = client.post(f"/api/projects/{project_id}/agents/analyze")
    assert analyze_res.status_code == 202
    status = wait_for_execution(project_id)
    data = status["result"]
    assert status["status"] == "completed"

    assert data["project_id"] == project_id
    assert data["status"] == "completed"
    assert data["planner"] is not None
    assert data["architect"] is not None
    assert "generated_files" in data
    assert len(data["generated_files"]) >= 2
    assert data["generated_files"][0]["path"] == "frontend/src/App.jsx"
    assert len(data["planner"]["development_tasks"]) == 2
    assert len(data["architect"]["components"]) == 3

    files_res = client.get(f"/api/projects/{project_id}/files")
    assert files_res.status_code == 200
    stored_files = files_res.json()
    assert any(item["path"] == "frontend/src/App.jsx" for item in stored_files)

    # 4. Verify historical runs API
    runs_res = client.get(f"/api/projects/{project_id}/agents/runs")
    assert runs_res.status_code == 200
    runs = runs_res.json()
    assert len(runs) >= 1
    assert runs[0]["status"] == "completed"


def test_agent_develop_api_requires_existing_analysis():
    """Verify POST /api/projects/{id}/agents/develop fails when planner/architect output is unavailable."""
    create_res = client.post("/api/projects", json={
        "name": "Phase 3 Missing Context",
        "description": "No analysis run yet",
        "requirement": "Build a task management app.",
        "technology_stack": "React, FastAPI, PostgreSQL"
    })
    assert create_res.status_code == 201
    project_id = create_res.json()["id"]

    develop_res = client.post(f"/api/projects/{project_id}/agents/develop")
    assert develop_res.status_code == 400
    assert "run analysis first" in develop_res.json()["detail"].lower()


def test_agent_develop_api_endpoint_success(monkeypatch):
    """Verify POST /api/projects/{id}/agents/develop uses existing planner/architect outputs and persists files."""
    create_res = client.post("/api/projects", json={
        "name": "Phase 3 Develop Test",
        "description": "Integration test for dedicated developer endpoint",
        "requirement": "Build a Student Management System with authentication and CRUD.",
        "technology_stack": "React, FastAPI, PostgreSQL"
    })
    assert create_res.status_code == 201
    project_id = create_res.json()["id"]

    mock_service = MockLLMServiceSuccess(api_key="mock_key")
    monkeypatch.setattr("app.services.llm_service.llm_service.generate_structured", mock_service.generate_structured)

    analyze_res = client.post(f"/api/projects/{project_id}/agents/analyze")
    assert analyze_res.status_code == 202
    assert wait_for_execution(project_id)["status"] == "completed"

    develop_res = client.post(f"/api/projects/{project_id}/agents/develop")
    assert develop_res.status_code == 200
    data = develop_res.json()

    assert data["project_id"] == project_id
    assert data["project_name"] == "Phase 3 Develop Test"
    assert data["status"] == "completed"
    assert data["file_count"] >= 2
    assert len(data["generated_files"]) == data["file_count"]
    assert any(item["path"] == "frontend/src/App.jsx" for item in data["generated_files"])


def test_project_create_rejects_placeholder_string_name():
    """Verify project creation rejects Swagger placeholder values for project name."""
    create_res = client.post("/api/projects", json={
        "name": "string",
        "description": "placeholder",
        "requirement": "Create a task management system with roles and dashboards.",
        "technology_stack": "React, FastAPI, PostgreSQL"
    })
    assert create_res.status_code == 422
    assert "placeholder value 'string'" in create_res.text


def _developer_validation_test_state():
    return {
        "project_id": "validator-integration-test",
        "project_name": "Validator Integration Test",
        "requirement": "Build a FastAPI application.",
        "technology_stack": "FastAPI",
        "planning_result": {"project_summary": "Test plan"},
        "architecture_result": {"architecture_summary": "Test architecture"},
        "agent_messages": [],
        "errors": [],
    }


def test_developer_agent_blocks_invalid_python_before_writing(monkeypatch):
    class InvalidLLM:
        def generate_structured(self, **kwargs):
            return DeveloperOutput(
                project_summary="Invalid Python",
                files=[
                    GeneratedFile(
                        path="app/main.py",
                        language="python",
                        purpose="Application entry",
                        content="def broken(\n",
                    )
                ],
            )

    writes = []
    monkeypatch.setattr(
        ProjectGenerator,
        "generate_project_files",
        staticmethod(lambda *args, **kwargs: writes.append(args)),
    )

    result = developer_node(
        _developer_validation_test_state(),
        llm_service=InvalidLLM(),
    )

    assert result["agent_status"] == "failed"
    assert result["generation_status"] == "failed"
    assert any("syntax error" in error.lower() for error in result["errors"])
    assert writes == []


def test_developer_agent_blocks_missing_import_before_writing(monkeypatch):
    class InvalidImportLLM:
        def generate_structured(self, **kwargs):
            return DeveloperOutput(
                project_summary="Missing import",
                files=[
                    GeneratedFile(
                        path="app/schemas/task.py",
                        language="python",
                        purpose="Task schema",
                        content="class TaskCreate:\n    pass\n",
                    ),
                    GeneratedFile(
                        path="app/routes/tasks.py",
                        language="python",
                        purpose="Task routes",
                        content="from app.schemas.task import TaskStatusUpdate\n",
                    ),
                ],
            )

    writes = []
    monkeypatch.setattr(
        ProjectGenerator,
        "generate_project_files",
        staticmethod(lambda *args, **kwargs: writes.append(args)),
    )

    result = developer_node(
        _developer_validation_test_state(),
        llm_service=InvalidImportLLM(),
    )

    assert result["agent_status"] == "failed"
    assert result["generation_status"] == "failed"
    assert any("Missing generated symbol" in error for error in result["errors"])
    assert writes == []


def test_developer_agent_saves_validated_python_files(monkeypatch):
    class ValidLLM:
        def generate_structured(self, **kwargs):
            return DeveloperOutput(
                project_summary="Valid application",
                files=[
                    GeneratedFile(
                        path="app/main.py",
                        language="python",
                        purpose="Application entry",
                        content="def hello():\n    return 'CodeCrew AI'\n",
                    )
                ],
            )

    writes = []

    def fake_generate(project_id, files):
        writes.append((project_id, files))
        return [
            {
                "path": item["path"],
                "content": item["content"],
                "language": item["language"],
            }
            for item in files
        ]

    monkeypatch.setattr(
        ProjectGenerator,
        "generate_project_files",
        staticmethod(fake_generate),
    )

    result = developer_node(
        _developer_validation_test_state(),
        llm_service=ValidLLM(),
    )

    assert result["agent_status"] == "completed"
    assert result["generation_status"] == "completed"
    assert len(writes) == 1
    assert writes[0][0] == "validator-integration-test"


def test_developer_agent_repairs_missing_cross_file_symbol_before_writing(monkeypatch):
    class RepairLLM:
        def __init__(self):
            self.calls = 0

        def generate_structured(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return DeveloperOutput(
                    project_summary="Initial project",
                    files=[
                        GeneratedFile(
                            path="app/config.py",
                            language="python",
                            purpose="Configuration",
                            content="class Settings:\n    pass\n",
                        ),
                        GeneratedFile(
                            path="app/database.py",
                            language="python",
                            purpose="Database",
                            content="from app.config import settings\n",
                        ),
                    ],
                )

            assert "Missing generated symbol" in kwargs["prompt"]
            return DeveloperOutput(
                project_summary="Repaired project",
                files=[
                    GeneratedFile(
                        path="app/config.py",
                        language="python",
                        purpose="Configuration",
                        content="class Settings:\n    pass\n\nsettings = Settings()\n",
                    ),
                ],
            )

    writes = []

    def fake_generate(project_id, files):
        writes.append((project_id, files))
        return [
            {"path": item["path"], "content": item["content"], "language": item["language"]}
            for item in files
        ]

    monkeypatch.setattr(
        ProjectGenerator,
        "generate_project_files",
        staticmethod(fake_generate),
    )

    llm = RepairLLM()
    result = developer_node(_developer_validation_test_state(), llm_service=llm)

    assert result["agent_status"] == "completed"
    assert result["generation_status"] == "completed"
    assert llm.calls == 2
    assert len(writes) == 1
    assert len(writes[0][1]) == 2
    config = next(x for x in writes[0][1] if x["path"] == "app/config.py")
    assert "settings = Settings()" in config["content"]


def test_developer_agent_revalidates_and_repairs_each_remaining_error(monkeypatch):
    class IterativeRepairLLM:
        def __init__(self):
            self.calls = 0
            self.prompts = []

        def generate_structured(self, **kwargs):
            self.calls += 1
            self.prompts.append(kwargs["prompt"])
            if self.calls == 1:
                return DeveloperOutput(
                    project_summary="Initial project",
                    files=[
                        GeneratedFile(
                            path="app/config.py",
                            language="python",
                            purpose="Configuration",
                            content="class Settings:\n    pass\n",
                        ),
                        GeneratedFile(
                            path="app/database.py",
                            language="python",
                            purpose="Database",
                            content="class Database:\n    pass\n",
                        ),
                        GeneratedFile(
                            path="app/main.py",
                            language="python",
                            purpose="Application entry",
                            content=(
                                "from app.config import settings\n"
                                "from app.database import engine\n"
                            ),
                        ),
                    ],
                )
            if self.calls == 2:
                assert "Missing generated symbol 'settings'" in kwargs["prompt"]
                assert "Missing generated symbol 'engine'" in kwargs["prompt"]
                return DeveloperOutput(
                    project_summary="Partial repair",
                    files=[
                        GeneratedFile(
                            path="app/config.py",
                            language="python",
                            purpose="Configuration",
                            content="class Settings:\n    pass\n\nsettings = Settings()\n",
                        )
                    ],
                )

            assert self.calls == 3
            assert "Missing generated symbol 'engine'" in kwargs["prompt"]
            return DeveloperOutput(
                project_summary="Repaired project",
                files=[
                    GeneratedFile(
                        path="app/database.py",
                        language="python",
                        purpose="Database",
                        content="class Database:\n    pass\n\nengine = Database()\n",
                    )
                ],
            )

    writes = []
    monkeypatch.setattr(
        ProjectGenerator,
        "generate_project_files",
        staticmethod(lambda project_id, files: writes.append((project_id, files)) or files),
    )
    llm = IterativeRepairLLM()
    result = developer_node(_developer_validation_test_state(), llm_service=llm)

    assert result["agent_status"] == "completed"
    assert result["generation_status"] == "completed"
    assert llm.calls == 3
    assert len(llm.prompts) == 3
    assert len(writes) == 1
    assert any("engine = Database()" in item["content"] for item in writes[0][1])


def test_agent_graph_runs_documentation_between_review_and_deployment(monkeypatch):
    import app.agents.graph as graph_module

    order = []

    def node(name, **output):
        def run(_state):
            order.append(name)
            return {
                **output,
                "current_agent": name,
                "agent_status": "completed",
                "errors": [],
            }
        return run

    generated_file = {
        "path": "src/main.js",
        "type": "source",
        "language": "javascript",
        "purpose": "Application entry point",
        "content": "export const app = true;\n",
    }
    monkeypatch.setattr(
        graph_module,
        "planner_node",
        node("planner", planning_result={"project_summary": "Plan"}),
    )
    monkeypatch.setattr(
        graph_module,
        "architect_node",
        node("architect", architecture_result={"architecture_summary": "Architecture"}),
    )
    monkeypatch.setattr(
        graph_module,
        "developer_node",
        node(
            "developer",
            developer_result={
                "project_summary": "Generated app",
                "files": [generated_file],
            },
            generated_files=[generated_file],
        ),
    )
    monkeypatch.setattr(
        graph_module,
        "reviewer_node",
        node("reviewer", review_summary="Reviewed", quality_status="passed"),
    )
    monkeypatch.setattr(
        graph_module,
        "documentation_node",
        node("documentation", documentation_status="completed"),
    )
    monkeypatch.setattr(
        graph_module,
        "deployment_node",
        node("deployment", deployment_status="completed"),
    )
    monkeypatch.setattr(
        graph_module,
        "testing_node",
        node("testing", testing_status="completed"),
    )

    def run_tests(_state):
        order.append("test_runner")
        return {
            "status": "completed",
            "summary": {"total": 1, "failed": 0, "errors": 0},
            "results": [],
        }

    graph = graph_module.build_agent_graph(
        test_runner=run_tests,
        patch_applier=lambda *_args: [],
        start_at="planner",
    )
    list(graph.stream({
        "project_id": "project-a",
        "project_name": "Project A",
        "requirement": "Build an application.",
        "technology_stack": "JavaScript",
        "errors": [],
        "agent_messages": [],
        "test_run_id": "test-run-a",
    }, stream_mode="values"))

    assert order == [
        "planner",
        "architect",
        "developer",
        "reviewer",
        "documentation",
        "deployment",
        "testing",
        "test_runner",
    ]
