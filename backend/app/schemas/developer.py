from typing import List, Optional
from pathlib import PurePosixPath
from pydantic import BaseModel, Field, ConfigDict, field_validator, model_validator


class GeneratedFile(BaseModel):
    path: str = Field(..., description="Relative project path under the generated workspace")
    type: str = Field(default="source", description="File kind: source, config, docs")
    language: str = Field(..., description="Programming language or file syntax")
    purpose: str = Field(..., description="What the file is for")
    content: str = Field(..., description="Complete generated file contents")

    model_config = ConfigDict(from_attributes=True)


class DeveloperOutput(BaseModel):
    project_summary: str = Field(
        ...,
        min_length=1,
        description="Overview of the generated project",
    )
    files: List[GeneratedFile] = Field(
        ...,
        min_length=1,
        description="Structured file list for the generated project",
    )

    model_config = ConfigDict(from_attributes=True)

    @field_validator("project_summary")
    @classmethod
    def project_summary_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("project_summary must not be blank.")
        return value

    @model_validator(mode="after")
    def files_must_contain_complete_content(self) -> "DeveloperOutput":
        paths = set()
        for file in self.files:
            path = file.path.replace("\\", "/")
            if path in paths:
                raise ValueError(f"Generated file path is duplicated: {path}")
            paths.add(path)
            if not file.content.strip() and not (
                PurePosixPath(path).name == "__init__.py"
                and file.language.lower() in {"python", "py"}
            ):
                raise ValueError(f"Generated file content must not be blank: {path}")
        return self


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
