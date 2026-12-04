import logging
from typing import List, Optional
from sqlalchemy.orm import Session

from app.models.project import Project
from app.models.project_file import ProjectFile
from app.services.project_generator import ProjectGenerator
from app.services.rag_service import safe_index_project

logger = logging.getLogger(__name__)


def ensure_project_exists(db: Session, project_id: str) -> Project:
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise ValueError(f"Project with ID '{project_id}' not found.")
    return project


def ensure_project_owner(db: Session, project_id: str, owner_id: str) -> Project:
    project = (
        db.query(Project)
        .filter(Project.id == project_id, Project.owner_id == owner_id)
        .first()
    )
    if not project:
        raise ValueError(f"Project with ID '{project_id}' not found.")
    return project


def persist_generated_files(db: Session, project_id: str, generated_files: List[dict]) -> List[ProjectFile]:
    ensure_project_exists(db, project_id)
    stored_files: List[ProjectFile] = []
    validated_files = []
    seen_paths = set()

    for file_data in generated_files or []:
        ProjectGenerator.validate_file_entry(project_id, file_data)
        path = file_data["path"]
        if path in seen_paths:
            raise ValueError(f"Duplicate generated file path: {path}")
        seen_paths.add(path)
        validated_files.append(file_data)

    for file_data in validated_files:
        path = file_data["path"]
        content = file_data["content"]

        existing = (
            db.query(ProjectFile)
            .filter(ProjectFile.project_id == project_id, ProjectFile.path == path)
            .first()
        )

        if existing:
            existing.file_type = (file_data.get("file_type") or file_data.get("type") or existing.file_type or "source")
            existing.language = file_data.get("language") or existing.language or "text"
            existing.purpose = file_data.get("purpose") or existing.purpose or ""
            existing.content = content
            stored_files.append(existing)
            continue

        new_file = ProjectFile(
            project_id=project_id,
            path=path,
            file_type=file_data.get("file_type") or file_data.get("type") or "source",
            language=file_data.get("language") or "text",
            purpose=file_data.get("purpose") or "",
            content=content,
        )
        db.add(new_file)
        db.flush()
        stored_files.append(new_file)

    db.commit()
    safe_index_project(db, project_id)
    return stored_files


def remove_stale_generated_files(
    db: Session,
    project_id: str,
    stale_files: dict[str, str],
) -> List[str]:
    """Remove only checkpointed generated files whose current copies still match."""
    ensure_project_exists(db, project_id)
    removed_paths = []
    removed_workspace_files = []

    try:
        for path, expected_content in stale_files.items():
            if not isinstance(path, str) or not path or not isinstance(expected_content, str):
                continue
            try:
                target = ProjectGenerator.resolve_workspace_path(project_id, path)
            except ValueError:
                logger.warning(
                    "Skipped stale generated file with an unsafe path for project %s.",
                    project_id,
                )
                continue

            stored = (
                db.query(ProjectFile)
                .filter(ProjectFile.project_id == project_id, ProjectFile.path == path)
                .first()
            )
            workspace_exists = target.is_file()
            workspace_content = (
                target.read_text(encoding="utf-8")
                if workspace_exists
                else None
            )
            stored_content = stored.content if stored else None

            if (
                stored
                and workspace_exists
                and stored_content != workspace_content
            ):
                logger.warning(
                    "Skipped stale generated file removal because stored copies differ "
                    "for project %s at %s.",
                    project_id,
                    path,
                )
                continue
            if stored and stored_content != expected_content:
                continue
            if workspace_exists and workspace_content != expected_content:
                continue

            if stored:
                db.delete(stored)
            if workspace_exists:
                target.unlink()
                removed_workspace_files.append((target, workspace_content))
            if stored or workspace_exists:
                removed_paths.append(path)

        db.commit()
    except Exception:
        db.rollback()
        for target, content in removed_workspace_files:
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
            except OSError:
                logger.exception(
                    "Failed to restore generated file after cleanup rollback: %s",
                    target,
                )
        raise

    if removed_paths:
        safe_index_project(db, project_id)
    return removed_paths


def sync_workspace_files(db: Session, project_id: str, paths: Optional[List[str]] = None) -> List[ProjectFile]:
    """Synchronize generated workspace content back into ProjectFile records."""
    workspace = ProjectGenerator.get_workspace_root(project_id)
    if not workspace.exists():
        raise ValueError(f"Generated workspace does not exist for project '{project_id}'.")
    selected = paths or [
        path.relative_to(workspace).as_posix()
        for path in workspace.rglob("*")
        if path.is_file() and path.name != "test_report_junit.xml"
    ]
    files = []
    for relative_path in selected:
        target = ProjectGenerator.resolve_workspace_path(project_id, relative_path)
        if not target.is_file():
            raise ValueError(f"Workspace file does not exist: {relative_path}")
        files.append({
            "path": relative_path,
            "file_type": "test" if "/tests/" in f"/{relative_path}/" or relative_path.startswith("tests/") else "source",
            "language": target.suffix.lstrip(".") or "text",
            "purpose": "",
            "content": target.read_text(encoding="utf-8"),
        })
    return persist_generated_files(db, project_id, files)


def list_project_files(db: Session, project_id: str) -> List[ProjectFile]:
    ensure_project_exists(db, project_id)
    return (
        db.query(ProjectFile)
        .filter(ProjectFile.project_id == project_id)
        .order_by(ProjectFile.path.asc())
        .all()
    )


def get_project_file(db: Session, project_id: str, file_id: str) -> Optional[ProjectFile]:
    ensure_project_exists(db, project_id)
    return (
        db.query(ProjectFile)
        .filter(ProjectFile.project_id == project_id, ProjectFile.id == file_id)
        .first()
    )
