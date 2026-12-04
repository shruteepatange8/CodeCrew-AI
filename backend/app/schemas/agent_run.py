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
    review_summary: Optional[str] = None
    review_findings: List[Dict[str, Any]] = Field(default_factory=list)
    quality_status: Optional[str] = None
    documentation_summary: Optional[str] = None
    documentation_files: List[Dict[str, Any]] = Field(default_factory=list)
    documentation_status: Optional[str] = None
    deployment_summary: Optional[str] = None
    deployment_files: List[Dict[str, Any]] = Field(default_factory=list)
    deployment_env_vars: List[str] = Field(default_factory=list)
    deployment_missing_configuration: List[str] = Field(default_factory=list)
    deployment_instructions: List[str] = Field(default_factory=list)
    deployment_status: Optional[str] = None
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


class WorkflowExecutionResponse(BaseModel):
    execution_id: str
    project_id: str
    status: str
    current_agent: Optional[str] = None
    resume_from: Optional[str] = None
    progress: int = 0
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    messages: List[str] = Field(default_factory=list)
    output_revision: int = 0
    agent_updates: List[Dict[str, Any]] = Field(default_factory=list)
    created_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)
