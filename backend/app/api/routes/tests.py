import json
from typing import List
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
import logging

from app.dependencies.auth import get_current_user
from app.database.session import get_db
from app.schemas.agent_testing import TestRunDetailResponse, TestResultItem
from app.services import agent_service
from app.models.project import Project

router = APIRouter(prefix="/projects", tags=["Tests"], dependencies=[Depends(get_current_user)])
logger = logging.getLogger(__name__)


@router.get("/{project_id}/tests/runs", response_model=List[TestRunDetailResponse], summary="Get Project Test Runs")
def get_project_test_runs(project_id: str, db: Session = Depends(get_db), current_user: str = Depends(get_current_user)):
    """
    Retrieve all historical test execution runs for a project.
    """
    if not db.query(Project).filter(Project.id == project_id, Project.owner_id == current_user).first():
        raise HTTPException(status_code=404, detail="Project not found.")
    runs = agent_service.get_project_test_runs(db, project_id)
    response_list = []
    for r in runs:
        test_plan_data = None
        test_files_data = None
        if r.test_plan:
            try:
                test_plan_data = json.loads(r.test_plan)
            except Exception:
                test_plan_data = r.test_plan
        if r.test_files:
            try:
                test_files_data = json.loads(r.test_files)
            except Exception:
                test_files_data = r.test_files

        response_list.append(
            TestRunDetailResponse(
                id=r.id,
                project_id=r.project_id,
                status=r.status,
                started_at=r.started_at,
                completed_at=r.completed_at,
                total_tests=r.total_tests,
                passed_tests=r.passed_tests,
                failed_tests=r.failed_tests,
                error_tests=r.error_tests,
                skipped_tests=r.skipped_tests,
                timed_out=r.timed_out,
                duration_seconds=r.duration_seconds,
                stdout=r.stdout,
                stderr=r.stderr,
                test_plan=test_plan_data,
                test_files=test_files_data,
                test_results=[],
                error=r.error,
            )
        )
    return response_list


@router.get("/{project_id}/tests/runs/{run_id}", response_model=TestRunDetailResponse, summary="Get Test Run Details")
def get_test_run_detail(project_id: str, run_id: str, db: Session = Depends(get_db), current_user: str = Depends(get_current_user)):
    """
    Retrieve detailed results and raw output for a specific test run.
    """
    if not db.query(Project).filter(Project.id == project_id, Project.owner_id == current_user).first():
        raise HTTPException(status_code=404, detail="Project not found.")
    test_run, results = agent_service.get_test_run_by_id(db, project_id, run_id)

    test_plan_data = None
    test_files_data = None
    if test_run.test_plan:
        try:
            test_plan_data = json.loads(test_run.test_plan)
        except Exception:
            test_plan_data = test_run.test_plan
    if test_run.test_files:
        try:
            test_files_data = json.loads(test_run.test_files)
        except Exception:
            test_files_data = test_run.test_files

    result_items = [
        TestResultItem(
            id=res.id,
            test_id=res.test_id,
            test_name=res.test_name,
            suite_name=res.suite_name,
            node_id=res.node_id,
            status=res.status,
            duration_ms=res.duration_ms,
            error_message=res.error_message,
            expected_result=res.expected_result,
            output=res.output,
        )
        for res in results
    ]

    return TestRunDetailResponse(
        id=test_run.id,
        project_id=test_run.project_id,
        status=test_run.status,
        started_at=test_run.started_at,
        completed_at=test_run.completed_at,
        total_tests=test_run.total_tests,
        passed_tests=test_run.passed_tests,
        failed_tests=test_run.failed_tests,
        error_tests=test_run.error_tests,
        skipped_tests=test_run.skipped_tests,
        timed_out=test_run.timed_out,
        duration_seconds=test_run.duration_seconds,
        stdout=test_run.stdout,
        stderr=test_run.stderr,
        test_plan=test_plan_data,
        test_files=test_files_data,
        test_results=result_items,
        error=test_run.error,
    )


@router.get("/{project_id}/tests/results", response_model=List[TestResultItem], summary="Get Latest Test Results")
def get_project_test_results(project_id: str, db: Session = Depends(get_db), current_user: str = Depends(get_current_user)):
    """
    Retrieve individual test case results from the latest test run for a project.
    """
    if not db.query(Project).filter(Project.id == project_id, Project.owner_id == current_user).first():
        raise HTTPException(status_code=404, detail="Project not found.")
    results = agent_service.get_project_test_results(db, project_id)
    return [
        TestResultItem(
            id=res.id,
            test_id=res.test_id,
            test_name=res.test_name,
            suite_name=res.suite_name,
            node_id=res.node_id,
            status=res.status,
            duration_ms=res.duration_ms,
            error_message=res.error_message,
            expected_result=res.expected_result,
            output=res.output,
        )
        for res in results
    ]
