import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel
from app.main import app
from app.services.llm_service import LLMService, LLMConfigurationError, LLMExecutionError, llm_service
from app.schemas.agent_planning import ProjectPlan, DevelopmentTask
from app.schemas.agent_architecture import ArchitecturePlan, ComponentSpec, DataEntity, APIEndpointSpec
from app.schemas.developer import DeveloperOutput, GeneratedFile
from app.schemas.review import ReviewOutput, ReviewFinding
from app.schemas.documentation import DocumentationOutput, DocumentationArtifact
from app.schemas.agent_testing import TestingOutput, TestSuite, TestCase, GeneratedTestFile
from app.agents.state import AgentState
from app.agents.planner_agent import planner_node
from app.agents.architect_agent import architect_node
from app.agents.developer_agent import developer_node
from app.agents.reviewer_agent import reviewer_node
from app.agents.documentation_agent import documentation_node
from app.services.project_generator import ProjectGenerator

client = TestClient(app)


class _RetryResponse(BaseModel):
    value: str


class _FakeGeminiResponse:
    text = '{"value": "ok"}'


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
        _FakeGeminiResponse(),
    ])
    monkeypatch.setattr(service, "_get_genai_client", lambda: fake_client)
    delays = []
    monkeypatch.setattr("app.services.llm_service.time.sleep", delays.append)

    result = service.generate_structured("Prompt", _RetryResponse)

    assert result.value == "ok"
    assert fake_client.models.calls == 2
    assert delays == [0.5]


def test_llm_service_preserves_error_after_all_503_retries(monkeypatch):
    service = LLMService(api_key="mock_key")
    original_error = RuntimeError("503 UNAVAILABLE: high demand")
    fake_client = _FakeGeminiClient([original_error] * 4)
    monkeypatch.setattr(service, "_get_genai_client", lambda: fake_client)
    delays = []
    monkeypatch.setattr("app.services.llm_service.time.sleep", delays.append)

    with pytest.raises(LLMExecutionError, match="503 UNAVAILABLE: high demand"):
        service.generate_structured("Prompt", _RetryResponse)

    assert fake_client.models.calls == 4
    assert delays == [0.5, 1.0, 2.0]


def test_llm_service_does_not_retry_permanent_error(monkeypatch):
    service = LLMService(api_key="mock_key")
    fake_client = _FakeGeminiClient([RuntimeError("400 INVALID_ARGUMENT")])
    monkeypatch.setattr(service, "_get_genai_client", lambda: fake_client)
    delays = []
    monkeypatch.setattr("app.services.llm_service.time.sleep", delays.append)

    with pytest.raises(LLMExecutionError, match="400 INVALID_ARGUMENT"):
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


def test_reviewer_agent_node_receives_developer_output():
    """Verify Reviewer Agent checks generated project content for security and quality risks."""
    mock_llm = MockLLMServiceSuccess(api_key="mock_key")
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

    result = reviewer_node(state, llm_service=mock_llm)
    assert result["agent_status"] == "completed"
    assert result["quality_status"] == "passed"
    assert len(result["review_findings"]) >= 1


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
    assert analyze_res.status_code == 200
    data = analyze_res.json()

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
    assert analyze_res.status_code == 200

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
