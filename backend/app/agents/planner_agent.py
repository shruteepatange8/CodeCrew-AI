import logging
from typing import Dict, Any
from app.agents.state import AgentState
from app.schemas.agent_planning import ProjectPlan
from app.services.llm_service import LLMService, LLMExecutionError, LLMConfigurationError

logger = logging.getLogger(__name__)


def planner_node(state: AgentState, llm_service: LLMService = None) -> Dict[str, Any]:
    """
    Planner Agent Node:
    Analyzes project requirements, identifies functional modules, breaks the project
    into prioritized development tasks with dependencies, and outlines major technical requirements.
    """
    if llm_service is None:
        from app.services.llm_service import llm_service as default_llm
        llm_service = default_llm

    project_name = state.get("project_name", "Software Project")
    requirement = state.get("requirement", "")
    technology_stack = state.get("technology_stack", "React, FastAPI, PostgreSQL")
    rag_context = state.get("rag_context", "")

    if not project_name.strip() or project_name.strip().lower() == "software project":
        return _failure(state, "Planner Agent Error: A valid project name is required.")
    if not requirement.strip():
        return _failure(state, "Planner Agent Error: A non-empty requirement is required.")
    if not technology_stack.strip():
        return _failure(state, "Planner Agent Error: A technology stack is required.")

    logger.info(f"Planner Agent starting analysis for project '{project_name}'")

    system_instruction = (
        "You are the Lead Project Planner AI Agent in CodeCrew AI software engineering platform. "
        "Your task is to analyze user requirements, identify functional modules, create a structured list "
        "of development tasks with dependencies and priorities, and summarize major technical requirements. "
        "Return ONLY valid JSON matching the required schema. Do not return Markdown, explanations, "
        "comments, or any text outside the JSON object."
    )

    prompt = (
        f"Project Name: {project_name}\n"
        f"Selected Tech Stack: {technology_stack}\n"
        f"Software Requirement Specification:\n{requirement}\n\n"
        f"Retrieved project knowledge (use only when relevant):\n{rag_context[:24000]}\n\n"
        f"Analyze this requirement thoroughly and generate a comprehensive, structured project plan."
    )

    try:
        project_plan: ProjectPlan = llm_service.generate_structured(
            prompt=prompt,
            response_model=ProjectPlan,
            system_instruction=system_instruction
        )

        plan_dict = project_plan.model_dump()

        messages = list(state.get("agent_messages", []))
        messages.append(f"[Planner Agent]: Analyzed requirements and created {len(project_plan.development_tasks)} tasks across {len(project_plan.functional_modules)} modules.")

        return {
            "planning_result": plan_dict,
            "current_agent": "planner",
            "agent_status": "completed",
            "agent_messages": messages,
        }

    except (LLMConfigurationError, LLMExecutionError, ValueError) as e:
        logger.error(f"Planner Agent failed: {str(e)}")
        errors = list(state.get("errors", []))
        errors.append(f"Planner Agent Error: {str(e)}")
        messages = list(state.get("agent_messages", []))
        messages.append(f"[Planner Agent]: Execution failed - {str(e)}")

        return {
            "current_agent": "planner",
            "agent_status": "failed",
            "agent_messages": messages,
            "errors": errors
        }


def _failure(state: AgentState, message: str) -> Dict[str, Any]:
    errors = list(state.get("errors", []))
    errors.append(message)
    messages = list(state.get("agent_messages", []))
    messages.append(f"[Planner Agent]: {message}")
    return {
        "current_agent": "planner",
        "agent_status": "failed",
        "agent_messages": messages,
        "errors": errors,
    }
