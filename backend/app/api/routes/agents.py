from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from app.dependencies.auth import get_current_user
from sqlalchemy.orm import Session
import logging
from app.database.session import get_db
from app.schemas.agent_run import AgentAnalysisResponse, AgentDevelopResponse, AgentRunResponse
from app.schemas.agent_testing import AgentTestingResponse
from app.schemas.debugger import DebugRequest, DebugResponse
from app.services import agent_service

router = APIRouter(prefix="/projects", tags=["Agents"], dependencies=[Depends(get_current_user)])
logger = logging.getLogger(__name__)


@router.post("/{project_id}/agents/analyze", response_model=AgentAnalysisResponse, status_code=status.HTTP_200_OK, summary="Run AI Agent Analysis")
def analyze_project(project_id: str, db: Session = Depends(get_db)):
    """
    Triggers the Phase 2 AI Multi-Agent execution pipeline (Planner Agent -> Architect Agent)
    for the specified project requirement.
    """
    return agent_service.run_project_analysis(db, project_id)


@router.post("/{project_id}/agents/develop", response_model=AgentDevelopResponse, status_code=status.HTTP_200_OK, summary="Run Developer Agent")
def develop_project(project_id: str, db: Session = Depends(get_db)):
    """
    Triggers the Phase 3 Developer Agent execution using existing Planner and Architect outputs.
    """
    logger.info("[Phase3][Step 1] Developer endpoint entered (project_id=%s)", project_id)
    response = agent_service.run_project_development(db, project_id)
    logger.info(
        "[Phase3][Step 12] Endpoint response returned (project_id=%s, status=%s, file_count=%s)",
        response.project_id,
        response.status,
        response.file_count,
    )
    return response


@router.post("/{project_id}/agents/test", response_model=AgentTestingResponse, status_code=status.HTTP_200_OK, summary="Run Testing Agent & Execute Tests")
def test_project(project_id: str, db: Session = Depends(get_db)):
    """
    Triggers Phase 4 Testing Agent to generate test cases, write test files,
    and execute tests safely within the generated project workspace.
    """
    return agent_service.run_project_testing(db, project_id)


@router.post("/{project_id}/agents/debug", response_model=DebugResponse, status_code=status.HTTP_200_OK, summary="Debug Failed Test Run")
def debug_project(project_id: str, request: DebugRequest, db: Session = Depends(get_db)):
    """Analyze and safely repair a failed generated-project test run."""
    if request.project_id != project_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Request project_id does not match path.")
    return agent_service.run_project_debugging(db, project_id, request.test_run_id)


@router.get("/{project_id}/agents/runs", response_model=List[AgentRunResponse], summary="Get Agent Execution History")
def get_agent_runs(project_id: str, db: Session = Depends(get_db)):
    """
    Retrieve historical execution run logs for the project.
    """
    return agent_service.get_project_agent_runs(db, project_id)
