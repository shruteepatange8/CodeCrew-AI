from typing import List
from app.dependencies.auth import get_current_user
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.schemas.project import ProjectCreate, ProjectUpdate, ProjectResponse
from app.services import project_service

router = APIRouter(prefix="/projects", tags=["Projects"], dependencies=[Depends(get_current_user)])

@router.post("/", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED, summary="Create new project")
async def create_project(project_in: ProjectCreate, db: Session = Depends(get_db)):
    """Create a new software project requirement entry."""
    try:
        return project_service.create_project(db, project_in)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create project: {str(e)}",
        )

@router.get("/", response_model=List[ProjectResponse], summary="List all projects")
async def list_projects(skip: int = 0, limit: int = 100, db: Session = Depends(get_db)):
    """Retrieve all created projects ordered by creation date descending."""
    return project_service.get_projects(db, skip=skip, limit=limit)

@router.get("/{project_id}", response_model=ProjectResponse, summary="Get project by ID")
async def get_project(project_id: str, db: Session = Depends(get_db)):
    """Fetch details for a single project by its unique ID."""
    project = project_service.get_project_by_id(db, project_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project with ID '{project_id}' not found.",
        )
    return project

@router.put("/{project_id}", response_model=ProjectResponse, summary="Update project")
async def update_project(project_id: str, project_in: ProjectUpdate, db: Session = Depends(get_db)):
    """Update project attributes (name, description, requirement, technology_stack, status)."""
    updated_project = project_service.update_project(db, project_id, project_in)
    if not updated_project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project with ID '{project_id}' not found.",
        )
    return updated_project

@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete project")
async def delete_project(project_id: str, db: Session = Depends(get_db)):
    """Delete a project by its unique ID."""
    success = project_service.delete_project(db, project_id)
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project with ID '{project_id}' not found.",
        )
    return None
