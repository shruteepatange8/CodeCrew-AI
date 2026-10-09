from langgraph.graph import StateGraph, START, END
from app.agents.state import AgentState
from app.agents.planner_agent import planner_node
from app.agents.architect_agent import architect_node
from app.agents.developer_agent import developer_node
from app.agents.testing_agent import testing_node
from app.agents.debugger_agent import debugger_node, MAX_DEBUG_ITERATIONS


def debug_decision(state: AgentState) -> str:
    summary = state.get("test_results") or {}
    failed = state.get("failed_tests") or []
    if not failed and summary.get("failed", 0) == 0 and summary.get("errors", 0) == 0:
        return "end"
    if state.get("debug_iteration", 0) >= MAX_DEBUG_ITERATIONS:
        return "end"
    return "debugger"


def build_self_correction_graph(test_runner, patch_applier, debugger=debugger_node):
    """Build the bounded Testing -> Debugger -> Patch -> TestRunner graph.

    The callables are injected so this graph never shells out or owns database
    persistence. Production orchestration supplies the already controlled
    TestRunner and CodePatcher operations.
    """
    workflow = StateGraph(AgentState)

    def run_tests(state: AgentState):
        result = test_runner(state)
        failed = result.get("failed_tests", [])
        summary = result.get("summary", {})
        return {
            **result,
            "test_results": summary,
            "failed_tests": failed,
            "debugging_status": "testing",
        }

    def apply_patch(state: AgentState):
        debugger_result = state.get("debugger_result") or {}
        patches = debugger_result.get("patches") or debugger_result.get("structured_patch") or []
        applied = patch_applier(state, patches)
        return {
            "applied_patches": [*state.get("applied_patches", []), *applied],
            "debug_iteration": int(state.get("debug_iteration", 0)) + 1,
            "debugging_status": "patched",
        }

    workflow.add_node("test_runner", run_tests)
    workflow.add_node("debugger", debugger)
    workflow.add_node("patch", apply_patch)
    workflow.add_edge(START, "test_runner")
    workflow.add_conditional_edges(
        "test_runner",
        debug_decision,
        {"debugger": "debugger", "end": END},
    )
    workflow.add_edge("debugger", "patch")
    workflow.add_edge("patch", "test_runner")
    return workflow.compile()


def build_agent_graph():
    """
    Constructs the agent graph with the bounded Phase 5 debug branch.
    """
    workflow = StateGraph(AgentState)

    workflow.add_node("planner", planner_node)
    workflow.add_node("architect", architect_node)
    workflow.add_node("developer", developer_node)
    workflow.add_node("testing", testing_node)
    workflow.add_node("debugger", debugger_node)

    workflow.add_edge(START, "planner")
    workflow.add_edge("planner", "architect")
    workflow.add_edge("architect", "developer")
    workflow.add_edge("developer", "testing")
    workflow.add_conditional_edges("testing", debug_decision, {"debugger": "debugger", "end": END})
    workflow.add_edge("debugger", END)

    return workflow.compile()


# Compiled agent graph instance
agent_graph = build_agent_graph()
