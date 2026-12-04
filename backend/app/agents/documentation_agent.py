import json
import logging
from typing import Any, Dict, Optional

from app.agents.state import AgentState
from app.schemas.documentation import DocumentationOutput
from app.services.llm_service import LLMConfigurationError, LLMExecutionError, LLMService
from app.services.project_generator import ProjectGenerator

logger = logging.getLogger(__name__)


def documentation_node(state: AgentState, llm_service: Optional[LLMService] = None) -> Dict[str, Any]:
    """Documentation Agent creates human-friendly project docs and onboarding guidance."""
    if llm_service is None:
        from app.services.llm_service import llm_service as default_llm
        llm_service = default_llm

    project_name = state.get("project_name", "Software Project")
    requirement = state.get("requirement", "")
    technology_stack = state.get("technology_stack", "React, FastAPI, PostgreSQL")
    planning_result = state.get("planning_result") or {}
    architecture_result = state.get("architecture_result") or {}
    generated_files = state.get("generated_files") or []
    rag_context = state.get("rag_context", "")

    prompt = (
        f"Project Name: {project_name}\n"
        f"Requirement: {requirement}\n"
        f"Technology Stack: {technology_stack}\n\n"
        f"Planner summary: {json.dumps(planning_result, indent=2)}\n\n"
        f"Architect summary: {json.dumps(architecture_result, indent=2)}\n\n"
        f"Generated project files: {json.dumps(generated_files, indent=2)[:50000]}\n\n"
        f"Retrieved project knowledge: {rag_context[:24000]}\n\n"
        "Create concise developer documentation as a README and architecture notes. "
        "Return a JSON object with 'project_summary' and 'files' containing 'path' and 'content'."
    )

    system_instruction = (
        "You are the Documentation Agent for CodeCrew AI. Produce clean markdown documentation for a software project, "
        "including a README and an architecture notes file. Use clear bullet points and straightforward instructions."
    )

    try:
        docs: DocumentationOutput = llm_service.generate_structured(
            prompt=prompt,
            response_model=DocumentationOutput,
            system_instruction=system_instruction,
        )

        if not docs.project_summary.strip():
            raise ValueError("Documentation Agent returned an empty project summary.")
        for item in docs.files:
            ProjectGenerator.resolve_workspace_path(state.get("project_id", ""), item.path)
            if not item.content.strip():
                raise ValueError(f"Documentation artifact is empty: {item.path}")
        files = [{"path": item.path, "content": item.content} for item in docs.files]
        messages = list(state.get("agent_messages", []))
        messages.append(f"[Documentation Agent]: Generated {len(files)} documentation file(s).")

        return {
            "documentation_summary": docs.project_summary,
            "documentation_files": files,
            "documentation_status": "completed",
            "current_agent": "documentation",
            "agent_status": "completed",
            "agent_messages": messages,
            "errors": list(state.get("errors", [])),
        }

    except (LLMConfigurationError, LLMExecutionError, ValueError) as exc:
        logger.error(f"Documentation Agent failed: {exc}")
        errors = list(state.get("errors", []))
        errors.append(f"Documentation Agent Error: {exc}")
        messages = list(state.get("agent_messages", []))
        messages.append(f"[Documentation Agent]: Execution failed - {exc}")
        return {
            "current_agent": "documentation",
            "agent_status": "failed",
            "documentation_status": "failed",
            "documentation_files": [],
            "agent_messages": messages,
            "errors": errors,
        }
