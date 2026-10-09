import json
import logging
from typing import Any, Dict, Optional

from app.agents.state import AgentState
from app.schemas.review import ReviewOutput
from app.services.llm_service import LLMConfigurationError, LLMExecutionError, LLMService

logger = logging.getLogger(__name__)


def reviewer_node(state: AgentState, llm_service: Optional[LLMService] = None) -> Dict[str, Any]:
    """Reviewer Agent checks generated project files for quality and security issues."""
    if llm_service is None:
        from app.services.llm_service import llm_service as default_llm
        llm_service = default_llm

    project_name = state.get("project_name", "Software Project")
    developer_result = state.get("developer_result") or {}
    generated_files = state.get("generated_files", [])

    if not developer_result and not generated_files:
        return {
            "current_agent": "reviewer",
            "agent_status": "failed",
            "quality_status": "failed",
            "review_findings": [{
                "severity": "high",
                "category": "quality",
                "description": "No generated project artifacts were available for review.",
                "suggestion": "Generate the project before running the review step.",
                "file_path": None,
            }],
            "agent_messages": ["[Reviewer Agent]: No generated files available for review."],
            "errors": ["Reviewer Agent Error: No generated project artifacts were available."],
        }

    prompt = (
        f"Review the generated project '{project_name}' for code quality and security issues.\n\n"
        f"Project summary: {developer_result.get('project_summary', 'N/A')}\n\n"
        f"Generated files:\n{json.dumps(generated_files, indent=2)}\n\n"
        "Return JSON matching the ReviewOutput schema with review_summary, quality_status, and findings. "
        "Findings should have severity, category, description, suggestion, and optional file_path."
    )

    system_instruction = (
        "You are a senior software review agent. Evaluate generated project files for correctness, maintainability, "
        "security risks, and missing guardrails. Provide concise but actionable findings."
    )

    try:
        review: ReviewOutput = llm_service.generate_structured(
            prompt=prompt,
            response_model=ReviewOutput,
            system_instruction=system_instruction,
        )

        messages = list(state.get("agent_messages", []))
        messages.append(f"[Reviewer Agent]: Review completed. Status: {review.quality_status}.")

        return {
            "review_summary": review.review_summary,
            "quality_status": review.quality_status,
            "review_findings": [finding.model_dump() for finding in review.findings],
            "current_agent": "reviewer",
            "agent_status": "completed",
            "agent_messages": messages,
            "errors": list(state.get("errors", [])),
        }

    except (LLMConfigurationError, LLMExecutionError) as exc:
        logger.error(f"Reviewer Agent failed: {exc}")
        errors = list(state.get("errors", []))
        errors.append(f"Reviewer Agent Error: {exc}")
        messages = list(state.get("agent_messages", []))
        messages.append(f"[Reviewer Agent]: Execution failed - {exc}")
        return {
            "current_agent": "reviewer",
            "agent_status": "failed",
            "quality_status": "failed",
            "review_findings": [],
            "agent_messages": messages,
            "errors": errors,
        }
