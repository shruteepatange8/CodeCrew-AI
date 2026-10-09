"""Constrained source patching for the Phase 5 self-correction loop."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Iterable, List

from app.schemas.debugger import DebugPatch
from app.services.project_generator import ProjectGenerator


class CodePatchError(ValueError):
    """Raised when a proposed source patch cannot be safely applied."""


@dataclass(frozen=True)
class PatchSnapshot:
    path: Path
    original: str


class CodePatcher:
    """Apply exact, source-only patches confined to one generated workspace."""

    @classmethod
    def _workspace(cls, project_id: str) -> Path:
        return ProjectGenerator.get_workspace_root(project_id).resolve()

    @classmethod
    def resolve_path(cls, project_id: str, file_path: str) -> Path:
        if not isinstance(file_path, str) or not file_path or "\x00" in file_path:
            raise CodePatchError("Patch file path is required.")
        if "\\" in file_path or Path(file_path).is_absolute():
            raise CodePatchError("Absolute or platform-specific patch paths are not allowed.")
        relative = PurePosixPath(file_path)
        if relative.is_absolute() or ".." in relative.parts:
            raise CodePatchError("Patch path traversal is not allowed.")
        if "tests" in relative.parts:
            raise CodePatchError("Debugger patches may not modify generated tests.")

        workspace = cls._workspace(project_id)
        candidate = workspace.joinpath(*relative.parts)
        current = workspace
        for part in relative.parts[:-1]:
            current = current / part
            if current.is_symlink():
                raise CodePatchError("Patch path contains a symlink escape.")

        resolved = candidate.resolve(strict=False)
        try:
            resolved.relative_to(workspace)
        except ValueError as exc:
            raise CodePatchError("Patch target escapes the project workspace.") from exc
        if candidate.is_symlink():
            raise CodePatchError("Symlink patch targets are not allowed.")
        return resolved

    @classmethod
    def prepare(cls, project_id: str, patch: DebugPatch) -> PatchSnapshot:
        path = cls.resolve_path(project_id, patch.file_path)
        if not path.is_file():
            raise CodePatchError(f"Patch target does not exist: {patch.file_path}")
        try:
            current = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise CodePatchError(f"Patch target cannot be read: {patch.file_path}") from exc
        occurrences = current.count(patch.original_code)
        if occurrences == 0:
            raise CodePatchError(f"Patch is stale; original code was not found in {patch.file_path}.")
        if occurrences > 1:
            raise CodePatchError(
                f"Patch is ambiguous; original code matched {occurrences} times in {patch.file_path}."
            )
        replacement = current.replace(patch.original_code, patch.replacement_code, 1)
        if path.suffix.lower() == ".py":
            try:
                ast.parse(replacement, filename=str(path))
            except SyntaxError as exc:
                raise CodePatchError(f"Patched Python is invalid: {exc}") from exc
        return PatchSnapshot(path=path, original=current)

    @classmethod
    def apply_prepared(cls, snapshot: PatchSnapshot, patch: DebugPatch) -> None:
        replacement = snapshot.original.replace(patch.original_code, patch.replacement_code, 1)
        try:
            snapshot.path.write_text(replacement, encoding="utf-8")
        except OSError as exc:
            raise CodePatchError(f"Patch could not be written: {snapshot.path.name}") from exc

    @classmethod
    def apply_all(cls, project_id: str, patches: Iterable[DebugPatch]) -> List[str]:
        patch_list = list(patches)
        if not patch_list:
            raise CodePatchError("At least one source patch is required.")
        prepared = [(patch, cls.prepare(project_id, patch)) for patch in patch_list]
        applied: List[PatchSnapshot] = []
        try:
            for patch, snapshot in prepared:
                cls.apply_prepared(snapshot, patch)
                applied.append(snapshot)
        except Exception:
            cls.rollback(applied)
            raise
        return [patch.file_path for patch, _ in prepared]

    @staticmethod
    def rollback(snapshots: Iterable[PatchSnapshot]) -> None:
        for snapshot in reversed(list(snapshots)):
            snapshot.path.write_text(snapshot.original, encoding="utf-8")


# Explicit alias for callers that use the service-style name.
SafeCodePatcher = CodePatcher
