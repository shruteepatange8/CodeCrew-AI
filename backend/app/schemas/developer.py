from typing import List, Optional
from pydantic import BaseModel, Field, ConfigDict


class GeneratedFile(BaseModel):
    path: str = Field(..., description="Relative project path under the generated workspace")
    type: str = Field(default="source", description="File kind: source, config, docs")
    language: str = Field(..., description="Programming language or file syntax")
    purpose: str = Field(..., description="What the file is for")
    content: str = Field(default="", description="Generated file contents")

    model_config = ConfigDict(from_attributes=True)


class DeveloperOutput(BaseModel):
    project_summary: str = Field(..., description="Overview of the generated project")
    files: List[GeneratedFile] = Field(..., description="Structured file list for the generated project")

    model_config = ConfigDict(from_attributes=True)


class ProjectFileResponse(BaseModel):
    id: str
    project_id: str
    path: str
    file_type: str
    language: str
    purpose: str
    content: str

    model_config = ConfigDict(from_attributes=True)


class ProjectFileSummary(BaseModel):
    id: str
    project_id: str
    path: str
    file_type: str
    language: str
    purpose: str

    model_config = ConfigDict(from_attributes=True)
