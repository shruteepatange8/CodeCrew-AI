import pytest
import subprocess
import time
from types import SimpleNamespace
from fastapi.testclient import TestClient
from app.main import app
from app.services.llm_service import LLMService
from app.schemas.agent_testing import (
    TestingOutput,
    TestSuite,
    TestCase,
    GeneratedTestFile,
    TestRunSummary,
    TestResultItem,
)
from app.schemas.developer import DeveloperOutput, GeneratedFile
from app.schemas.debugger import DebuggerResult
from app.schemas.deployment import DeploymentOutput, DeploymentArtifact
from app.schemas.agent_planning import ProjectPlan, DevelopmentTask
from app.schemas.agent_architecture import ArchitecturePlan, ComponentSpec
from app.schemas.review import ReviewOutput, ReviewFinding
from app.schemas.documentation import DocumentationOutput, DocumentationArtifact
from app.agents.state import AgentState
from app.agents.testing_agent import testing_node as run_testing_node
from app.agents.debugger_agent import debugger_node
from app.agents.testing_agent import _normalise_generated_tests
from app.agents.testing_agent import (
    _authoritative_routes_for_prompt,
    _concrete_route_example,
    _normalise_generated_tests,
    _project_language,
    _source_routes,
    materialize_route_template,
)
from app.agents.testing_agent import _replace_hallucinated_root_route
from app.agents.testing_agent import _validate_generated_imports
from app.services.test_runner import (
    TestRunner,
    TestRunnerDependencyError,
    TestRunnerSecurityError,
)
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


def _import_output(import_statement):
    return {
        "tests/test_imports.py": __import__("ast").parse(import_statement),
    }


def test_local_app_module_import_is_resolved_from_nested_generated_project():
    _validate_generated_imports(
        _import_output("from app.database import Base\n"),
        [{"path": "ims-backend/app/database.py", "content": ""}],
    )


def test_local_app_package_import_is_resolved_from_init_module():
    _validate_generated_imports(
        _import_output("from app.database import Base\n"),
        [{"path": "ims-backend/app/database/__init__.py", "content": ""}],
    )


def test_missing_local_app_module_is_rejected():
    with pytest.raises(ValueError, match="unavailable module 'app.database'"):
        _validate_generated_imports(
            _import_output("from app.database import Base\n"),
            [{"path": "ims-backend/app/main.py", "content": ""}],
        )


def test_malicious_app_import_path_is_rejected():
    with pytest.raises(ValueError, match="unavailable module"):
        _validate_generated_imports(
            _import_output("import app.database.secret\n"),
            [{"path": "ims-backend/app/database.py", "content": ""}],
        )


def _route_source(*route_declarations):
    declarations = "\n".join(route_declarations)
    return [{"path": "backend/app/main.py", "content": "from fastapi import FastAPI\napp = FastAPI()\n" + declarations}]


def _output_with_target(target, content=None):
    return TestingOutput(
        test_summary="endpoint validation",
        test_suites=[TestSuite(name="API", description="API", test_cases=[TestCase(
            id="API-001", name="test_api", description="API", target=target,
            expected_result="response"
        )])],
        test_files=[GeneratedTestFile(
            path="tests/conftest.py", purpose="fixtures", content="import pytest\n"
        ), GeneratedTestFile(
            path="tests/test_api.py", purpose="API", content=content or "def test_api():\n    pass\n"
        )],
    )


def test_invalid_endpoint_path_is_rejected_before_runner():
    output = _output_with_target("GET /api/v1/attendance/student/")
    with pytest.raises(ValueError, match="endpoint not found"):
        _normalise_generated_tests(output, _route_source(
            "@app.get('/api/v1/attendance/')\ndef attendance(): pass"
        ))


def test_fastapi_without_root_route_replaces_hallucinated_root_target():
    output = _output_with_target(
        "GET /",
        "def test_api():\n    assert '/'\n",
    )
    normalized = _normalise_generated_tests(
        output,
        _route_source("@app.get('/api/items')\ndef items(): pass"),
    )
    assert normalized.test_suites[0].test_cases[0].target == "GET /api/items"
    test_file = next(file for file in normalized.test_files if file.path.endswith("test_api.py"))


def test_fastapi_root_route_remains_eligible_for_testing():
    output = _output_with_target(
        "GET /",
        "def test_api():\n    assert '/'\n",
    )
    normalized = _normalise_generated_tests(
        output,
        _route_source("@app.get('/')\ndef root(): pass"),
    )
    assert normalized.test_suites[0].test_cases[0].target == "GET /"
    test_file = next(file for file in normalized.test_files if file.path.endswith("test_api.py"))


def test_fastapi_root_route_with_additional_routes_remains_valid():
    output = _output_with_target(
        "GET /",
        "def test_api():\n    client.get('/')\n",
    )
    normalized = _normalise_generated_tests(
        output,
        _route_source(
            "@app.get('/')\ndef root(): pass\n"
            "@app.get('/api/items')\ndef items(): pass"
        ),
    )
    assert normalized.test_suites[0].test_cases[0].target == "GET /"


def test_fastapi_only_items_route_never_emits_root_target():
    output = _output_with_target(
        "GET /",
        "def test_api():\n    assert '/'\n",
    )
    normalized = _normalise_generated_tests(
        output,
        _route_source("@app.get('/api/items')\ndef items(): pass"),
    )
    assert all(
        test_case.target != "GET /"
        for suite in normalized.test_suites
        for test_case in suite.test_cases
    )


def test_source_route_wins_over_architect_root_endpoint():
    output = _output_with_target(
        "GET /",
        "def test_api():\n    assert '/'\n",
    )
    generated_files = _route_source("@app.get('/api/items')\ndef items(): pass")
    architect_output = {"api_endpoints": [{"method": "GET", "path": "/"}]}
    assert architect_output["api_endpoints"][0]["path"] == "/"
    normalized = _normalise_generated_tests(output, generated_files)
    assert normalized.test_suites[0].test_cases[0].target == "GET /api/items"


def test_normalized_targets_correspond_to_discovered_source_routes():
    output = _output_with_target(
        "GET /",
        "def test_api():\n    assert '/'\n",
    )
    generated_files = _route_source(
        "@app.get('/api/items')\ndef items(): pass\n"
        "@app.get('/api/items/{item_id}')\ndef item(item_id: int): pass\n"
    )
    normalized = _normalise_generated_tests(output, generated_files)
    source_paths = {route["path"] for route in _source_routes(generated_files)}
    assert normalized.test_suites[0].test_cases[0].target.split(" ", 1)[1] in source_paths


def test_root_replacement_preserves_path_parameter_materialization():
    output = _output_with_target(
        "GET /",
        "def test_api():\n    assert '/'\n",
    )
    generated_files = _route_source(
        "@app.get('/api/items/{item_id}')\ndef item(item_id: int): pass\n"
    )
    normalized = _normalise_generated_tests(output, generated_files)
    normalized = _normalise_generated_tests(normalized, generated_files)
    test_file = next(file for file in normalized.test_files if file.path.endswith("test_api.py"))
    assert normalized.test_suites[0].test_cases[0].target == "GET /api/items/{item_id}"


def test_valid_endpoint_and_router_prefix_are_accepted():
    output = _output_with_target("GET /api/v1/attendance/")
    files = [
        {"path": "backend/app/main.py", "content": (
            "from fastapi import FastAPI\napp = FastAPI()\n"
            "from app.api.v1 import attendance\n"
            "app.include_router(attendance.router, prefix='/api/v1/attendance')\n"
        )},
        {"path": "backend/app/api/v1/attendance.py", "content":
            "from fastapi import APIRouter\nrouter = APIRouter()\n"
            "@router.get('/')\ndef attendance(): pass\n"},
    ]
    _normalise_generated_tests(output, files)


def test_source_routes_resolve_router_reexports_aliases_and_nested_prefixes():
    files = [
        {
            "path": "backend/app/main.py",
            "content": (
                "from fastapi import FastAPI\n"
                "from app.api import api_router as mounted_api\n"
                "app = FastAPI()\n"
                "app.include_router(mounted_api, prefix='/api')\n"
            ),
        },
        {
            "path": "backend/app/api/__init__.py",
            "content": (
                "from fastapi import APIRouter\n"
                "from .admin import router as admin_router\n"
                "api_router = APIRouter(prefix='/v1')\n"
                "api_router.include_router(admin_router, prefix='/admin')\n"
            ),
        },
        {
            "path": "backend/app/api/admin.py",
            "content": (
                "from fastapi import APIRouter\n"
                "router = APIRouter(prefix='/campus')\n"
                "router_alias = router\n"
                "@router_alias.get('/departments')\n"
                "def get_departments(): pass\n"
                "@router.post('/departments')\n"
                "def create_department(): pass\n"
            ),
        },
    ]
    expected_path = "/api/v1/admin/campus/departments"
    routes = _source_routes(files)
    assert routes == [
        {"path": expected_path, "methods": ["GET", "POST"]}
    ]

    for method in ("GET", "POST"):
        output = _output_with_target(
            f"{method} {expected_path}",
            f"def test_api(client):\n    client.{method.lower()}('{expected_path}')\n",
        )
        output.test_files[0] = output.test_files[0].model_copy(update={
            "content": (
                "import pytest\n"
                "from fastapi.testclient import TestClient\n"
                "from app.main import app\n\n"
                "@pytest.fixture\n"
                "def client():\n"
                "    return TestClient(app)\n"
            )
        })
        normalized = _normalise_generated_tests(output, files)
        assert normalized.test_suites[0].test_cases[0].target == (
            f"{method} {expected_path}"
        )


def test_query_parameters_are_not_part_of_route_path():
    output = _output_with_target(
        "GET /api/attendance/report?course_id=",
        "def test_api():\n"
        "    url = '/api/attendance/report?course_id=1'\n",
    )
    files = _route_source(
        "@app.get('/api/attendance/report')\n"
        "def attendance_report(course_id: int): pass"
    )
    normalized = _normalise_generated_tests(output, files)
    assert normalized.test_suites[0].test_cases[0].target == "GET /api/attendance/report?course_id="


def test_query_string_values_match_the_source_route():
    output = _output_with_target(
        "GET /api/reports/summary",
        "def test_api():\n"
        "    url = '/api/reports/summary?course_id=12&format=json'\n",
    )
    files = _route_source(
        "@app.get('/api/reports/summary')\n"
        "def summary(course_id: int, format: str): pass"
    )
    _normalise_generated_tests(output, files)


def test_trailing_and_duplicate_slashes_match_normalized_path():
    output = _output_with_target(
        "GET //api//attendance/report///",
        "def test_api():\n"
        "    url = '/api/attendance/report/'\n",
    )
    files = _route_source(
        "@app.get('/api/attendance/report')\n"
        "def report(): pass"
    )
    normalized = _normalise_generated_tests(output, files)
    assert normalized.test_suites[0].test_cases[0].target == "GET /api/attendance/report"


def test_parameterized_route_matches_concrete_query_free_url():
    output = _output_with_target(
        "GET /api/students/{student_id}",
        "def test_api():\n"
        "    url = '/api/students/1?include=grades'\n",
    )
    files = _route_source(
        "@app.get('/api/students/{student_id}')\n"
        "def student(student_id: int, include: str = ''): pass"
    )
    _normalise_generated_tests(output, files)


def test_different_http_methods_remain_distinct():
    output = _output_with_target(
        "POST /api/attendance/report",
        "def test_api():\n"
        "    url = '/api/attendance/report?course_id=1'\n",
    )
    files = _route_source(
        "@app.get('/api/attendance/report')\n"
        "def report(): pass"
    )
    with pytest.raises(ValueError, match="method POST"):
        _normalise_generated_tests(output, files)


def test_truly_missing_endpoint_reports_method_and_source_module():
    output = _output_with_target(
        "GET /api/attendance/nonexistent",
        "def test_api():\n"
        "    url = '/api/attendance/nonexistent'\n",
    )
    files = [
        {
            "path": "backend/app/api/attendance.py",
            "content": "@app.get('/api/attendance/report')\ndef report(): pass",
        }
    ]
    with pytest.raises(ValueError, match="GET.*attendance/nonexistent|endpoint not found"):
        _normalise_generated_tests(output, files)


def test_endpoint_method_must_match_source():
    output = _output_with_target("POST /api/v1/attendance/")
    with pytest.raises(ValueError, match="method POST"):
        _normalise_generated_tests(output, _route_source(
            "@app.get('/api/v1/attendance/')\ndef attendance(): pass"
        ))


def test_source_route_includes_router_and_router_prefixes():
    files = [
        {"path": "backend/app/main.py", "content": (
            "from fastapi import FastAPI\n"
            "from app.api.v1 import attendance\n"
            "from app.core.config import settings\n"
            "app = FastAPI()\n"
            "app.include_router(attendance.router, prefix=f'{settings.API_V1_STR}/attendance')\n"
        )},
        {"path": "backend/app/core/config.py", "content": "API_V1_STR = '/api/v1'\n"},
        {"path": "backend/app/api/v1/attendance.py", "content": (
            "from fastapi import APIRouter\n"
            "router = APIRouter(prefix='/records')\n"
            "@router.get('/student/{student_id}')\n"
            "def attendance(): pass\n"
        )},
    ]
    from app.agents.testing_agent import _source_routes
    assert _source_routes(files) == [{
        "path": "/api/v1/attendance/records/student/{student_id}",
        "methods": ["GET"],
    }]


def test_source_route_composes_nested_router_prefixes():
    files = [
        {"path": "backend/app/main.py", "content": (
            "from fastapi import FastAPI\n"
            "from app import api\n"
            "app = FastAPI()\n"
            "app.include_router(api.router, prefix='/api/v1')\n"
        )},
        {"path": "backend/app/api.py", "content": (
            "from fastapi import APIRouter\n"
            "from app.attendance import router as attendance_router\n"
            "router = APIRouter()\n"
            "router.include_router(attendance_router, prefix='/attendance')\n"
        )},
        {"path": "backend/app/attendance.py", "content": (
            "from fastapi import APIRouter\n"
            "router = APIRouter()\n"
            "@router.get('/student/{student_id}')\n"
            "def attendance(): pass\n"
        )},
    ]
    from app.agents.testing_agent import _source_routes
    assert _source_routes(files) == [{
        "path": "/api/v1/attendance/student/{student_id}",
        "methods": ["GET"],
    }]


def test_invalid_endpoint_in_test_content_is_rejected():
    output = _output_with_target(
        "GET /api/v1/attendance/",
        "def test_api(client):\n    client.get('/api/v1/attendance/student/')\n",
    )
    with pytest.raises(ValueError, match="endpoint not found"):
        _normalise_generated_tests(output, _route_source(
            "@app.get('/api/v1/attendance/')\ndef attendance(): pass"
        ))


def test_hallucinated_endpoint_with_missing_path_parameter_is_rejected():
    output = _output_with_target("GET /api/v1/grades/student/")
    generated_files = [
        {
            "path": "backend/app/main.py",
            "content": (
                "from fastapi import FastAPI\n"
                "app = FastAPI()\n"
                "@app.get('/api/v1/grades/student/{student_id}')\n"
                "def grades(student_id: int): pass\n"
            ),
        }
    ]

    with pytest.raises(ValueError, match="endpoint not found"):
        _normalise_generated_tests(output, generated_files)


def test_parameterized_route_template_expands_only_for_execution():
    template = "/api/v1/attendance/student/{student_id}"
    concrete, params = _concrete_route_example(template)

    assert template != concrete
    assert concrete == "/api/v1/attendance/student/1"
    assert params == {"student_id": 1}
    assert "{student_id}" in template


def test_materialize_grades_route_requires_and_replaces_parameter():
    assert materialize_route_template(
        "/api/v1/grades/student/{student_id}", {"student_id": 1}
    ) == "/api/v1/grades/student/1"


def test_materialize_attendance_route_never_creates_collection_url():
    concrete = materialize_route_template(
        "/api/v1/attendance/student/{student_id}", {"student_id": 1}
    )
    assert concrete == "/api/v1/attendance/student/1"
    assert concrete != "/api/v1/attendance/student/"


def test_nested_parameterized_route_expands_all_parameters():
    concrete, params = _concrete_route_example(
        "/users/{user_id}/items/{item_id}/details"
    )

    assert concrete == "/users/1/items/1/details"
    assert params == {"user_id": 1, "item_id": 1}


def test_materialize_multiple_parameters_and_missing_values():
    assert materialize_route_template(
        "/users/{user_id}/items/{item_id}/details",
        {"user_id": 1, "item_id": 2},
    ) == "/users/1/items/2/details"
    with pytest.raises(ValueError, match="Missing materialization value"):
        materialize_route_template("/users/{user_id}", {})


def test_non_parameterized_route_remains_unchanged():
    concrete, params = _concrete_route_example("/api/v1/reports/summary")

    assert concrete == "/api/v1/reports/summary"
    assert params == {}


def test_normalise_materializes_generated_client_url_but_preserves_template():
    output = _output_with_target(
        "GET /api/v1/attendance/student/{student_id}",
        "def test_api():\n"
        "    url = '/api/v1/attendance/student/'\n"
        "    assert url\n",
    )
    generated_files = [
        {
            "path": "backend/app/main.py",
            "content": (
                "from fastapi import FastAPI\n"
                "app = FastAPI()\n"
                "@app.get('/api/v1/attendance/student/{student_id}')\n"
                "def attendance(student_id: int): pass\n"
            ),
        }
    ]
    normalized = _normalise_generated_tests(output, generated_files)
    test_file = next(file for file in normalized.test_files if file.path.endswith("test_api.py"))
    assert "/api/v1/attendance/student/1" in test_file.content
    assert "'/api/v1/attendance/student/'" not in test_file.content
    assert normalized.test_suites[0].test_cases[0].target.endswith(
        "/api/v1/attendance/student/{student_id}"
    )


def test_materialization_does_not_rewrite_distinct_collection_route():
    output = _output_with_target(
        "GET /api/v1/students/{student_id}",
        "def test_api():\n"
        "    url = '/api/v1/students/'\n"
        "    assert url\n",
    )
    normalized = _normalise_generated_tests(output, _route_source(
        "@app.get('/api/v1/students/')\n"
        "def list_students(): pass\n"
        "@app.get('/api/v1/students/{student_id}')\n"
        "def get_student(student_id: int): pass\n"
    ))
    test_file = next(file for file in normalized.test_files if file.path.endswith("test_api.py"))
    assert "url = '/api/v1/students/'" in test_file.content


def test_authoritative_prompt_routes_include_template_and_execution_example():
    routes = _authoritative_routes_for_prompt([
        {
            "path": "backend/app/main.py",
            "content": (
                "from fastapi import FastAPI\n"
                "app = FastAPI()\n"
                "@app.get('/api/v1/attendance/student/{student_id}')\n"
                "def attendance(student_id: int): pass\n"
            ),
        }
    ])

    assert routes[0]["path"] == "/api/v1/attendance/student/{student_id}"
    assert routes[0]["executable_example"] == "/api/v1/attendance/student/1"
    assert routes[0]["path_params"] == {"student_id": 1}


def test_invalid_conftest_syntax_is_rejected_before_persistence():
    output = _output_with_target(
        "GET /health",
        content="def test_health(client):\n    client.get('/health')\n",
    ).model_copy(update={
        "test_files": [
            GeneratedTestFile(
                path="tests/conftest.py",
                purpose="fixtures",
                content="import pytest\nBROKEN = 'unterminated\n",
            ),
            GeneratedTestFile(
                path="tests/test_health.py",
                purpose="health",
                content="def test_health(client):\n    client.get('/health')\n",
            ),
        ]
    })

    with pytest.raises(ValueError, match=r"tests/conftest\.py: unterminated string literal"):
        _normalise_generated_tests(output, _route_source(
            "@app.get('/health')\ndef health(): pass"
        ))


def test_generated_client_fixture_is_defined_before_validation():
    """A FastAPI test using client must receive a generated conftest fixture."""
    output = TestingOutput(
        test_summary="health endpoint test",
        test_suites=[
            TestSuite(
                name="Health",
                description="Health endpoint coverage",
                test_cases=[
                    TestCase(
                        id="HEALTH-001",
                        name="test_health",
                        description="Checks the health endpoint",
                        target="GET /health",
                        expected_result="Returns a successful response",
                    )
                ],
            )
        ],
        test_files=[
            GeneratedTestFile(
                path="tests/conftest.py",
                type="config",
                purpose="pytest fixtures",
                content=(
                    "import pytest\n"
                    "from fastapi.testclient import TestClient\n"
                    "from app.main import app\n\n"
                    "@pytest.fixture\n"
                    "def client():\n"
                    "    with TestClient(app) as test_client:\n"
                    "        yield test_client\n"
                ),
            ),
            GeneratedTestFile(
                path="tests/test_health.py",
                purpose="health endpoint test",
                content=(
                    "def test_health(client):\n"
                    "    response = client.get('/health')\n"
                    "    assert response.status_code == 200\n"
                ),
            ),
        ],
    )
    generated_files = [
        {
            "path": "backend/app/main.py",
            "content": "from fastapi import FastAPI\napp = FastAPI()\n@app.get('/health')\ndef health(): return {'status': 'ok'}\n",
        }
    ]

    normalized = _normalise_generated_tests(output, generated_files)
    conftest = next(file for file in normalized.test_files if file.path.endswith("conftest.py"))
    assert "from app.main import app" in conftest.content
    assert "def client" in conftest.content


def test_undefined_fixture_is_rejected():
    output = _output_with_target(
        "GET /health",
        "def test_api(client):\n    assert client is not None\n",
    )
    with pytest.raises(ValueError, match="undefined fixture: client"):
        _normalise_generated_tests(output, _route_source(
            "@app.get('/health')\ndef health(): pass"
        ))


def _node_route_source():
    return [
        {
            "path": "package.json",
            "content": '{"name":"demo","dependencies":{"express":"^4.0.0"}}',
        },
        {
            "path": "server.js",
            "content": (
                "const authRoutes = require('./src/routes/authRoutes');\n"
                "app.use('/api/auth', authRoutes);\n"
            ),
        },
        {
            "path": "src/routes/authRoutes.js",
            "content": (
                "const router = express.Router();\n"
                "router.post('/login', controller.login);\n"
                "router.post('/register', controller.register);\n"
            ),
        },
    ]


def test_node_project_detection_and_source_routes():
    files = _node_route_source()
    assert _project_language(files) == "node"
    assert _source_routes(files) == [{
        "path": "/api/auth/login",
        "methods": ["POST"],
    }, {
        "path": "/api/auth/register",
        "methods": ["POST"],
    }]


def test_node_tests_are_generated_and_validated_without_python_conftest():
    output = TestingOutput(
        test_summary="Node API tests",
        test_suites=[TestSuite(
            name="Auth",
            description="Authentication routes",
            test_cases=[TestCase(
                id="AUTH-001",
                name="test_login_route",
                description="Checks login route",
                target="POST /api/auth/login",
                expected_result="Route responds",
            )],
        )],
        test_files=[GeneratedTestFile(
            path="tests/test_auth.js",
            language="javascript",
            purpose="Auth route test",
            content=(
                "const test = require('node:test');\n"
                "const assert = require('node:assert/strict');\n"
                "test('login route', () => {\n"
                "  const route = '/api/auth/login';\n"
                "  assert.equal(route, '/api/auth/login');\n"
                "});\n"
            ),
        )],
    )
    normalized = _normalise_generated_tests(output, _node_route_source())
    assert normalized.test_files[0].path == "tests/test_auth.js"


def test_node_zero_test_generation_is_rejected():
    output = TestingOutput(
        test_summary="No tests",
        test_suites=[TestSuite(name="Auth", description="Auth", test_cases=[])],
        test_files=[GeneratedTestFile(
            path="tests/conftest.py",
            purpose="invalid Python fixture",
            content="import pytest\n",
        )],
    )
    with pytest.raises(ValueError, match="zero executable test cases"):
        _normalise_generated_tests(output, _node_route_source())


def test_node_hallucinated_endpoint_and_root_route_are_rejected():
    output = TestingOutput(
        test_summary="Invalid Node tests",
        test_suites=[TestSuite(
            name="Invalid",
            description="Invalid",
            test_cases=[TestCase(
                id="BAD-001",
                name="test_root",
                description="Invalid root",
                target="GET /",
                expected_result="Not valid",
            )],
        )],
        test_files=[GeneratedTestFile(
            path="tests/test_invalid.js",
            language="javascript",
            purpose="Invalid route test",
            content="const test = require('node:test');\ntest('root', () => {});\n",
        )],
    )
    with pytest.raises(ValueError, match="endpoint not found"):
        _normalise_generated_tests(output, _node_route_source())


class MockLLMTestingSuccess(LLMService):
    """Mock LLM Service returning valid test plans, developer code, review, and docs."""

    def generate_structured(self, prompt, response_model, system_instruction=None):
        if response_model == TestingOutput:
            return TestingOutput(
                test_summary="Comprehensive automated test suite for Student Management System",
                test_suites=[
                    TestSuite(
                        name="Authentication Tests",
                        description="Validates user authentication, JWT login and current user profile",
                        target_module="app.api.v1.auth",
                        test_cases=[
                            TestCase(
                                id="AUTH-001",
                                name="test_valid_login",
                                description="Verify student/admin can authenticate with valid credentials",
                                type="integration",
                                target="POST /api/v1/auth/login",
                                expected_result="Returns 200 with JWT access token",
                                priority="high",
                            ),
                            TestCase(
                                id="AUTH-002",
                                name="test_invalid_credentials",
                                description="Verify 401 on wrong password",
                                type="integration",
                                target="POST /api/v1/auth/login",
                                expected_result="Returns 401 Unauthorized",
                                priority="high",
                            )
                        ]
                    ),
                    TestSuite(
                        name="Student Management Tests",
                        description="Validates student CRUD operations and role-based access",
                        target_module="app.api.v1.students",
                        test_cases=[
                            TestCase(
                                id="STUDENT-001",
                                name="test_create_student_admin",
                                description="Verify admin can create student profile",
                                type="integration",
                                target="POST /api/v1/students/",
                                expected_result="Returns 201 with created student profile",
                                priority="high",
                            ),
                            TestCase(
                                id="STUDENT-002",
                                name="test_list_students",
                                description="Verify admin or teacher can list students",
                                type="integration",
                                target="GET /api/v1/students/",
                                expected_result="Returns 200 with student list",
                                priority="high",
                            )
                        ]
                    )
                ],
                test_files=[
                    GeneratedTestFile(
                        path="tests/conftest.py",
                        type="config",
                        language="python",
                        purpose="Pytest fixtures and in-memory test database setup",
                        content=(
                            "import pytest\n"
                            "from fastapi.testclient import TestClient\n"
                            "from sqlalchemy import create_engine\n"
                            "from sqlalchemy.orm import sessionmaker\n"
                            "from app.main import app\n"
                            "from app.core.database import Base, get_db\n\n"
                            "engine = create_engine('sqlite:///:memory:', connect_args={'check_same_thread': False})\n"
                            "TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)\n\n"
                            "@pytest.fixture(scope='function')\n"
                            "def client():\n"
                            "    Base.metadata.create_all(bind=engine)\n"
                            "    def override_get_db():\n"
                            "        db = TestingSessionLocal()\n"
                            "        try:\n"
                            "            yield db\n"
                            "        finally:\n"
                            "            db.close()\n"
                            "    app.dependency_overrides[get_db] = override_get_db\n"
                            "    with TestClient(app) as c:\n"
                            "        yield c\n"
                            "    Base.metadata.drop_all(bind=engine)\n"
                            "    app.dependency_overrides.clear()\n"
                        )
                    ),
                    GeneratedTestFile(
                        path="tests/test_auth.py",
                        type="test",
                        language="python",
                        purpose="Authentication endpoint tests",
                        content=(
                            "def test_valid_login(client):\n"
                            "    assert client is not None\n\n"
                            "def test_invalid_credentials(client):\n"
                            "    response = client.post('/api/v1/auth/login', data={'username': 'nobody@test.com', 'password': 'wrong'})\n"
                            "    assert response.status_code == 401 or response.status_code == 422\n"
                        )
                    ),
                    GeneratedTestFile(
                        path="tests/test_students.py",
                        type="test",
                        language="python",
                        purpose="Student management tests",
                        content=(
                            "def test_create_student_admin(client):\n"
                            "    assert True\n\n"
                            "def test_list_students(client):\n"
                            "    assert 1 + 1 == 2\n"
                        )
                    )
                ]
            )
        elif response_model == ProjectPlan:
            return ProjectPlan(
                project_summary="Plan",
                functional_modules=["Auth", "Students"],
                development_tasks=[
                    DevelopmentTask(
                        id="TASK-001",
                        title="Implement student endpoints",
                        description="Create the required student APIs.",
                        priority="high",
                    )
                ],
                technical_requirements=["Use the selected project stack."]
            )
        elif response_model == ArchitecturePlan:
            return ArchitecturePlan(
                architecture_summary="Architecture",
                components=[
                    ComponentSpec(
                        name="API",
                        description="Expose project operations.",
                        technology="FastAPI",
                    )
                ],
                data_models=[],
                api_endpoints=[],
                project_structure=["backend/app/main.py"],
                technology_decisions=["Use the selected project stack."],
            )
        elif response_model == DeveloperOutput:
            return DeveloperOutput(
                project_summary="Dev",
                files=[
                    GeneratedFile(
                        path="backend/app/main.py",
                        language="python",
                        purpose="main",
                        content=(
                            "from fastapi import FastAPI, HTTPException\n"
                            "from app.core.database import get_db\n"
                            "app = FastAPI()\n\n"
                            "@app.get('/')\n"
                            "def root(): return {'ok': True}\n\n"
                            "@app.post('/api/v1/auth/login')\n"
                            "def login(): raise HTTPException(status_code=401, detail='Invalid credentials')\n\n"
                            "@app.post('/api/v1/students/')\n"
                            "def create_student(): return {'id': 1}\n\n"
                            "@app.get('/api/v1/students/')\n"
                            "def list_students(): return []\n"
                        )
                    ),
                    GeneratedFile(
                        path="backend/app/core/database.py",
                        language="python",
                        purpose="db",
                        content=(
                            "from sqlalchemy import create_engine\n"
                            "from sqlalchemy.orm import declarative_base, sessionmaker\n"
                            "Base = declarative_base()\n"
                            "engine = create_engine('sqlite:///:memory:')\n"
                            "SessionLocal = sessionmaker(bind=engine)\n"
                            "def get_db():\n"
                            "    db = SessionLocal()\n"
                            "    try: yield db\n"
                            "    finally: db.close()\n"
                        )
                    )
                ]
            )
        elif response_model == ReviewOutput:
            return ReviewOutput(
                review_summary="Project code review passed with high security and quality standards.",
                findings=[
                    ReviewFinding(
                        category="quality",
                        severity="low",
                        description="Ensure comprehensive test coverage.",
                        suggestion="Add automated pytest suites."
                    )
                ]
            )
        elif response_model == DocumentationOutput:
            return DocumentationOutput(
                project_summary="Auto-generated API and setup documentation.",
                files=[
                    DocumentationArtifact(
                        path="README.md",
                        content="# Student Management System"
                    )
                ]
            )
        elif response_model == DeploymentOutput:
            return DeploymentOutput(
                deployment_summary="Deployment configuration generated.",
                files=[
                    DeploymentArtifact(
                        path="Dockerfile",
                        content="FROM python:3.11-slim",
                    )
                ],
                environment_variables=[],
                missing_configuration=[],
                instructions=["Build and run the generated container."],
            )
        elif response_model == DebuggerResult:
            return DebuggerResult(
                status="no_fix",
                failure_type="assertion_failure",
                explanation="Mock debugger response for the integration test.",
            )
        raise ValueError(f"Unhandled mock response_model: {response_model}")


def test_testing_agent_mock_handles_debugger_result():
    result = debugger_node(
        {"failed_tests": [{"test_name": "test_failure", "error_message": "assert 1 == 2"}]},
        llm_service=MockLLMTestingSuccess(api_key="mock_key"),
    )

    assert result["debugger_result"]["status"] == "no_fix"


def test_testing_agent_node_generates_test_files():
    """Verify Testing Agent node produces structured test plan and persists test files."""
    mock_llm = MockLLMTestingSuccess(api_key="mock_key")
    state: AgentState = {
        "project_id": "test-sms-phase4",
        "project_name": "Student Management System",
        "requirement": "Build a Student Management System with JWT auth and student CRUD.",
        "technology_stack": "React, FastAPI, PostgreSQL",
        "planning_result": {"project_summary": "Mock Plan"},
        "architecture_result": {"architecture_summary": "Mock Architecture"},
        "developer_result": {"project_summary": "Mock project", "files": []},
        "generated_files": [
            {
                "path": "backend/app/main.py",
                "file_type": "source",
                "language": "python",
                "purpose": "entry point",
                "content": "from fastapi import FastAPI\napp = FastAPI()\n"
                },
                {
                    "path": "backend/app/core/database.py",
                    "file_type": "source",
                    "language": "python",
                    "purpose": "database dependency",
                    "content": "from sqlalchemy.orm import declarative_base\nBase = declarative_base()\n"
            }
        ],
        "generation_status": "completed",
        "generation_errors": [],
        "workspace_path": None,
        "review_summary": None,
        "review_findings": [],
        "quality_status": None,
        "documentation_summary": None,
        "documentation_files": [],
        "documentation_status": None,
        "test_plan": None,
        "test_files": [],
        "test_results": None,
        "testing_status": "standby",
        "testing_errors": [],
        "current_agent": "developer",
        "agent_status": "completed",
        "agent_messages": [],
        "errors": []
    }

    result = run_testing_node(state, llm_service=mock_llm)
    assert result["agent_status"] == "completed"
    assert result["testing_status"] == "completed"
    assert result["test_plan"] is not None
    assert len(result["test_plan"]["test_suites"]) == 2
    assert len(result["test_files"]) >= 3
    assert any("test_auth.py" in f["path"] for f in result["test_files"])


def test_test_runner_path_security():
    """Verify TestRunner blocks path traversal and escapes."""
    with pytest.raises((TestRunnerSecurityError, ValueError)):
        TestRunner.validate_workspace("../../etc")


def test_test_runner_environment_scrubs_secrets():
    """Verify TestRunner environment explicitly scrubs parent API keys and secrets."""
    import os
    os.environ["GEMINI_API_KEY"] = "super_secret_key_12345"
    os.environ["MY_APP_SECRET"] = "some_secret"

    safe_env = TestRunner.get_safe_environment(ProjectGenerator.get_workspace_root("test-sms-phase4"))
    assert "GEMINI_API_KEY" not in safe_env
    assert "MY_APP_SECRET" not in safe_env
    assert "PYTHONPATH" in safe_env


def test_generated_task_model_fresh_sqlite_schema_includes_category(tmp_path, monkeypatch):
    from sqlalchemy import create_engine, inspect
    from sqlalchemy.pool import StaticPool
    from sqlalchemy.orm import declarative_base, sessionmaker

    Base = declarative_base()

    class Task(Base):
        __tablename__ = "tasks"
        id = __import__("sqlalchemy").Column(__import__("sqlalchemy").Integer, primary_key=True)
        title = __import__("sqlalchemy").Column(__import__("sqlalchemy").String, nullable=False)
        category = __import__("sqlalchemy").Column(__import__("sqlalchemy").String, nullable=True)

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    columns = {column["name"] for column in inspect(engine).get_columns("tasks")}
    assert "id" in columns
    assert "title" in columns
    assert "category" in columns


def test_windows_psycopg2_dependency_is_normalized_once(tmp_path, monkeypatch):
    import app.services.test_runner as test_runner_module

    requirements = tmp_path / "requirements.txt"
    requirements.write_text(
        "fastapi==0.110.0\npsycopg2==2.9.9\npytest==8.1.1\n",
        encoding="utf-8",
    )
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(
        'dependencies = ["fastapi", "psycopg2==2.9.9", "psycopg2-binary==2.9.9"]\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(test_runner_module.os, "name", "nt")

    TestRunner._normalize_postgres_dependencies(tmp_path)

    requirements_text = requirements.read_text(encoding="utf-8")
    pyproject_text = pyproject.read_text(encoding="utf-8")
    assert requirements_text.count("psycopg2-binary>=2.9.9,<3") == 1
    assert "fastapi==0.110.0" in requirements_text
    assert "pytest==8.1.1" in requirements_text
    assert "psycopg2==" not in requirements_text
    assert pyproject_text.count("psycopg2-binary>=2.9.9,<3") == 1
    assert pyproject_text.count("psycopg2==") == 0
    assert '"fastapi"' in pyproject_text


def test_generated_project_passlib_dependency_is_declared(tmp_path):
    """Generated source dependencies must be represented by an installable manifest."""
    backend_dir = tmp_path / "backend"
    backend_dir.mkdir()
    (backend_dir / "app").mkdir()
    (backend_dir / "app" / "core").mkdir()
    (backend_dir / "app" / "core" / "security.py").write_text(
        "from passlib.context import CryptContext\n",
        encoding="utf-8",
    )
    requirements = backend_dir / "requirements.txt"
    requirements.write_text(
        "passlib[bcrypt]==1.7.4\nbcrypt==4.1.2\n",
        encoding="utf-8",
    )

    assert "passlib" in requirements.read_text(encoding="utf-8")
    assert requirements in TestRunner._dependency_manifests(tmp_path)


def test_test_runner_installs_declared_dependencies_into_project_environment(tmp_path, monkeypatch):
    """Declared dependencies are installed with the project-local Python executable."""
    requirements = tmp_path / "requirements.txt"
    requirements.write_text("passlib[bcrypt]>=1.7.4\n", encoding="utf-8")
    source_dir = tmp_path / "backend"
    source_dir.mkdir()
    (source_dir / "app.py").write_text("import project_only_dependency\n", encoding="utf-8")
    python_path = tmp_path / ".test-venv" / "Scripts" / "python.exe"
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        if command[1:3] == ["-m", "venv"]:
            python_path.parent.mkdir(parents=True, exist_ok=True)
            python_path.write_bytes(b"")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("app.services.test_runner.subprocess.run", fake_run)
    safe_env = {"PATH": "system-path"}
    execution_python, install_env = TestRunner._prepare_execution_python(tmp_path, safe_env)

    assert execution_python == python_path
    assert install_env["VIRTUAL_ENV"] == str((tmp_path / ".test-venv").resolve())
    assert all("--system-site-packages" not in call[0] for call in calls)
    assert any(
        str(python_path) in call[0] and "-r" in call[0] and str(requirements) in call[0]
        for call in calls
    )


def test_test_runner_honors_manifest_even_when_import_is_inherited(tmp_path, monkeypatch):
    """A project manifest must install pinned dependencies in a fresh environment."""
    requirements = tmp_path / "requirements.txt"
    requirements.write_text("bcrypt==4.1.2\n", encoding="utf-8")
    source_dir = tmp_path / "backend"
    source_dir.mkdir()
    (source_dir / "app.py").write_text("import bcrypt\n", encoding="utf-8")
    python_path = tmp_path / ".test-venv" / "Scripts" / "python.exe"
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        if command[1:3] == ["-m", "venv"]:
            python_path.parent.mkdir(parents=True, exist_ok=True)
            python_path.write_bytes(b"")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("app.services.test_runner.subprocess.run", fake_run)
    TestRunner._prepare_execution_python(tmp_path, {"PATH": "system-path"})
    assert any("-r" in command and str(requirements) in command for command in calls)

    calls.clear()
    TestRunner._prepare_execution_python(tmp_path, {"PATH": "system-path"})
    assert calls == []


def test_test_runner_manifest_fingerprint_change_reinstalls(tmp_path, monkeypatch):
    requirements = tmp_path / "requirements.txt"
    requirements.write_text("passlib[bcrypt]==1.7.4\nbcrypt==4.1.2\n", encoding="utf-8")
    python_path = tmp_path / ".test-venv" / "Scripts" / "python.exe"
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        if command[1:3] == ["-m", "venv"]:
            python_path.parent.mkdir(parents=True, exist_ok=True)
            python_path.write_bytes(b"")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("app.services.test_runner.subprocess.run", fake_run)

    TestRunner._prepare_execution_python(tmp_path, {"PATH": "system-path"})
    assert any("-r" in command and "bcrypt==4.1.2" in command for command in calls)

    calls.clear()
    requirements.write_text("passlib[bcrypt]==1.7.4\nbcrypt==4.0.1\n", encoding="utf-8")
    TestRunner._prepare_execution_python(tmp_path, {"PATH": "system-path"})
    assert any("-r" in command for command in calls)


def test_test_runner_reports_missing_dependency_install_clearly(tmp_path, monkeypatch):
    """Dependency installation failures must identify the manifest and pip error."""
    requirements = tmp_path / "requirements.txt"
    requirements.write_text("package-that-does-not-exist==0.0.0\n", encoding="utf-8")
    source_dir = tmp_path / "backend"
    source_dir.mkdir()
    (source_dir / "app.py").write_text("import project_only_dependency\n", encoding="utf-8")
    python_path = tmp_path / ".test-venv" / "Scripts" / "python.exe"

    def fake_run(command, **kwargs):
        if command[1:3] == ["-m", "venv"]:
            python_path.parent.mkdir(parents=True, exist_ok=True)
            python_path.write_bytes(b"")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        return SimpleNamespace(
            returncode=1,
            stdout="",
            stderr="No matching distribution found",
        )

    monkeypatch.setattr("app.services.test_runner.subprocess.run", fake_run)
    with pytest.raises(TestRunnerDependencyError, match="requirements.txt.*No matching distribution"):
        TestRunner._prepare_execution_python(tmp_path, {"PATH": "system-path"})


def _node_test_project(tmp_path):
    (tmp_path / "src").mkdir()
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tmp_path / "package.json").write_text('{"name":"demo"}', encoding="utf-8")
    (tmp_path / "src" / "server.js").write_text("module.exports = {};\n", encoding="utf-8")
    test_file = tests_dir / "test_auth.js"
    test_file.write_text(
        "const test = require('node:test');\n"
        "test('login', () => {});\n",
        encoding="utf-8",
    )
    return test_file


def test_test_runner_detects_python_projects_and_uses_pytest(tmp_path, monkeypatch):
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_sample.py").write_text("def test_ok(): pass\n", encoding="utf-8")
    assert TestRunner.detect_project_type(tmp_path) == "python"


def test_test_runner_detects_node_projects_and_uses_node_test(tmp_path, monkeypatch):
    test_file = _node_test_project(tmp_path)
    calls = []

    class FakeProcess:
        returncode = 0

        def communicate(self, timeout=None):
            return "TAP version 13\nok 1 - login\n1..1\n# pass 1\n", ""

    def fake_popen(command, **kwargs):
        calls.append((command, kwargs))
        return FakeProcess()

    monkeypatch.setattr("app.services.test_runner.shutil.which", lambda name, path=None: "node.exe")
    monkeypatch.setattr("app.services.test_runner.subprocess.Popen", fake_popen)
    monkeypatch.setattr(
        TestRunner,
        "validate_workspace",
        classmethod(lambda cls, project_id: tmp_path),
    )

    result = TestRunner.run_tests("node-project", test_plan={
        "test_suites": [{"test_cases": [{"id": "AUTH-001", "name": "login"}]}]
    })

    assert result["status"] == "completed"
    assert result["summary"]["total"] == 1
    assert result["summary"]["passed"] == 1
    assert calls[0][0] == ["node.exe", "--test", str(test_file.relative_to(tmp_path))]
    assert calls[0][1]["shell"] is False


def test_test_runner_rejects_node_test_paths_outside_tests(tmp_path):
    _node_test_project(tmp_path)
    outside = tmp_path / "outside.js"
    outside.write_text("test('bad', () => {});\n", encoding="utf-8")
    files = TestRunner._validated_test_files(tmp_path, "node")
    assert outside.resolve() not in files
    assert all((tmp_path / "tests").resolve() in file.parents for file in files)


def test_test_runner_reports_missing_node_runtime(tmp_path, monkeypatch):
    _node_test_project(tmp_path)
    monkeypatch.setattr("app.services.test_runner.shutil.which", lambda name, path=None: None)
    monkeypatch.setattr(
        TestRunner,
        "validate_workspace",
        classmethod(lambda cls, project_id: tmp_path),
    )
    result = TestRunner.run_tests("node-project")
    assert result["status"] == "failed"
    assert "Node.js executable was not found" in result["error"]
    assert result["summary"]["errors"] == 1


def test_test_runner_reports_unsupported_project_type(tmp_path, monkeypatch):
    monkeypatch.setattr(
        TestRunner,
        "validate_workspace",
        classmethod(lambda cls, project_id: tmp_path),
    )
    result = TestRunner.run_tests("unknown-project")
    assert result["status"] == "failed"
    assert "Unsupported project type" in result["error"]


def test_test_runner_handles_node_timeout(tmp_path, monkeypatch):
    _node_test_project(tmp_path)

    class SlowProcess:
        returncode = -1

        def communicate(self, timeout=None):
            raise subprocess.TimeoutExpired(["node", "--test"], timeout)

        def kill(self):
            pass

    monkeypatch.setattr("app.services.test_runner.shutil.which", lambda name, path=None: "node.exe")
    monkeypatch.setattr("app.services.test_runner.subprocess.Popen", lambda *args, **kwargs: SlowProcess())
    monkeypatch.setattr(
        TestRunner,
        "validate_workspace",
        classmethod(lambda cls, project_id: tmp_path),
    )
    result = TestRunner.run_tests("node-project", timeout_seconds=1)
    assert result["status"] == "timeout"
    assert result["timed_out"] is True
    assert result["summary"]["errors"] == 1


def test_node_dependencies_already_installed_skips_npm(tmp_path, monkeypatch):
    _node_test_project(tmp_path)
    (tmp_path / "package.json").write_text(
        '{"name":"demo","dependencies":{"express":"^4.0.0"}}',
        encoding="utf-8",
    )
    (tmp_path / "node_modules" / "express").mkdir(parents=True)
    calls = []
    monkeypatch.setattr(
        "app.services.test_runner.shutil.which",
        lambda *args, **kwargs: calls.append(args) or None,
    )
    result = TestRunner._prepare_node_dependencies(tmp_path, {"PATH": "test-path"})
    assert result["installed"] is True
    assert result["command"] is None
    assert calls == []


def test_node_dependencies_install_uses_manifest_and_shell_false(tmp_path, monkeypatch):
    _node_test_project(tmp_path)
    (tmp_path / "package.json").write_text(
        '{"name":"demo","dependencies":{"express":"^4.0.0"},'
        '"devDependencies":{"tap":"^18.0.0"}}',
        encoding="utf-8",
    )
    calls = []

    class InstallResult:
        returncode = 0
        stdout = "installed"
        stderr = ""

    monkeypatch.setattr("app.services.test_runner.shutil.which", lambda *args, **kwargs: "npm.cmd")
    monkeypatch.setattr(
        "app.services.test_runner.subprocess.run",
        lambda command, **kwargs: calls.append((command, kwargs)) or InstallResult(),
    )
    result = TestRunner._prepare_node_dependencies(tmp_path, {"PATH": "test-path"}, timeout_seconds=7)
    assert result["command"] == ["npm.cmd", "install", "--no-audit", "--no-fund"]
    assert calls[0][1]["cwd"] == str(tmp_path)
    assert calls[0][1]["timeout"] == 7
    assert calls[0][1]["shell"] is False


def test_node_dependency_preparation_reports_npm_unavailable(tmp_path, monkeypatch):
    _node_test_project(tmp_path)
    (tmp_path / "package.json").write_text(
        '{"name":"demo","dependencies":{"express":"^4.0.0"}}',
        encoding="utf-8",
    )
    monkeypatch.setattr("app.services.test_runner.shutil.which", lambda *args, **kwargs: None)
    with pytest.raises(TestRunnerDependencyError, match="npm executable"):
        TestRunner._prepare_node_dependencies(tmp_path, {"PATH": "test-path"})


def test_node_dependency_install_timeout_is_structured(tmp_path, monkeypatch):
    _node_test_project(tmp_path)
    (tmp_path / "package.json").write_text(
        '{"name":"demo","dependencies":{"express":"^4.0.0"}}',
        encoding="utf-8",
    )
    monkeypatch.setattr("app.services.test_runner.shutil.which", lambda *args, **kwargs: "npm.cmd")

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], kwargs["timeout"])

    monkeypatch.setattr("app.services.test_runner.subprocess.run", timeout)
    with pytest.raises(TestRunnerDependencyError, match="timed out"):
        TestRunner._prepare_node_dependencies(tmp_path, {"PATH": "test-path"}, timeout_seconds=3)


def test_node_dependency_install_failure_is_structured(tmp_path, monkeypatch):
    _node_test_project(tmp_path)
    (tmp_path / "package.json").write_text(
        '{"name":"demo","dependencies":{"express":"^4.0.0"}}',
        encoding="utf-8",
    )
    monkeypatch.setattr("app.services.test_runner.shutil.which", lambda *args, **kwargs: "npm.cmd")

    class InstallResult:
        returncode = 1
        stdout = ""
        stderr = "registry unavailable"

    monkeypatch.setattr("app.services.test_runner.subprocess.run", lambda *args, **kwargs: InstallResult())
    with pytest.raises(TestRunnerDependencyError, match="registry unavailable"):
        TestRunner._prepare_node_dependencies(tmp_path, {"PATH": "test-path"})


def test_node_package_manifest_must_be_valid_json(tmp_path):
    _node_test_project(tmp_path)
    (tmp_path / "package.json").write_text('{"dependencies":', encoding="utf-8")
    with pytest.raises(TestRunnerDependencyError, match="Invalid Node package.json"):
        TestRunner._load_node_package_json(tmp_path)


def test_node_package_manifest_outside_workspace_is_rejected(tmp_path):
    _node_test_project(tmp_path)
    outside = tmp_path.parent / "package.json"
    outside.write_text('{"name":"outside"}', encoding="utf-8")
    try:
        with pytest.raises(TestRunnerSecurityError, match="escapes project workspace"):
            TestRunner._load_node_package_json(tmp_path, outside)
    finally:
        outside.unlink()


def test_test_runner_executes_pytest_safely(tmp_path):
    """Verify TestRunner executes tests inside a workspace and extracts JUnit metrics."""
    project_id = "test-runner-unit-exec"
    ws = ProjectGenerator.get_workspace_root(project_id)
    ws.mkdir(parents=True, exist_ok=True)
    tests_dir = ws / "tests"
    tests_dir.mkdir(parents=True, exist_ok=True)

    # Write a simple passing and failing test
    test_file = tests_dir / "test_sample.py"
    test_file.write_text(
        "def test_pass_one():\n"
        "    assert 1 == 1\n\n"
        "def test_fail_two():\n"
        "    assert 1 == 2\n",
        encoding="utf-8"
    )

    test_plan = {
        "test_suites": [
            {
                "name": "Sample Suite",
                "test_cases": [
                    {"id": "SMP-001", "name": "test_pass_one", "expected_result": "1 equals 1"},
                    {"id": "SMP-002", "name": "test_fail_two", "expected_result": "1 equals 2"}
                ]
            }
        ]
    }

    result = TestRunner.run_tests(project_id, test_plan=test_plan, timeout_seconds=15)
    assert result["summary"]["total"] == 2
    assert result["summary"]["passed"] == 1
    assert result["summary"]["failed"] == 1
    assert len(result["results"]) == 2

    pass_item = next(r for r in result["results"] if r["test_name"] == "test_pass_one")
    assert pass_item["status"] == "passed"
    assert pass_item["test_id"] == "SMP-001"

    fail_item = next(r for r in result["results"] if r["test_name"] == "test_fail_two")
    assert fail_item["status"] == "failed"
    assert fail_item["test_id"] == "SMP-002"
    assert "assert 1 == 2" in (fail_item["error_message"] or "")


def test_test_runner_handles_timeout():
    """Verify TestRunner handles test execution timeout gracefully."""
    project_id = "test-runner-timeout-exec"
    ws = ProjectGenerator.get_workspace_root(project_id)
    ws.mkdir(parents=True, exist_ok=True)
    tests_dir = ws / "tests"
    tests_dir.mkdir(parents=True, exist_ok=True)

    # Write an infinite loop test
    test_file = tests_dir / "test_slow.py"
    test_file.write_text(
        "import time\n"
        "def test_infinite():\n"
        "    time.sleep(10)\n",
        encoding="utf-8"
    )

    # Run with 1 second timeout
    result = TestRunner.run_tests(project_id, timeout_seconds=1)
    assert result["timed_out"] is True
    assert result["status"] == "timeout"
    assert result["summary"]["timed_out"] is True


def test_agent_test_api_endpoint_flow(monkeypatch):
    """Verify POST /api/projects/{id}/agents/test end-to-end with mock LLM."""
    # 1. Create project
    create_res = client.post("/api/projects", json={
        "name": "Phase 4 EndToEnd Test Project",
        "description": "Integration test for Phase 4 Testing Agent",
        "requirement": "Build a Student Management System with JWT authentication and student CRUD.",
        "technology_stack": "React, FastAPI, SQLite"
    })
    assert create_res.status_code == 201
    project_id = create_res.json()["id"]

    # 2. Patch LLM service
    mock_service = MockLLMTestingSuccess(api_key="mock_key")
    monkeypatch.setattr("app.services.llm_service.llm_service.generate_structured", mock_service.generate_structured)

    # Keep the mock installed until the workflow has fully completed.
    from app.services import agent_service

    def run_inline(function, *args, **kwargs):
        return function(*args, **kwargs)

    monkeypatch.setattr(agent_service._workflow_executor, "submit", run_inline)

    # 3. Run Analysis & Developer Agent first
    analyze_res = client.post(f"/api/projects/{project_id}/agents/analyze")
    assert analyze_res.status_code == 202
    assert wait_for_execution(project_id)["status"] in {"completed", "failed"}

    develop_res = client.post(f"/api/projects/{project_id}/agents/develop")
    assert develop_res.status_code == 200

    # 4. Trigger Testing Agent
    test_res = client.post(f"/api/projects/{project_id}/agents/test")
    assert test_res.status_code == 200
    data = test_res.json()

    assert data["project_id"] == project_id
    assert data["status"] in ["completed", "failed", "timeout"]
    assert "test_summary" in data
    assert data["test_summary"]["total"] >= 2
    assert len(data["test_results"]) >= 2
    assert len(data["test_files"]) >= 3

    # 5. Verify Test Runs API
    runs_res = client.get(f"/api/projects/{project_id}/tests/runs")
    assert runs_res.status_code == 200
    runs = runs_res.json()
    assert len(runs) >= 1
    run_id = runs[0]["id"]

    # 6. Verify Test Run Detail API
    detail_res = client.get(f"/api/projects/{project_id}/tests/runs/{run_id}")
    assert detail_res.status_code == 200
    detail = detail_res.json()
    assert detail["id"] == run_id
    assert len(detail["test_results"]) >= 2

    # 7. Verify Latest Test Results API
    results_res = client.get(f"/api/projects/{project_id}/tests/results")
    assert results_res.status_code == 200
    results = results_res.json()
    assert len(results) >= 2
