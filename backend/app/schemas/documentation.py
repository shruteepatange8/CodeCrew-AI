from typing import List
from pydantic import BaseModel, Field, ConfigDict


class DocumentationArtifact(BaseModel):
    path: str = Field(..., description="File path relative to project root")
    content: str = Field(..., description="Markdown or text content for the artifact")

    model_config = ConfigDict(from_attributes=True)


class DocumentationOutput(BaseModel):
    project_summary: str = Field(..., min_length=1, description="Documentation project summary")
    files: List[DocumentationArtifact] = Field(..., min_length=1, description="Documentation files")

    model_config = ConfigDict(from_attributes=True)
