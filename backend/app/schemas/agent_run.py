from datetime import datetime
from typing import Optional, Dict, Any, List
from pydantic import BaseModel, ConfigDict, Field


class AgentRunResponse(BaseModel):
    id: str
    project_id: str
    agent_name: str
    status: str
    started_at: datetime
    completed_at: Optional[datetime] = None
    output: Optional[Dict[str, Any]] = None
    error: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class AgentAnalysisResponse(BaseModel):
    project_id: str
    status: str  # completed, failed
    planner: Optional[Dict[str, Any]] = None
    architect: Optional[Dict[str, Any]] = None
    generated_files: List[Dict[str, Any]] = Field(default_factory=list)
    agent_messages: List[str] = Field(default_factory=list)
    error: Optional[str] = None


class AgentDevelopResponse(BaseModel):
    project_id: str
    project_name: str
    status: str  # completed, failed
    generated_files: List[Dict[str, Any]] = Field(default_factory=list)
    file_count: int = 0
    agent_messages: List[str] = Field(default_factory=list)
    error: Optional[str] = None
