from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from app.dependencies.auth import get_current_user
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.developer import ProjectFileResponse, ProjectFileSummary
from app.services.project_file_service import get_project_file, list_project_files, persist_generated_files

router = APIRouter(prefix="/projects", tags=["Project Files"], dependencies=[Depends(get_current_user)])


@router.get("/{project_id}/files", response_model=List[ProjectFileSummary], summary="List generated project files")
def list_files(project_id: str, db: Session = Depends(get_db)):
    try:
        files = list_project_files(db, project_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return [
        ProjectFileSummary(
            id=file.id,
            project_id=file.project_id,
            path=file.path,
            file_type=file.file_type,
            language=file.language,
            purpose=file.purpose,
        )
        for file in files
    ]


@router.get("/{project_id}/files/{file_id}", response_model=ProjectFileResponse, summary="Get a generated project file")
def get_file(project_id: str, file_id: str, db: Session = Depends(get_db)):
    try:
        file = get_project_file(db, project_id, file_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    if not file:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"File '{file_id}' not found for project '{project_id}'.")

    return ProjectFileResponse(
        id=file.id,
        project_id=file.project_id,
        path=file.path,
        file_type=file.file_type,
        language=file.language,
        purpose=file.purpose,
        content=file.content,
    )


@router.post("/{project_id}/files", response_model=List[ProjectFileResponse], status_code=status.HTTP_201_CREATED, summary="Store generated project files")
def save_files(project_id: str, files: List[dict], db: Session = Depends(get_db)):
    try:
        saved = persist_generated_files(db, project_id, files)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return [
        ProjectFileResponse(
            id=file.id,
            project_id=file.project_id,
            path=file.path,
            file_type=file.file_type,
            language=file.language,
            purpose=file.purpose,
            content=file.content,
        )
        for file in saved
    ]
