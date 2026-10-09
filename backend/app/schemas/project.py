from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field
from pydantic import field_validator


def _reject_placeholder_string(value: Optional[str], field_name: str) -> Optional[str]:
    if value is None:
        return value
    if value.strip().lower() == "string":
        raise ValueError(f"{field_name} cannot be the placeholder value 'string'.")
    return value


class ProjectBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=255, description="Project name")
    description: Optional[str] = Field(None, description="Optional brief description")
    requirement: str = Field(..., min_length=5, description="Software requirement details")
    technology_stack: str = Field(
        default="React, FastAPI, PostgreSQL",
        description="Comma-separated or formatted technology stack"
    )
    status: str = Field(default="draft", description="Project lifecycle status")


class ProjectCreate(BaseModel):
    name: str = Field(
        ...,
        min_length=1,
        max_length=255,
        json_schema_extra={"example": "Student Management System"}
    )
    description: Optional[str] = Field(
        None,
        json_schema_extra={"example": "A modern system for tracking students and attendance."}
    )
    requirement: str = Field(
        ...,
        min_length=5,
        json_schema_extra={"example": "Create a Student Management System with authentication, student CRUD, attendance tracking and an admin dashboard."}
    )
    technology_stack: Optional[str] = Field(
        default="React, FastAPI, PostgreSQL",
        json_schema_extra={"example": "React, FastAPI, PostgreSQL"}
    )

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _reject_placeholder_string(value, "name")


class ProjectUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = None
    requirement: Optional[str] = Field(None, min_length=5)
    technology_stack: Optional[str] = None
    status: Optional[str] = Field(None, description="Status: draft, planning, in_progress, completed, failed")

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: Optional[str]) -> Optional[str]:
        return _reject_placeholder_string(value, "name")


class ProjectResponse(ProjectBase):
    id: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
