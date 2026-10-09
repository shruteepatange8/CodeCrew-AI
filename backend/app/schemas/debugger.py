from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class DebugPatch(BaseModel):
    file_path: str = Field(..., min_length=1)
    original_code: str = Field(..., min_length=1)
    replacement_code: str
    reason: str = Field(..., min_length=1)


class DebuggerResult(BaseModel):
    status: Literal["fix_available", "no_fix", "analysis_failed"] = "no_fix"
    failure_type: str = "unknown"
    diagnosis: str = ""
    root_cause: str = ""
    explanation: str = ""
    affected_files: List[str] = Field(default_factory=list)
    affected_symbols: List[str] = Field(default_factory=list)
    proposed_changes: List[str] = Field(default_factory=list)
    patches: List[DebugPatch] = Field(default_factory=list)
    structured_patch: List[DebugPatch] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    should_retry: bool = False

    def effective_patches(self) -> List[DebugPatch]:
        """Return the canonical patch list while accepting the legacy field."""
        return self.patches or self.structured_patch


class DebugRequest(BaseModel):
    project_id: str = Field(..., min_length=1)
    test_run_id: str = Field(..., min_length=1)


class DebugResponse(BaseModel):
    project_id: str
    test_run_id: str
    status: str
    debug_iterations: int = 0
    root_causes: List[str] = Field(default_factory=list)
    affected_files: List[str] = Field(default_factory=list)
    patches_applied: List[str] = Field(default_factory=list)
    final_test_status: str
    remaining_failures: List[str] = Field(default_factory=list)
    debug_history: List[dict] = Field(default_factory=list)
    error: Optional[str] = None
