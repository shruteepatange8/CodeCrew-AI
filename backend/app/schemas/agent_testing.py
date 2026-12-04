from datetime import datetime
from typing import List, Optional, Any, Dict
from pydantic import BaseModel, Field, ConfigDict


class TestCase(BaseModel):
    __test__ = False
    id: str = Field(..., description="Unique test case identifier, e.g. AUTH-001, STUDENT-001")
    name: str = Field(..., description="Descriptive name of the test case, e.g. Valid login")
    description: str = Field(..., description="Detailed explanation of the test objective")
    type: str = Field(default="integration", description="Test category: unit, integration, api, validation")
    target: str = Field(..., description="Target API endpoint, component, or service, e.g. POST /api/v1/auth/login")
    path_params: Dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Values for route parameters in target, such as "
            "{\"student_id\": 1}; preserve every {parameter} in target."
        ),
    )
    expected_result: str = Field(..., description="Expected behavior or assertion")
    priority: str = Field(default="high", description="Priority: high, medium, low")

    model_config = ConfigDict(from_attributes=True)


class TestSuite(BaseModel):
    __test__ = False
    name: str = Field(..., description="Name of the test suite, e.g. Authentication Tests")
    description: str = Field(..., description="Description of the test suite scope")
    target_module: Optional[str] = Field(default=None, description="Module or router targeted, e.g. app.api.v1.auth")
    test_cases: List[TestCase] = Field(default_factory=list, description="List of test cases in this suite")

    model_config = ConfigDict(from_attributes=True)


class GeneratedTestFile(BaseModel):
    __test__ = False
    path: str = Field(
        ...,
        min_length=1,
        description="Relative .py path below tests/, e.g. tests/test_auth.py. Never include Markdown fences.",
    )
    type: str = Field(default="test", description="File type: test, config, fixture")
    language: str = Field(default="python", description="Programming language")
    purpose: str = Field(..., description="Purpose of this test file")
    content: str = Field(
        ...,
        min_length=1,
        description=(
            "Complete standalone executable Python source. Return raw source only, "
            "without ```python or ``` fences, and with balanced syntax."
        ),
    )

    model_config = ConfigDict(from_attributes=True)


class TestingOutput(BaseModel):
    __test__ = False
    test_summary: str = Field(..., min_length=1, description="Overview of the test strategy and coverage")
    test_suites: List[TestSuite] = Field(..., min_length=1, description="Structured test suites and cases")
    test_files: List[GeneratedTestFile] = Field(
        ...,
        min_length=1,
        description=(
            "Complete generated Python files. Each item must contain path and content; "
            "content must be raw syntactically valid Python without Markdown fences."
        ),
    )

    model_config = ConfigDict(from_attributes=True)


class TestResultItem(BaseModel):
    __test__ = False
    id: Optional[str] = None
    test_id: Optional[str] = Field(default=None, description="Test ID if mapped, e.g. AUTH-001")
    test_name: str = Field(..., description="Name of the test function, e.g. test_valid_login")
    suite_name: Optional[str] = Field(default=None, description="Suite name or test module")
    node_id: Optional[str] = Field(default=None, description="Pytest node ID, e.g. tests/test_auth.py::test_valid_login")
    status: str = Field(..., description="Result status: passed, failed, error, skipped")
    duration_ms: Optional[float] = Field(default=0.0, description="Execution duration in milliseconds")
    error_message: Optional[str] = Field(default=None, description="Failure or error message")
    expected_result: Optional[str] = Field(default=None, description="Expected outcome from test case")
    output: Optional[str] = Field(default=None, description="Captured stdout / traceback")

    model_config = ConfigDict(from_attributes=True)


class TestRunSummary(BaseModel):
    __test__ = False
    total: int = Field(default=0, description="Total number of tests executed")
    passed: int = Field(default=0, description="Number of passed tests")
    failed: int = Field(default=0, description="Number of failed tests")
    errors: int = Field(default=0, description="Number of test errors or crashes")
    skipped: int = Field(default=0, description="Number of skipped tests")
    timed_out: bool = Field(default=False, description="Whether execution timed out")
    duration_seconds: Optional[float] = Field(default=0.0, description="Total run duration in seconds")

    model_config = ConfigDict(from_attributes=True)


class AgentTestingResponse(BaseModel):
    project_id: str
    project_name: str
    status: str  # completed, failed
    test_run_id: Optional[str] = None
    test_summary: TestRunSummary
    test_results: List[TestResultItem] = Field(default_factory=list)
    test_files: List[str] = Field(default_factory=list)
    test_plan: Optional[Any] = None
    agent_messages: List[str] = Field(default_factory=list)
    error: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class TestRunDetailResponse(BaseModel):
    id: str
    project_id: str
    status: str
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    total_tests: int = 0
    passed_tests: int = 0
    failed_tests: int = 0
    error_tests: int = 0
    skipped_tests: int = 0
    timed_out: bool = False
    duration_seconds: Optional[float] = None
    stdout: Optional[str] = None
    stderr: Optional[str] = None
    test_plan: Optional[Any] = None
    test_files: Optional[Any] = None
    test_results: List[TestResultItem] = Field(default_factory=list)
    error: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class TestRunsListResponse(BaseModel):
    runs: List[TestRunDetailResponse] = Field(default_factory=list)
    total: int = 0

    model_config = ConfigDict(from_attributes=True)
