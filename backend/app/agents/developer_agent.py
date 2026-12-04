import json
import logging
from typing import Any, Dict, Mapping, Optional

from pydantic import ValidationError

from app.agents.state import AgentState
from app.schemas.developer import DeveloperOutput
from app.services.llm_service import LLMConfigurationError, LLMExecutionError, LLMService
from app.services.project_generator import ProjectGenerator
from app.services.code_validator import CodeValidator

logger = logging.getLogger(__name__)

MAX_VALIDATION_REPAIRS = 3


def _validate_developer_output(value: Any) -> DeveloperOutput:
    try:
        return DeveloperOutput.model_validate(value)
    except ValidationError as exc:
        raise LLMExecutionError(
            f"Developer Agent returned invalid DeveloperOutput: {exc}"
        ) from exc


def has_valid_developer_output_state(state: Mapping[str, Any]) -> bool:
    if state.get("current_agent") == "developer" and (
        state.get("agent_status") != "completed" or state.get("errors")
    ):
        return False

    try:
        output = DeveloperOutput.model_validate(state.get("developer_result"))
    except (TypeError, ValidationError):
        return False

    expected_files = {
        file.path.replace("\\", "/"): file.content
        for file in output.files
    }
    generated_files = state.get("generated_files")
    if not isinstance(generated_files, list):
        return False

    generated_by_path = {
        str(file.get("path", "")).replace("\\", "/"): file.get("content")
        for file in generated_files
        if isinstance(file, dict)
    }
    return (
        any(content.strip() for content in expected_files.values())
        and all(generated_by_path.get(path) == content for path, content in expected_files.items())
    )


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
    rag_context = state.get("rag_context", "")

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

    developer_schema = DeveloperOutput.model_json_schema()
    system_instruction = (
        "You are the Developer Agent in CodeCrew AI. Use the Planner and Architect outputs as the source of truth. "
        "Return exactly one JSON object that validates against the DeveloperOutput Pydantic schema below. "
        "The root object must contain a non-empty project_summary and a non-empty files array; do not return "
        "a standalone file object, a list, or an object missing any required GeneratedFile fields. "
        "At least one generated file must contain non-whitespace content. "
        "Generate a realistic project structure and a strongly structured list of files with path, language, purpose, and content. "
        "Keep the project tree internally consistent: every generated import must resolve to a generated module, "
        "a symbol defined/imported by that module, or a child module of its package. Keep package __init__.py "
        "exports and any __all__ declarations synchronized with the public symbols they expose. Use consistent "
        "absolute or correctly resolved relative imports, and do not create circular module-level imports. "
        "Include all required source files and package initializers when the chosen structure depends on them. "
        "Do not invent unrelated technologies or create arbitrary code beyond the requirement. "
        "For PostgreSQL projects, prefer psycopg2-binary for local/Windows test environments and "
        "psycopg2-binary>=2.9.9,<3 in one manifest entry; do not emit both psycopg2 and psycopg2-binary. "
        "For Python projects using Passlib bcrypt, declare passlib[bcrypt]==1.7.4 and bcrypt==4.1.2 consistently "
        "in both requirements.txt and pyproject.toml. Do not use unbounded bcrypt/passlib versions.\n\n"
        "For React applications using Vite, include a complete package.json with a working 'build' script, "
        "a root index.html with a module script pointing at the real application entry point, at least one "
        "separate React component, and a stylesheet imported or linked by the app. Ensure every relative "
        "JavaScript, HTML, and CSS asset reference points to a file in the generated project.\n\n"
        "DeveloperOutput Pydantic JSON Schema:\n"
        f"{json.dumps(developer_schema, indent=2)}"
    )

    prompt = (
        f"Project Name: {project_name}\n"
        f"Requirement: {requirement}\n"
        f"Technology Stack: {technology_stack}\n\n"
        f"Context from Planner Agent:\n{planner_context}\n\n"
        f"Context from Architect Agent:\n{architect_context}\n\n"
        f"Retrieved related source and interface knowledge (use only when relevant):\n{rag_context[:24000]}\n\n"
        "Generate a realistic project with the file structure and source code needed for this project. "
        "Before returning, cross-check every Python import against the complete generated file tree, verify imported "
        "symbols and package exports, and ensure the files use consistent package paths. "
        "Return exactly one DeveloperOutput JSON object with non-empty 'project_summary' and a non-empty 'files' array. "
        "Every file must include the schema-required fields and at least one file must contain actual non-whitespace content."
    )

    try:
        logger.info("[Phase3][Step 6] Gemini API request started for project_id=%s", project_id)
        output = _validate_developer_output(
            llm_service.generate_structured(
                prompt=prompt,
                response_model=DeveloperOutput,
                system_instruction=system_instruction,
            )
        )
        logger.info("[Phase3][Step 8] Developer output parsed for project_id=%s (files=%s)", project_id, len(output.files))

        if not output.files:
            raise LLMExecutionError("Developer Agent returned no generated files.")

        # Validate generated source before writing anything to disk. Each repair
        # gets the latest diagnostics and the complete merged project is checked
        # again before another repair or any filesystem writes.
        current_files = [file.model_dump() for file in output.files]
        for repair_attempt in range(MAX_VALIDATION_REPAIRS + 1):
            try:
                CodeValidator.validate(current_files, technology_stack=technology_stack)
                break
            except ValueError as validation_error:
                if repair_attempt >= MAX_VALIDATION_REPAIRS:
                    raise

                error_text = str(validation_error)
                logger.warning(
                    "Developer output validation failed; requesting repair %s/%s "
                    "for project_id=%s: %s",
                    repair_attempt + 1,
                    MAX_VALIDATION_REPAIRS,
                    project_id,
                    error_text,
                )

                affected_paths = {
                    path.replace("\\", "/")
                    for path in getattr(validation_error, "affected_paths", set())
                    if path
                }
                relevant_files = [
                    item
                    for item in current_files
                    if str(item.get("path", "")).replace("\\", "/") in affected_paths
                ]
                if not relevant_files:
                    relevant_files = current_files

                repair_prompt = (
                    f"Project Name: {project_name}\n"
                    f"Requirement: {requirement}\n"
                    f"Technology Stack: {technology_stack}\n\n"
                    f"Current static validation errors:\n{error_text}\n\n"
                    "Repair every reported error using the error locations and import/module "
                    "names as the source of truth. Return only changed or newly added files "
                    "using the required DeveloperOutput schema. Preserve existing paths, "
                    "public interfaces, and working behavior. Ensure internal imports resolve "
                    "to generated modules, imported symbols are actually available, package "
                    "exports and __all__ are valid, and module-level imports are acyclic. "
                    "Do not make unrelated changes.\n\n"
                    f"All existing project paths:\n"
                    f"{json.dumps([item.get('path') for item in current_files], indent=2)}\n\n"
                    f"Relevant original files:\n{json.dumps(relevant_files, indent=2)}"
                )

                repaired_output = _validate_developer_output(
                    llm_service.generate_structured(
                        prompt=repair_prompt,
                        response_model=DeveloperOutput,
                        system_instruction=(
                            system_instruction
                            + " You are repairing an existing generated project. Return changed "
                            "or newly added files only, and fix the reported validation errors "
                            "without unrelated rewrites."
                        ),
                    )
                )
                if not repaired_output.files:
                    raise ValueError(
                        "Developer Agent repair returned no changed files; "
                        f"validation remains unresolved: {error_text}"
                    )

                merged_files = {item["path"]: item for item in current_files}
                for repaired_file in repaired_output.files:
                    merged_files[repaired_file.path] = repaired_file.model_dump()
                current_files = list(merged_files.values())
                output = DeveloperOutput(
                    project_summary=repaired_output.project_summary or output.project_summary,
                    files=current_files,
                )
        else:
            raise ValueError("Developer Agent exhausted validation repairs without a valid project.")

        logger.info("Developer Agent output passed static validation for project_id=%s", project_id)

        logger.info("[Phase3][Step 9] File generation started for project_id=%s", project_id)
        generated = ProjectGenerator.generate_project_files(project_id, current_files)
        if not has_valid_developer_output_state({
            "developer_result": output.model_dump(),
            "generated_files": generated,
            "current_agent": "developer",
            "agent_status": "completed",
            "errors": state.get("errors", []),
        }):
            raise ValueError("Developer Agent generated no usable code files.")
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
            "developer_result": state.get("developer_result"),
            "current_agent": "developer",
            "agent_status": "failed",
            "agent_messages": messages,
            "generation_status": "failed",
            "generation_errors": errors,
            "generated_files": state.get("generated_files", []) or [],
            "workspace_path": state.get("workspace_path"),
            "errors": errors,
        }
