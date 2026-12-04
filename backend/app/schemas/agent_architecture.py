from typing import List, Optional
from pydantic import BaseModel, Field, field_validator


class ComponentSpec(BaseModel):
    name: str = Field(..., description="Component or layer name, e.g. Frontend UI, API Gateway, Service Layer")
    description: str = Field(..., description="Role and responsibilities of this component")
    technology: str = Field(..., description="Technology or framework used for this component")


class DataEntityField(BaseModel):
    name: str = Field(..., description="Field attribute name")
    type: str = Field(..., description="Data type, e.g., String, Integer, DateTime, Boolean")
    constraints: str = Field(..., description="Database constraints, e.g., Primary Key, Foreign Key, Not Null, Unique")


class DataEntity(BaseModel):
    name: str = Field(..., description="Entity model name, e.g. User, Student, AttendanceRecord")
    description: str = Field(..., description="Business purpose of this entity")
    fields: List[DataEntityField] = Field(..., description="Attributes of this entity")
    relationships: List[str] = Field(default_factory=list, description="Relationships with other entities")


class APIEndpointSpec(BaseModel):
    method: str = Field(..., description="HTTP Method: GET, POST, PUT, DELETE")
    path: str = Field(..., description="URL endpoint path, e.g. /api/students")
    summary: str = Field(..., description="Brief endpoint description")
    request_body: Optional[str] = Field(None, description="Expected request payload model or description")
    response_model: str = Field(..., description="Expected HTTP response model or status")


class ArchitecturePlan(BaseModel):
    architecture_summary: str = Field(..., min_length=1, description="Executive overview of system architecture")
    components: List[ComponentSpec] = Field(..., min_length=1, description="System architectural components")
    data_models: List[DataEntity] = Field(..., description="Database entities and relational schemas")
    api_endpoints: List[APIEndpointSpec] = Field(..., description="REST API route definitions")
    project_structure: List[str] = Field(..., min_length=1, description="Proposed directory and file tree")
    technology_decisions: List[str] = Field(..., min_length=1, description="Rationale for major technology stack choices")

    @field_validator("architecture_summary")
    @classmethod
    def architecture_summary_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("architecture_summary must not be blank.")
        return value
