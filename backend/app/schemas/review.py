from typing import List, Optional
from pydantic import BaseModel, Field, ConfigDict


class ReviewFinding(BaseModel):
    severity: str = Field(..., description="Severity: low, medium, high")
    category: str = Field(..., description="Risk category such as security, quality, architecture")
    description: str = Field(..., description="Findings summary")
    suggestion: str = Field(..., description="Recommended fix or mitigation")
    file_path: Optional[str] = Field(default=None, description="Affected file path if known")

    model_config = ConfigDict(from_attributes=True)


class ReviewOutput(BaseModel):
    review_summary: str = Field(..., min_length=1, description="Overall quality review summary")
    quality_status: str = Field(default="passed", description="passed or failed")
    findings: List[ReviewFinding] = Field(default_factory=list, description="Review findings")

    model_config = ConfigDict(from_attributes=True)
