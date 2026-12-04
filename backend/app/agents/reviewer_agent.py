from typing import Any, Dict, Optional

from app.agents.state import AgentState
from app.services.llm_service import LLMService


def reviewer_node(state: AgentState, llm_service: Optional[LLMService] = None) -> Dict[str, Any]:
    """Advance the workflow through Reviewer without making review requests."""
    messages = list(state.get("agent_messages", []))
    messages.append("[Reviewer Agent]: No review AI/API execution was performed.")
    return {
        "quality_status": "monitor_only",
        "reviewer_status": "monitor_only",
        "review_findings": [],
        "current_agent": "reviewer",
        "agent_status": "completed",
        "agent_messages": messages,
        "errors": list(state.get("errors", [])),
    }
