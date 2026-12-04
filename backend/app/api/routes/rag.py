from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.dependencies.auth import get_current_user
from app.schemas.rag import (
    RAGDeleteResponse,
    RAGIndexResponse,
    RAGSearchRequest,
    RAGSearchResponse,
    RAGSearchResult,
    RAGStatusResponse,
)
from app.services.project_file_service import ensure_project_owner
from app.services.rag_service import RAGService, RAGError, RAGUnavailableError

router = APIRouter(prefix="/projects", tags=["Project Knowledge"], dependencies=[Depends(get_current_user)])


def _owner_project(db: Session, project_id: str, owner_id: str):
    try:
        return ensure_project_owner(db, project_id, owner_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/{project_id}/knowledge/index", response_model=RAGIndexResponse)
def index_project_knowledge(project_id: str, db: Session = Depends(get_db), current_user: str = Depends(get_current_user)):
    _owner_project(db, project_id, current_user)
    try:
        return RAGService().index_project(db, project_id)
    except RAGUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except (RAGError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/{project_id}/knowledge/documents", response_model=RAGIndexResponse)
async def upload_project_document(project_id: str, document: UploadFile = File(...), db: Session = Depends(get_db), current_user: str = Depends(get_current_user)):
    _owner_project(db, project_id, current_user)
    try:
        content = await document.read()
        return RAGService().index_uploaded_document(db, project_id, document.filename or "", content)
    except RAGUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except (RAGError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/{project_id}/knowledge/status", response_model=RAGStatusResponse)
def project_knowledge_status(project_id: str, db: Session = Depends(get_db), current_user: str = Depends(get_current_user)):
    _owner_project(db, project_id, current_user)
    try:
        return RAGService().status(project_id)
    except RAGUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc


@router.post("/{project_id}/knowledge/search", response_model=RAGSearchResponse)
def search_project_knowledge(project_id: str, request: RAGSearchRequest, db: Session = Depends(get_db), current_user: str = Depends(get_current_user)):
    _owner_project(db, project_id, current_user)
    try:
        results = RAGService().search(project_id, request.query, request.top_k, request.relevance_threshold)
    except RAGUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    return RAGSearchResponse(
        project_id=project_id,
        query=request.query,
        results=[RAGSearchResult(**result) for result in results],
    )


@router.delete("/{project_id}/knowledge", response_model=RAGDeleteResponse)
def delete_project_knowledge(project_id: str, db: Session = Depends(get_db), current_user: str = Depends(get_current_user)):
    _owner_project(db, project_id, current_user)
    try:
        return RAGService().delete_project_index(project_id)
    except RAGUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
