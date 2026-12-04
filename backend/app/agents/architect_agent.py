import json
import logging
from typing import Dict, Any
from app.agents.state import AgentState
from app.schemas.agent_architecture import ArchitecturePlan
from app.schemas.agent_planning import ProjectPlan
from app.services.llm_service import LLMService, LLMExecutionError, LLMConfigurationError

logger = logging.getLogger(__name__)


def architect_node(state: AgentState, llm_service: LLMService = None) -> Dict[str, Any]:
    """
    Architect Agent Node:
    Takes the original requirement, technology stack, AND the Planner Agent's structured plan output
    to design a comprehensive technical architecture (system components, database models, REST API specs,
    proposed folder tree, and technology decisions).
    """
    if llm_service is None:
        from app.services.llm_service import llm_service as default_llm
        llm_service = default_llm

    # If Planner Agent failed or has errors, abort or report
    if state.get("agent_status") == "failed" and not state.get("planning_result"):
        logger.warning("Architect Agent skipped because preceding Planner Agent failed.")
        messages = list(state.get("agent_messages", []))
        messages.append("[Architect Agent]: Skipped execution due to Planner Agent failure.")
        return {
            "current_agent": "architect",
            "agent_status": "failed",
            "agent_messages": messages,
        }

    project_name = state.get("project_name", "Software Project")
    requirement = state.get("requirement", "")
    technology_stack = state.get("technology_stack", "React, FastAPI, PostgreSQL")
    planning_result = state.get("planning_result") or {}
    rag_context = state.get("rag_context", "")

    try:
        ProjectPlan.model_validate(planning_result)
    except ValueError as exc:
        message = f"Architect Agent Error: Invalid Planner output: {exc}"
        errors = list(state.get("errors", []))
        errors.append(message)
        messages = list(state.get("agent_messages", []))
        messages.append(f"[Architect Agent]: {message}")
        return {
            "current_agent": "architect",
            "agent_status": "failed",
            "agent_messages": messages,
            "errors": errors,
        }

    logger.info(f"Architect Agent starting architectural design for project '{project_name}' using Planner context.")

    system_instruction = (
        "You are the Lead Systems Architect AI Agent in CodeCrew AI software engineering platform. "
        "Your task is to take the user requirement, tech stack, and the Project Planner Agent's structured output "
        "to design a high-level system architecture, database data models with fields & types, REST API endpoints, "
        "a proposed folder/file structure tree, and clear technology decisions. "
        "Return ONLY valid JSON matching the required schema. Do not return Markdown, explanations, "
        "comments, or any text outside the JSON object."
    )

    planner_context_str = json.dumps(planning_result, indent=2)

    prompt = (
        f"Project Name: {project_name}\n"
        f"Selected Tech Stack: {technology_stack}\n\n"
        f"Original Requirement Specification:\n{requirement}\n\n"
        f"Context from Planner Agent:\n{planner_context_str}\n\n"
        f"Retrieved architecture knowledge (use only when relevant):\n{rag_context[:24000]}\n\n"
        f"Design the complete, production-ready technical architecture based strictly on this planning context."
    )

    try:
        arch_plan: ArchitecturePlan = llm_service.generate_structured(
            prompt=prompt,
            response_model=ArchitecturePlan,
            system_instruction=system_instruction
        )

        arch_dict = arch_plan.model_dump()

        messages = list(state.get("agent_messages", []))
        messages.append(f"[Architect Agent]: Designed architecture with {len(arch_plan.components)} components, {len(arch_plan.data_models)} database models, and {len(arch_plan.api_endpoints)} API endpoints.")

        return {
            "architecture_result": arch_dict,
            "current_agent": "architect",
            "agent_status": "completed",
            "agent_messages": messages,
        }

    except (LLMConfigurationError, LLMExecutionError, ValueError) as e:
        logger.error(f"Architect Agent failed: {str(e)}")
        errors = list(state.get("errors", []))
        errors.append(f"Architect Agent Error: {str(e)}")
        messages = list(state.get("agent_messages", []))
        messages.append(f"[Architect Agent]: Execution failed - {str(e)}")

        return {
            "current_agent": "architect",
            "agent_status": "failed",
            "agent_messages": messages,
            "errors": errors
        }
