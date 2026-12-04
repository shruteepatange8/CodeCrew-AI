from __future__ import annotations

from pathlib import Path, PurePosixPath
from typing import Iterable, List, Dict, Any


class ProjectGenerator:
    """Safely generates and persists project files for a project workspace."""

    @staticmethod
    def _allows_empty_content(relative_path: str, language: str) -> bool:
        normalized_path = relative_path.replace("\\", "/")
        return (
            PurePosixPath(normalized_path).name == "__init__.py"
            and normalized_path.lower().endswith("__init__.py")
            and language.lower() in {"python", "py"}
        )

    @classmethod
    def validate_file_entry(cls, project_id: str, file_entry: Dict[str, Any]) -> None:
        if not isinstance(file_entry, dict):
            raise ValueError("Each generated file must be an object.")
        relative_path = file_entry.get("path")
        if not relative_path:
            raise ValueError("Each generated file requires a path.")
        cls.resolve_workspace_path(project_id, relative_path)
        content = file_entry.get("content")
        language = str(file_entry.get("language") or "").strip()
        if not isinstance(content, str):
            raise ValueError(f"Generated file content is empty or invalid: {relative_path}")
        if not content.strip() and not cls._allows_empty_content(relative_path, language):
            raise ValueError(f"Generated file content is empty or invalid: {relative_path}")

    @staticmethod
    def get_workspace_root(project_id: str) -> Path:
        if (
            not isinstance(project_id, str)
            or not project_id
            or project_id in {".", ".."}
            or "/" in project_id
            or "\\" in project_id
        ):
            raise ValueError("Invalid project identifier.")
        backend_root = Path(__file__).resolve().parents[2]
        return backend_root / "generated_projects" / project_id

    @staticmethod
    def resolve_workspace_path(project_id: str, relative_path: str) -> Path:
        if not relative_path or not isinstance(relative_path, str):
            raise ValueError("Generated file path is required.")
        if "\\" in relative_path or "\x00" in relative_path:
            raise ValueError(f"Unsafe generated path detected: {relative_path}")

        candidate = PurePosixPath(relative_path)
        if candidate.is_absolute() or ".." in candidate.parts:
            raise ValueError(f"Unsafe generated path detected: {relative_path}")

        workspace_root = ProjectGenerator.get_workspace_root(project_id)
        resolved = (workspace_root / candidate).resolve()
        workspace_root_resolved = workspace_root.resolve()

        try:
            resolved.relative_to(workspace_root_resolved)
        except ValueError as exc:
            raise ValueError(f"Generated path escapes the project workspace: {relative_path}") from exc

        return resolved

    @classmethod
    def generate_project_files(cls, project_id: str, files: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
        generated: List[Dict[str, Any]] = []
        workspace_root = cls.get_workspace_root(project_id)
        workspace_root.mkdir(parents=True, exist_ok=True)

        file_entries = list(files)
        for file_entry in file_entries:
            cls.validate_file_entry(project_id, file_entry)

        for file_entry in file_entries:
            relative_path = file_entry["path"]
            content = file_entry["content"]
            target_path = cls.resolve_workspace_path(project_id, relative_path)
            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_path.write_text(content, encoding="utf-8")

            generated.append({
                "path": relative_path,
                "file_type": file_entry.get("type", "source"),
                "language": file_entry.get("language", "text"),
                "purpose": file_entry.get("purpose", ""),
                "content": content,
                "workspace_path": str(target_path),
            })

        return generated
