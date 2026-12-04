from typing import List

from pydantic import BaseModel, Field


class DeploymentArtifact(BaseModel):
    path: str = Field(..., description="Relative deployment file path")
    content: str = Field(..., description="Deployment configuration or instructions")


class DeploymentOutput(BaseModel):
    deployment_summary: str = Field(..., min_length=1)
    environment_variables: List[str] = Field(default_factory=list)
    missing_configuration: List[str] = Field(default_factory=list)
    deployment_instructions: List[str] = Field(default_factory=list)
    files: List[DeploymentArtifact] = Field(default_factory=list)
