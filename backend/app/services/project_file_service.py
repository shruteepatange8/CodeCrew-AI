from typing import List, Optional
from sqlalchemy.orm import Session

from app.models.project import Project
from app.models.project_file import ProjectFile


def ensure_project_exists(db: Session, project_id: str) -> Project:
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise ValueError(f"Project with ID '{project_id}' not found.")
    return project


def persist_generated_files(db: Session, project_id: str, generated_files: List[dict]) -> List[ProjectFile]:
    ensure_project_exists(db, project_id)
    stored_files: List[ProjectFile] = []

    for file_data in generated_files or []:
        path = (file_data or {}).get("path")
        if not path:
            continue

        existing = (
            db.query(ProjectFile)
            .filter(ProjectFile.project_id == project_id, ProjectFile.path == path)
            .first()
        )

        if existing:
            existing.file_type = (file_data.get("file_type") or file_data.get("type") or existing.file_type or "source")
            existing.language = file_data.get("language") or existing.language or "text"
            existing.purpose = file_data.get("purpose") or existing.purpose or ""
            existing.content = file_data.get("content") or existing.content or ""
            stored_files.append(existing)
            continue

        new_file = ProjectFile(
            project_id=project_id,
            path=path,
            file_type=file_data.get("file_type") or file_data.get("type") or "source",
            language=file_data.get("language") or "text",
            purpose=file_data.get("purpose") or "",
            content=file_data.get("content") or "",
        )
        db.add(new_file)
        db.flush()
        stored_files.append(new_file)

    db.commit()
    return stored_files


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
