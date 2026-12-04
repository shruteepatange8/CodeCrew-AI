from typing import Any, Callable, Dict, Optional

from langgraph.graph import StateGraph, START, END
from app.agents.state import AgentState
from app.agents.planner_agent import planner_node
from app.agents.architect_agent import architect_node
from app.agents.developer_agent import developer_node, has_valid_developer_output_state
from app.agents.testing_agent import testing_node
from app.agents.reviewer_agent import reviewer_node
from app.agents.documentation_agent import documentation_node
from app.agents.deployment_agent import deployment_node
from app.core.config import settings


def normalize_test_failures(result: Dict[str, Any]) -> list[Dict[str, Any]]:
    failures = result.get("failed_tests")
    if not isinstance(failures, list) or not failures:
        results = result.get("results")
        results = results if isinstance(results, list) else []
        failures = [
            item
            for item in results
            if isinstance(item, dict)
            and str(item.get("status", "")).lower() in {"failed", "error"}
        ]

    normalized = []
    for failure in failures:
        if not isinstance(failure, dict):
            continue
        item = dict(failure)
        if not item.get("test_name"):
            item["test_name"] = item.get("node_id") or item.get("name") or "unknown"
        if not item.get("error_message"):
            item["error_message"] = (
                item.get("traceback")
                or item.get("output")
                or item.get("stderr")
                or item.get("stdout")
                or ""
            )
        normalized.append(item)
    return normalized


def debug_decision(state: AgentState) -> str:
    return "end"


def build_self_correction_graph(test_runner, patch_applier, debugger=None):
    """Keep the legacy graph entry point but run tests without self-correction."""
    workflow = StateGraph(AgentState)

    def run_tests(state: AgentState):
        result = test_runner(state)
        failed = normalize_test_failures(result)
        summary = result.get("summary", {})
        return {
            **result,
            "test_results": summary,
            "failed_tests": failed,
            "current_agent": "test_runner",
            "debugging_status": "disabled",
        }

    workflow.add_node("test_runner", run_tests)
    workflow.add_edge(START, "test_runner")
    workflow.add_edge("test_runner", END)
    return workflow.compile()


def build_agent_graph(
    test_runner=None,
    patch_applier=None,
    debugger=None,
    start_at="planner",
):
    """
    Constructs the agent graph with the bounded Phase 5 debug branch.
    """
    workflow = StateGraph(AgentState)

    workflow.add_node("planner", planner_node)
    workflow.add_node("architect", architect_node)
    workflow.add_node("developer", developer_node)
    workflow.add_node("reviewer", reviewer_node)
    workflow.add_node("documentation", documentation_node)
    workflow.add_node("deployment", deployment_node)
    workflow.add_node("testing", testing_node)
    if test_runner is None:
        from app.services.test_runner import TestRunner

        def test_runner(state: AgentState) -> Dict[str, Any]:
            return TestRunner.run_tests(
                state["project_id"],
                test_plan=state.get("test_plan"),
            )

    def run_tests(state: AgentState):
        result = test_runner(state)
        summary = result.get("summary", {})
        return {
            **result,
            "test_results": summary,
            "failed_tests": normalize_test_failures(result),
            "current_agent": "test_runner",
            "persisted_stage": None,
            "testing_status": "completed" if result.get("status") in {"completed", "passed"} else "failed",
        }

    def upstream_decision(state: AgentState) -> str:
        return "continue" if state.get("agent_status") == "completed" and not state.get("errors") else "end"

    def developer_output_guard(state: AgentState) -> Dict[str, Any]:
        if (
            state.get("agent_status") == "completed"
            and not state.get("errors")
            and has_valid_developer_output_state(state)
        ):
            return {}
        if state.get("agent_status") == "failed" and state.get("errors"):
            return {}

        message = (
            "Developer Agent Error: DeveloperOutput and generated code are required "
            "before the Reviewer can run."
        )
        errors = list(state.get("errors", []))
        if message not in errors:
            errors.append(message)
        messages = list(state.get("agent_messages", []))
        messages.append("[Developer Agent]: Output validation failed; stopping before review.")
        return {
            "current_agent": "developer",
            "agent_status": "failed",
            "generation_status": "failed",
            "generation_errors": errors,
            "agent_messages": messages,
            "errors": errors,
        }

    def reviewer_output_guard(state: AgentState) -> Dict[str, Any]:
        if state.get("agent_status") == "failed" or state.get("errors"):
            return {}
        quality_status = str(state.get("quality_status") or "").strip().lower()
        review_summary = state.get("review_summary")
        if quality_status == "monitor_only":
            return {}
        if (
            state.get("agent_status") == "completed"
            and quality_status == "passed"
            and isinstance(review_summary, str)
            and review_summary.strip()
        ):
            return {}

        if quality_status == "passed":
            message = "Reviewer Agent did not return a valid review summary."
        else:
            message = (
                "Reviewer Agent did not approve the generated output "
                f"(quality_status={quality_status or 'missing'})."
            )
        errors = list(state.get("errors", []))
        if message not in errors:
            errors.append(message)
        messages = list(state.get("agent_messages", []))
        messages.append(f"[Reviewer Agent]: {message}")
        return {
            "current_agent": "reviewer",
            "agent_status": "failed",
            "agent_messages": messages,
            "errors": errors,
        }

    workflow.add_node("test_runner", run_tests)
    workflow.add_node("developer_output_guard", developer_output_guard)
    workflow.add_node("reviewer_output_guard", reviewer_output_guard)

    if start_at not in {
        "planner",
        "architect",
        "developer",
        "reviewer",
        "documentation",
        "deployment",
        "testing",
        "test_runner",
    }:
        raise ValueError(f"Invalid workflow start node: {start_at}")

    workflow.add_edge(START, start_at)
    workflow.add_conditional_edges("planner", upstream_decision, {"continue": "architect", "end": END})
    workflow.add_conditional_edges("architect", upstream_decision, {"continue": "developer", "end": END})
    workflow.add_edge("developer", "developer_output_guard")
    workflow.add_conditional_edges(
        "developer_output_guard",
        upstream_decision,
        {"continue": "reviewer", "end": END},
    )
    workflow.add_edge("reviewer", "reviewer_output_guard")
    workflow.add_conditional_edges(
        "reviewer_output_guard",
        upstream_decision,
        {"continue": "documentation", "end": END},
    )
    workflow.add_conditional_edges("documentation", upstream_decision, {"continue": "deployment", "end": END})
    workflow.add_conditional_edges("deployment", upstream_decision, {"continue": "testing", "end": END})
    workflow.add_conditional_edges("testing", upstream_decision, {"continue": "test_runner", "end": END})
    workflow.add_edge("test_runner", END)

    return workflow.compile()


# Compiled agent graph instance
agent_graph = build_agent_graph()
