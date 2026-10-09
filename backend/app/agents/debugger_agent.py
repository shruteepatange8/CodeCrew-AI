import logging
from pathlib import Path
from typing import Any, Dict, Iterable

from app.schemas.debugger import DebuggerResult
from app.services.llm_service import LLMConfigurationError, LLMExecutionError, LLMService

logger = logging.getLogger(__name__)

MAX_DEBUG_ITERATIONS = 3


def classify_failure(error_text: str, test_name: str = "") -> str:
    text = f"{test_name} {error_text}".lower()
    markers = (
        ("timeout", "timeout"),
        ("modulenotfounderror", "dependency_error"),
        ("importerror", "import_error"),
        ("syntaxerror", "syntax_error"),
        ("no route", "route_error"),
        ("404", "route_error"),
        ("integrityerror", "database_error"),
        ("sqlalchemy", "database_error"),
        ("authentication", "authentication_error"),
        ("unauthorized", "authentication_error"),
        ("validationerror", "validation_error"),
        ("assert ", "assertion_failure"),
        ("assertionerror", "assertion_failure"),
    )
    for marker, category in markers:
        if marker in text:
            return category
    return "runtime_error" if text.strip() else "unknown"


def build_debug_context(
    failure: Dict[str, Any],
    source_files: Iterable[Dict[str, Any]],
    test_files: Iterable[Dict[str, Any]],
) -> str:
    error = str(failure.get("error_message") or failure.get("output") or "")[:12000]
    target = failure.get("node_id") or failure.get("test_name") or "unknown test"
    relevant = list(source_files)
    if target:
        module_name = str(target).split("::", 1)[0].replace("\\", "/")
        related = [file for file in relevant if module_name.rsplit("/", 1)[-1].replace("test_", "") in file.get("path", "")]
        relevant = related or relevant[:5]
    source = "\n\n".join(f"FILE: {f.get('path')}\n{f.get('content', '')}" for f in relevant)
    tests = "\n\n".join(f"FILE: {f.get('path')}\n{f.get('content', '')}" for f in test_files)
    return f"FAILING TEST: {target}\nFAILURE:\n{error}\n\nTEST SOURCE:\n{tests[:30000]}\n\nRELEVANT SOURCE:\n{source[:50000]}"


def debugger_node(state: Dict[str, Any], llm_service: LLMService | None = None) -> Dict[str, Any]:
    llm = llm_service
    if llm is None:
        from app.services.llm_service import llm_service as default_llm
        llm = default_llm
    failure = (state.get("failed_tests") or [{}])[0]
    source_files = state.get("generated_files") or []
    test_files = state.get("test_files") or []
    failure_type = classify_failure(failure.get("error_message", ""), failure.get("test_name", ""))
    prompt = (
        "Analyze this actual generated-project test failure. Return ONLY valid JSON matching the requested schema. "
        "Do not use Markdown, comments, or explanatory text outside JSON. Return the smallest safe "
        "application-code fix. Do not modify tests, invent files, endpoints, or dependencies. "
        "Use only exact source shown. "
        f"Failure classification: {failure_type}\n{build_debug_context(failure, source_files, test_files)}"
    )
    system = (
        "You are the CodeCrew Phase 5 Debugger Agent. Diagnose actual failures and produce a validated, "
        "structured patch only when a minimal application-code fix is justified. Include diagnosis, root_cause, "
        "affected_files, affected_symbols, proposed_changes, confidence, and patches. Each patch must contain "
        "an exact unique original_code context and replacement_code. Never weaken tests or security. "
        "Return ONLY JSON."
    )
    try:
        result = llm.generate_structured(prompt, DebuggerResult, system_instruction=system)
    except (LLMConfigurationError, LLMExecutionError, ValueError) as exc:
        logger.error("[Phase5] Debugger analysis failed: %s", exc)
        result = DebuggerResult(status="analysis_failed", failure_type=failure_type, explanation=str(exc))
    return {
        "debugger_result": result.model_dump(),
        "debugging_status": "fix_available" if result.effective_patches() else "no_fix",
        "debug_iteration": int(state.get("debug_iteration", 0)),
        "current_agent": "debugger",
        "agent_messages": [*state.get("agent_messages", []), "[Debugger Agent]: Failure analysis completed."],
    }
