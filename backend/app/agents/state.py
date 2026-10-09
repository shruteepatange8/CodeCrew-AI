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
    documentation_summary: Optional[str]
    documentation_files: List[Dict[str, Any]]
    documentation_status: Optional[str]
    test_plan: Optional[Dict[str, Any]]
    test_files: List[Dict[str, Any]]
    test_results: Optional[Dict[str, Any]]
    testing_status: Optional[str]
    testing_errors: List[str]
    failed_tests: List[Dict[str, Any]]
    debugger_result: Optional[Dict[str, Any]]
    debug_iteration: int
    debug_history: List[Dict[str, Any]]
    applied_patches: List[str]
    debugging_status: Optional[str]
    last_error: Optional[str]
    current_agent: str
    agent_status: str
    agent_messages: List[str]
    errors: List[str]
