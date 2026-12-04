import logging
import re
from pathlib import Path
from typing import Any, Dict, Iterable

from app.schemas.debugger import DebuggerResult
from app.core.config import settings
from app.services.llm_service import LLMConfigurationError, LLMExecutionError, LLMService

logger = logging.getLogger(__name__)

MAX_DEBUG_ITERATION_LIMIT = 8


def get_debug_iteration_limit() -> int:
    return min(max(int(settings.DEBUG_MAX_ITERATIONS), 0), MAX_DEBUG_ITERATION_LIMIT)


MAX_DEBUG_ITERATIONS = get_debug_iteration_limit()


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
    rag_context: str = "",
) -> str:
    error = str(
        failure.get("error_message")
        or failure.get("traceback")
        or failure.get("output")
        or ""
    )[:12000]
    traceback = str(failure.get("traceback") or "")[:12000]
    output = str(failure.get("output") or "")[:8000]
    target = failure.get("node_id") or failure.get("test_name") or "unknown test"
    all_source = list(source_files)
    excluded_names = {".env", ".env.example", "service-account.json", "credentials.json"}
    candidates = []
    for file in all_source:
        path = str(file.get("path", "")).replace("\\", "/")
        base_name = path.rsplit("/", 1)[-1].lower()
        if base_name in excluded_names or ".env" in base_name or "service-account" in base_name:
            continue
        candidates.append(file)

    module_name = str(target).split("::", 1)[0].replace("\\", "/").lower()
    module_stem = module_name.rsplit("/", 1)[-1].replace("test_", "")
    matching_test_files = [
        file
        for file in test_files
        if str(file.get("path", "")).replace("\\", "/").lower().endswith(module_name)
    ]
    if not matching_test_files:
        matching_test_files = list(test_files)
    route_literals = re.findall(
        r"""['"](/[^'"]*)['"]""",
        "\n".join(str(file.get("content", "")) for file in matching_test_files),
    )
    route_terms = {
        part.lower()
        for route in route_literals
        for part in route.strip("/").split("/")
        if part and not (part.startswith("{") and part.endswith("}"))
    }
    combined_text = f"{target} {failure.get('test_name', '')} {error}".lower()
    auth_marker = any(
        marker in combined_text
        for marker in (
            "password", "bcrypt", "passlib", "authentication", "login",
            "register", "401", "incorrect email", "hashed_password",
        )
    )
    scored = []
    for file in candidates:
        path = str(file.get("path", "")).replace("\\", "/").lower()
        content = str(file.get("content", "")).lower()
        score = 0
        if module_stem and module_stem not in {"test", "unknown test"} and module_stem in path:
            score += 8
        if auth_marker:
            if any(marker in path for marker in ("security", "auth", "user")):
                score += 12
            if any(marker in content for marker in ("passlib", "bcrypt", "password", "authenticate")):
                score += 8
        if path.endswith(("requirements.txt", "pyproject.toml")):
            score += 6 if auth_marker else 2
        matching_route_terms = {
            term for term in route_terms if term in path or term in content
        }
        score += min(18, len(matching_route_terms) * 6)
        if route_terms and path.endswith("/main.py"):
            score += 4
        if path.startswith("tests/") or "/tests/" in f"/{path}/":
            continue
        scored.append((score, file))

    scored.sort(key=lambda item: item[0], reverse=True)
    relevant = [file for score, file in scored if score > 0][:5]
    if not relevant:
        relevant = candidates[:5]
    source = "\n\n".join(f"FILE: {f.get('path')}\n{f.get('content', '')}" for f in relevant)
    tests = "\n\n".join(f"FILE: {f.get('path')}\n{f.get('content', '')}" for f in test_files)
    return (
        f"FAILING TEST: {target}\n"
        f"FAILURE:\n{error}\n"
        f"TRACEBACK:\n{traceback}\n"
        f"TEST OUTPUT:\n{output}\n\n"
        f"TEST SOURCE:\n{tests[:30000]}\n\n"
        f"RELEVANT SOURCE:\n{source[:50000]}\n\n"
        f"PREVIOUS PROJECT KNOWLEDGE:\n{rag_context[:24000]}"
    )


def debugger_node(state: Dict[str, Any], llm_service: LLMService | None = None) -> Dict[str, Any]:
    llm = llm_service
    if llm is None:
        from app.services.llm_service import llm_service as default_llm
        llm = default_llm
    failure = (state.get("failed_tests") or [{}])[0]
    source_files = state.get("generated_files") or []
    test_files = state.get("test_files") or []
    rag_context = state.get("rag_context", "")
    failure_details = " ".join(
        str(failure.get(key) or "")
        for key in ("error_message", "traceback", "output")
    )
    failure_type = classify_failure(failure_details, failure.get("test_name", ""))
    prompt = (
        "Analyze this actual generated-project test failure. Return ONLY valid JSON matching the requested schema. "
        "Do not use Markdown, comments, or explanatory text outside JSON. Return the smallest safe "
        "application-code fix. Do not modify tests, invent files, endpoints, or dependencies. "
        "Use only exact source shown. "
        f"Failure classification: {failure_type}\n{build_debug_context(failure, source_files, test_files, rag_context)}"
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
        message = f"Debugger Agent Error: Analysis could not be completed: {exc}"
        errors = [*state.get("errors", []), message]
        messages = [
            *state.get("agent_messages", []),
            f"[Debugger Agent]: Analysis failed - {exc}",
        ]
        return {
            "debugger_result": result.model_dump(),
            "debugging_status": "failed",
            "debug_iteration": int(state.get("debug_iteration", 0)),
            "current_agent": "debugger",
            "agent_status": "failed",
            "agent_messages": messages,
            "errors": errors,
            "last_error": message,
        }
    return {
        "debugger_result": result.model_dump(),
        "debugging_status": "fix_available" if result.effective_patches() else "no_fix",
        "debug_iteration": int(state.get("debug_iteration", 0)),
        "current_agent": "debugger",
        "agent_messages": [*state.get("agent_messages", []), "[Debugger Agent]: Failure analysis completed."],
    }
