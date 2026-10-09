from typing import List
from pydantic import BaseModel, Field


class DevelopmentTask(BaseModel):
    id: str = Field(..., description="Unique task identifier, e.g. TASK-001")
    title: str = Field(..., description="Short descriptive title of the task")
    description: str = Field(..., description="Detailed description of what needs to be implemented")
    priority: str = Field(..., description="Task priority: high, medium, low")
    dependencies: List[str] = Field(default_factory=list, description="IDs of tasks that must be completed prior to this task")


class ProjectPlan(BaseModel):
    project_summary: str = Field(..., description="High-level overview and objective of the project")
    functional_modules: List[str] = Field(..., description="List of major functional software modules")
    development_tasks: List[DevelopmentTask] = Field(..., description="Structured, ordered list of implementation tasks")
    technical_requirements: List[str] = Field(..., description="Key technical requirements and constraints")
