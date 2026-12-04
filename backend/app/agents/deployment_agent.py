import json
import logging
from typing import Any, Dict, Optional

from app.agents.state import AgentState
from app.schemas.deployment import DeploymentOutput
from app.services.llm_service import LLMConfigurationError, LLMExecutionError, LLMService
from app.services.project_generator import ProjectGenerator

logger = logging.getLogger(__name__)


def deployment_node(state: AgentState, llm_service: Optional[LLMService] = None) -> Dict[str, Any]:
    """Analyze deployment readiness and generate safe, local deployment artifacts."""
    if llm_service is None:
        from app.services.llm_service import llm_service as default_llm
        llm_service = default_llm

    project_name = state.get("project_name", "")
    technology_stack = state.get("technology_stack", "")
    generated_files = state.get("generated_files") or []
    rag_context = state.get("rag_context", "")
    if not project_name.strip() or not technology_stack.strip() or not generated_files:
        message = "Deployment Agent Error: Project name, technology stack, and generated files are required."
        return {
            "current_agent": "deployment",
            "agent_status": "failed",
            "deployment_status": "failed",
            "deployment_files": [],
            "deployment_errors": [message],
            "agent_messages": [*state.get("agent_messages", []), f"[Deployment Agent]: {message}"],
            "errors": [*state.get("errors", []), message],
        }

    prompt = (
        f"Project Name: {project_name}\nTechnology Stack: {technology_stack}\n"
        f"Generated files:\n{json.dumps(generated_files, ensure_ascii=True)[:50000]}\n"
        f"Retrieved project knowledge:\n{rag_context[:24000]}\n\n"
        "Analyze deployment readiness. Generate Dockerfile and docker-compose.yml only when appropriate "
        "for the actual stack. List required environment variable names without values. "
        "Do not invent services, credentials, or external deployment actions. "
        "Return JSON matching DeploymentOutput."
    )
    system = (
        "You are the Deployment Agent for CodeCrew AI. Produce deployment configuration and instructions "
        "based only on supplied project evidence. Never include secrets or claim that deployment was performed."
    )
    try:
        output: DeploymentOutput = llm_service.generate_structured(
            prompt=prompt,
            response_model=DeploymentOutput,
            system_instruction=system,
        )
        if not output.deployment_summary.strip():
            raise ValueError("Deployment Agent returned an empty deployment summary.")
        for item in output.files:
            ProjectGenerator.resolve_workspace_path(state.get("project_id", ""), item.path)
            if not item.content.strip():
                raise ValueError(f"Deployment artifact is empty: {item.path}")
        files = [artifact.model_dump() for artifact in output.files]
        messages = [*state.get("agent_messages", []), f"[Deployment Agent]: Deployment analysis completed with {len(files)} artifact(s)."]
        return {
            "deployment_summary": output.deployment_summary,
            "deployment_files": files,
            "deployment_env_vars": output.environment_variables,
            "deployment_missing_configuration": output.missing_configuration,
            "deployment_instructions": output.deployment_instructions,
            "deployment_status": "completed",
            "current_agent": "deployment",
            "agent_status": "completed",
            "agent_messages": messages,
            "errors": list(state.get("errors", [])),
        }
    except (LLMConfigurationError, LLMExecutionError, ValueError) as exc:
        logger.error("Deployment Agent failed: %s", exc)
        message = f"Deployment Agent Error: {exc}"
        return {
            "current_agent": "deployment",
            "agent_status": "failed",
            "deployment_status": "failed",
            "deployment_files": [],
            "deployment_errors": [message],
            "agent_messages": [*state.get("agent_messages", []), f"[Deployment Agent]: Execution failed - {exc}"],
            "errors": [*state.get("errors", []), message],
        }
