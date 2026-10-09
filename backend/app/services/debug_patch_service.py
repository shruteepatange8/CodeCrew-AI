from pathlib import Path
from typing import List

from app.schemas.debugger import DebugPatch
from app.services.code_patcher import CodePatchError, CodePatcher
from app.services.project_generator import ProjectGenerator


class DebugPatchError(CodePatchError):
    """Backward-compatible name for unsafe or invalid debugger patches."""


class DebugPatchService:
    """Compatibility facade for the hardened Phase 5 code patcher."""

    @classmethod
    def _resolve(cls, project_id: str, file_path: str) -> Path:
        try:
            return CodePatcher.resolve_path(project_id, file_path)
        except CodePatchError as exc:
            raise DebugPatchError(str(exc)) from exc

    @classmethod
    def validate_and_apply(cls, project_id: str, patch: DebugPatch) -> Path:
        try:
            CodePatcher.apply_all(project_id, [patch])
            return CodePatcher.resolve_path(project_id, patch.file_path)
        except CodePatchError as exc:
            raise DebugPatchError(str(exc)) from exc

    @classmethod
    def apply_all(cls, project_id: str, patches: List[DebugPatch]) -> List[str]:
        try:
            return CodePatcher.apply_all(project_id, patches)
        except CodePatchError as exc:
            raise DebugPatchError(str(exc)) from exc
