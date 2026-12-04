from typing import TypedDict, List, Optional, Dict, Any


class AgentState(TypedDict):
    """
    Shared structured state passed across LangGraph nodes in CodeCrew AI.
    Extensible for future agent phases (Developer, Tester, Debugger, Security, Documentation).
    """
    project_id: str
    project_name: str
    requirement: str
    technology_stack: str
    rag_context: str
    planning_result: Optional[Dict[str, Any]]
    architecture_result: Optional[Dict[str, Any]]
    developer_result: Optional[Dict[str, Any]]
    generated_files: List[Dict[str, Any]]
    generation_status: Optional[str]
    generation_errors: List[str]
    workspace_path: Optional[str]
    review_summary: Optional[str]
    review_findings: List[Dict[str, Any]]
    quality_status: Optional[str]
    reviewer_status: Optional[str]
    documentation_summary: Optional[str]
    documentation_files: List[Dict[str, Any]]
    documentation_status: Optional[str]
    deployment_summary: Optional[str]
    deployment_files: List[Dict[str, Any]]
    deployment_env_vars: List[str]
    deployment_missing_configuration: List[str]
    deployment_instructions: List[str]
    deployment_status: Optional[str]
    deployment_errors: List[str]
    test_plan: Optional[Dict[str, Any]]
    test_files: List[Dict[str, Any]]
    test_results: Optional[Dict[str, Any]]
    test_run_id: Optional[str]
    exit_code: Optional[int]
    duration_seconds: Optional[float]
    stdout: Optional[str]
    stderr: Optional[str]
    error: Optional[str]
    timed_out: Optional[bool]
    pre_execution: Optional[bool]
    debuggable: Optional[bool]
    testing_status: Optional[str]
    testing_errors: List[str]
    failed_tests: List[Dict[str, Any]]
    debugger_result: Optional[Dict[str, Any]]
    debug_iteration: int
    debug_history: List[Dict[str, Any]]
    applied_patches: List[str]
    debugging_status: Optional[str]
    last_error: Optional[str]
    persisted_stage: Optional[str]
    current_agent: str
    agent_status: str
    agent_messages: List[str]
    errors: List[str]
