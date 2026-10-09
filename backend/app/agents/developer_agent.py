import json
import logging
from typing import Any, Dict, Optional

from app.agents.state import AgentState
from app.schemas.developer import DeveloperOutput
from app.services.llm_service import LLMConfigurationError, LLMExecutionError, LLMService
from app.services.project_generator import ProjectGenerator

logger = logging.getLogger(__name__)


def _compact_json(data: Dict[str, Any]) -> str:
    return json.dumps(data, separators=(",", ":"), ensure_ascii=True)


def _trim_context(text: str, max_chars: int, label: str) -> str:
    if len(text) <= max_chars:
        return text
    logger.warning("Developer Agent %s context trimmed from %s to %s characters.", label, len(text), max_chars)
    return text[:max_chars]


def developer_node(state: AgentState, llm_service: Optional[LLMService] = None) -> Dict[str, Any]:
    """Developer Agent: generates structured project files from planner + architect output."""
    if llm_service is None:
        from app.services.llm_service import llm_service as default_llm
        llm_service = default_llm

    project_id = state.get("project_id", "")
    project_name = state.get("project_name", "")
    requirement = state.get("requirement", "")
    technology_stack = state.get("technology_stack", "React, FastAPI, PostgreSQL")
    planning_result = state.get("planning_result") or {}
    architecture_result = state.get("architecture_result") or {}

    if not planning_result or not architecture_result:
        logger.warning("Developer Agent skipped: missing Planner or Architect output.")
        errors = list(state.get("errors", []))
        errors.append("Developer Agent Error: Missing Planner or Architect output required for generation.")
        messages = list(state.get("agent_messages", []))
        messages.append("[Developer Agent]: Missing planner/architect context; cannot generate project files.")
        return {
            "current_agent": "developer",
            "agent_status": "failed",
            "agent_messages": messages,
            "generation_status": "failed",
            "generation_errors": errors,
            "generated_files": [],
            "workspace_path": None,
            "errors": errors,
        }

    planner_context = _trim_context(_compact_json(planning_result), 12000, "planner")
    architect_context = _trim_context(_compact_json(architecture_result), 12000, "architect")

    system_instruction = (
        "You are the Developer Agent in CodeCrew AI. Use the Planner and Architect outputs as the source of truth. "
        "Generate a realistic project structure and a strongly structured list of files with path, language, purpose, and content. "
        "Do not invent unrelated technologies or create arbitrary code beyond the requirement."
    )

    prompt = (
        f"Project Name: {project_name}\n"
        f"Requirement: {requirement}\n"
        f"Technology Stack: {technology_stack}\n\n"
        f"Context from Planner Agent:\n{planner_context}\n\n"
        f"Context from Architect Agent:\n{architect_context}\n\n"
        "Generate a realistic project with the file structure and source code needed for this project. "
        "Return a structured JSON object with 'project_summary' and 'files' entries containing 'path', 'type', 'language', 'purpose', and 'content'."
    )

    try:
        logger.info("[Phase3][Step 6] Gemini API request started for project_id=%s", project_id)
        output: DeveloperOutput = llm_service.generate_structured(
            prompt=prompt,
            response_model=DeveloperOutput,
            system_instruction=system_instruction,
        )
        logger.info("[Phase3][Step 8] Developer output parsed for project_id=%s (files=%s)", project_id, len(output.files))

        if not output.files:
            raise LLMExecutionError("Developer Agent returned no generated files.")

        logger.info("[Phase3][Step 9] File generation started for project_id=%s", project_id)
        generated = ProjectGenerator.generate_project_files(project_id, [file.model_dump() for file in output.files])
        workspace_path = str(ProjectGenerator.get_workspace_root(project_id))
        logger.info("[Phase3][Step 10] File generation completed for project_id=%s (files=%s)", project_id, len(generated))

        messages = list(state.get("agent_messages", []))
        messages.append(f"[Developer Agent]: Generated {len(output.files)} files for project '{project_name}'.")

        return {
            "developer_result": output.model_dump(),
            "generated_files": generated,
            "generation_status": "completed",
            "generation_errors": [],
            "workspace_path": workspace_path,
            "current_agent": "developer",
            "agent_status": "completed",
            "agent_messages": messages,
            "errors": list(state.get("errors", [])),
        }

    except (LLMConfigurationError, LLMExecutionError, ValueError) as exc:
        logger.error(f"Developer Agent failed: {exc}")
        errors = list(state.get("errors", []))
        errors.append(f"Developer Agent Error: {exc}")
        messages = list(state.get("agent_messages", []))
        messages.append(f"[Developer Agent]: Execution failed - {exc}")
        return {
            "current_agent": "developer",
            "agent_status": "failed",
            "agent_messages": messages,
            "generation_status": "failed",
            "generation_errors": errors,
            "generated_files": [],
            "workspace_path": None,
            "errors": errors,
        }
