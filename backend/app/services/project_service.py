import hashlib
import json
from typing import List, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.models.project import Project
from app.models.project_creation_request import ProjectCreationRequest
from app.schemas.project import ProjectCreate, ProjectUpdate
from app.services.rag_service import safe_index_project


class ProjectCreationConflict(Exception):
    """An idempotency key was reused for a different owner or request payload."""


def _creation_fingerprint(project_in: ProjectCreate) -> str:
    payload = {
        "name": project_in.name,
        "description": project_in.description,
        "requirement": project_in.requirement,
        "technology_stack": project_in.technology_stack or "React, FastAPI, PostgreSQL",
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _find_idempotent_project(
    db: Session,
    idempotency_key: str,
    owner_id: str,
    payload_fingerprint: str,
) -> Optional[Project]:
    creation_request = (
        db.query(ProjectCreationRequest)
        .filter(ProjectCreationRequest.idempotency_key == idempotency_key)
        .first()
    )
    if not creation_request:
        return None
    if (
        creation_request.owner_id != owner_id
        or creation_request.payload_fingerprint != payload_fingerprint
    ):
        raise ProjectCreationConflict(
            "This save request key has already been used with different project details."
        )
    project = db.query(Project).filter(Project.id == creation_request.project_id).first()
    if not project:
        raise RuntimeError("The saved project request points to missing project data.")
    return project


def create_project(
    db: Session,
    project_in: ProjectCreate,
    owner_id: str | None = None,
    idempotency_key: str | None = None,
) -> Project:
    payload_fingerprint = _creation_fingerprint(project_in)
    if idempotency_key:
        if owner_id is None:
            raise ValueError("An owner is required for idempotent project creation.")
        existing = _find_idempotent_project(
            db, idempotency_key, owner_id, payload_fingerprint
        )
        if existing:
            safe_index_project(db, existing.id)
            return existing

    db_project = Project(
        name=project_in.name,
        description=project_in.description,
        requirement=project_in.requirement,
        technology_stack=project_in.technology_stack or "React, FastAPI, PostgreSQL",
        status="draft",
        owner_id=owner_id,
    )
    db.add(db_project)
    try:
        if idempotency_key:
            db.flush()
            db.add(ProjectCreationRequest(
                idempotency_key=idempotency_key,
                owner_id=owner_id,
                project_id=db_project.id,
                payload_fingerprint=payload_fingerprint,
            ))
        db.commit()
    except IntegrityError:
        db.rollback()
        if idempotency_key and owner_id is not None:
            existing = _find_idempotent_project(
                db, idempotency_key, owner_id, payload_fingerprint
            )
            if existing:
                safe_index_project(db, existing.id)
                return existing
        raise
    except Exception:
        db.rollback()
        raise

    db.refresh(db_project)
    safe_index_project(db, db_project.id)
    return db_project


def get_projects(db: Session, skip: int = 0, limit: int = 100, owner_id: str | None = None) -> List[Project]:
    query = db.query(Project)
    if owner_id is not None:
        query = query.filter(Project.owner_id == owner_id)
    return query.order_by(Project.created_at.desc()).offset(skip).limit(limit).all()


def get_project_by_id(db: Session, project_id: str, owner_id: str | None = None) -> Optional[Project]:
    query = db.query(Project).filter(Project.id == project_id)
    if owner_id is not None:
        query = query.filter(Project.owner_id == owner_id)
    return query.first()


def update_project(db: Session, project_id: str, project_in: ProjectUpdate, owner_id: str | None = None) -> Optional[Project]:
    db_project = get_project_by_id(db, project_id, owner_id)
    if not db_project:
        return None

    update_data = project_in.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(db_project, field, value)

    db.commit()
    db.refresh(db_project)
    safe_index_project(db, db_project.id)
    return db_project


def delete_project(db: Session, project_id: str, owner_id: str | None = None) -> bool:
    db_project = get_project_by_id(db, project_id, owner_id)
    if not db_project:
        return False
    db.query(ProjectCreationRequest).filter(
        ProjectCreationRequest.project_id == project_id
    ).delete(synchronize_session=False)
    from app.services.rag_service import RAGService, RAGError
    try:
        RAGService().delete_project_index(db_project.id)
    except RAGError:
        pass
    db.delete(db_project)
    db.commit()
    return True
