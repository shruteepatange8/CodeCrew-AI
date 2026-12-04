from typing import List
from fastapi import APIRouter, Depends, HTTPException, Query, status
from app.dependencies.auth import get_current_user
from sqlalchemy.orm import Session
import logging
from app.database.session import get_db
from app.schemas.agent_run import AgentAnalysisResponse, AgentDevelopResponse, AgentRunResponse, WorkflowExecutionResponse
from app.schemas.agent_testing import AgentTestingResponse
from app.schemas.debugger import DebugRequest, DebugResponse
from app.services import agent_service

router = APIRouter(prefix="/projects", tags=["Agents"], dependencies=[Depends(get_current_user)])
logger = logging.getLogger(__name__)


@router.post("/{project_id}/agents/analyze", response_model=WorkflowExecutionResponse, status_code=status.HTTP_202_ACCEPTED, summary="Submit AI Agent Analysis")
def analyze_project(project_id: str, retry: bool = False, db: Session = Depends(get_db), current_user: str = Depends(get_current_user)):
    """
    Triggers the Phase 2 AI Multi-Agent execution pipeline (Planner Agent -> Architect Agent)
    for the specified project requirement.
    """
    execution = agent_service.submit_project_analysis(db, project_id, current_user, retry=retry)
    return WorkflowExecutionResponse(
        execution_id=execution.id,
        project_id=execution.project_id,
        status=execution.status,
        current_agent=execution.current_agent,
        resume_from=getattr(execution, "resume_from", None),
        progress=execution.progress,
        result=execution.result,
        error=execution.error,
        messages=execution.messages or [],
        created_at=execution.created_at,
        started_at=execution.started_at,
        completed_at=execution.completed_at,
    )


def _execution_response(
    db: Session,
    execution,
    current_user: str,
    after_output_revision: int,
) -> WorkflowExecutionResponse:
    output_revision, agent_updates = agent_service.get_execution_agent_updates(
        db,
        execution.project_id,
        execution.id,
        after_revision=after_output_revision,
        owner_id=current_user,
    )
    return WorkflowExecutionResponse(
        execution_id=execution.id,
        project_id=execution.project_id,
        status=execution.status,
        current_agent=execution.current_agent,
        resume_from=getattr(execution, "resume_from", None),
        progress=execution.progress,
        result=execution.result,
        error=execution.error,
        messages=execution.messages or [],
        output_revision=output_revision,
        agent_updates=agent_updates,
        created_at=execution.created_at,
        started_at=execution.started_at,
        completed_at=execution.completed_at,
    )


@router.get("/{project_id}/agents/executions/{execution_id}", response_model=WorkflowExecutionResponse, summary="Get workflow execution status")
def get_workflow_execution(
    project_id: str,
    execution_id: str,
    after_output_revision: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: str = Depends(get_current_user),
):
    execution = agent_service.get_project_execution(db, project_id, execution_id, current_user)
    return _execution_response(db, execution, current_user, after_output_revision)


@router.get("/{project_id}/agents/executions", response_model=WorkflowExecutionResponse, summary="Get latest workflow execution")
def get_latest_workflow_execution(
    project_id: str,
    after_output_revision: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: str = Depends(get_current_user),
):
    execution = agent_service.get_latest_project_execution(db, project_id, current_user)
    if not execution:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No workflow execution found.")
    return _execution_response(db, execution, current_user, after_output_revision)


@router.post("/{project_id}/agents/develop", response_model=AgentDevelopResponse, status_code=status.HTTP_200_OK, summary="Run Developer Agent")
def develop_project(project_id: str, db: Session = Depends(get_db), current_user: str = Depends(get_current_user)):
    """
    Triggers the Phase 3 Developer Agent execution using existing Planner and Architect outputs.
    """
    logger.info("[Phase3][Step 1] Developer endpoint entered (project_id=%s)", project_id)
    response = agent_service.run_project_development(db, project_id, current_user)
    logger.info(
        "[Phase3][Step 12] Endpoint response returned (project_id=%s, status=%s, file_count=%s)",
        response.project_id,
        response.status,
        response.file_count,
    )
    return response


@router.post("/{project_id}/agents/test", response_model=AgentTestingResponse, status_code=status.HTTP_200_OK, summary="Run Testing Agent & Execute Tests")
def test_project(project_id: str, db: Session = Depends(get_db), current_user: str = Depends(get_current_user)):
    """
    Triggers Phase 4 Testing Agent to generate test cases, write test files,
    and execute tests safely within the generated project workspace.
    """
    return agent_service.run_project_testing(db, project_id, current_user)


@router.post("/{project_id}/agents/debug", response_model=DebugResponse, status_code=status.HTTP_200_OK, summary="Debug Failed Test Run")
def debug_project(project_id: str, request: DebugRequest, db: Session = Depends(get_db), current_user: str = Depends(get_current_user)):
    """Analyze and safely repair a failed generated-project test run."""
    if request.project_id != project_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Request project_id does not match path.")
    return agent_service.run_project_debugging(db, project_id, request.test_run_id, current_user)


@router.get("/{project_id}/agents/runs", response_model=List[AgentRunResponse], summary="Get Agent Execution History")
def get_agent_runs(project_id: str, db: Session = Depends(get_db), current_user: str = Depends(get_current_user)):
    """
    Retrieve historical execution run logs for the project.
    """
    return agent_service.get_project_agent_runs(db, project_id, current_user)
