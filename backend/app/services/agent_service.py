import json
from datetime import datetime, timezone
import logging
from typing import List, Optional, Dict, Any
from concurrent.futures import ThreadPoolExecutor
from sqlalchemy.orm import Session
from fastapi import HTTPException, status
from app.models.project import Project
from app.models.agent_run import AgentRun
from app.models.project_file import ProjectFile
from app.models.test_run import TestRun
from app.models.test_result import TestResult
from app.models.debug_session import DebugSession
from app.models.workflow_execution import WorkflowExecution
from app.schemas.agent_run import AgentAnalysisResponse, AgentDevelopResponse
from app.schemas.agent_testing import AgentTestingResponse, TestRunSummary, TestResultItem
from app.agents.graph import build_agent_graph
from app.agents.state import AgentState
from app.agents.developer_agent import developer_node, has_valid_developer_output_state
from app.agents.testing_agent import testing_node
from app.services.test_runner import TestRunner
from app.services.project_file_service import (
    persist_generated_files,
    remove_stale_generated_files,
)
from app.services.rag_service import retrieve_project_context, safe_index_project
from app.services.project_generator import ProjectGenerator
from app.schemas.debugger import DebugResponse

logger = logging.getLogger(__name__)

_workflow_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="codecrew-workflow")
_WORKFLOW_NODES = {
    "planner",
    "architect",
    "developer",
    "reviewer",
    "documentation",
    "deployment",
    "testing",
    "test_runner",
    "debugger",
    "patch",
}
_WORKFLOW_PROGRESS = {
    "planner": 10,
    "architect": 20,
    "developer": 40,
    "reviewer": 50,
    "documentation": 60,
    "deployment": 70,
    "testing": 80,
    "test_runner": 90,
    "debugger": 95,
    "patch": 95,
    "completed": 100,
}
_STAGE_OUTPUT_FIELDS = {
    "planner": ("planning_result",),
    "architect": ("planning_result", "architecture_result"),
    "developer": ("developer_result", "generated_files"),
    "reviewer": ("review_summary", "review_findings", "quality_status", "reviewer_status"),
    "documentation": (
        "documentation_summary",
        "documentation_files",
        "documentation_status",
    ),
    "deployment": (
        "deployment_summary",
        "deployment_files",
        "deployment_env_vars",
        "deployment_missing_configuration",
        "deployment_instructions",
        "deployment_status",
        "deployment_errors",
    ),
    "testing": ("test_plan", "test_files", "testing_status", "testing_errors", "test_run_id"),
    "test_runner": (
        "test_results",
        "results",
        "failed_tests",
        "test_run_id",
        "pre_execution",
        "debuggable",
        "stdout",
        "stderr",
        "status",
        "exit_code",
        "duration_seconds",
        "error",
    ),
    "debugger": ("debugger_result", "debug_history", "debugging_status"),
    "patch": ("generated_files", "applied_patches", "debugging_status", "last_error"),
}
_WORKFLOW_SEQUENCE = (
    "planner",
    "architect",
    "developer",
    "reviewer",
    "documentation",
    "deployment",
    "testing",
    "test_runner",
)
_RESUME_RESET_FIELDS = {
    "planner": {"planning_result": None},
    "architect": {"architecture_result": None},
    "developer": {
        "developer_result": None,
        "generated_files": [],
        "generation_status": None,
        "generation_errors": [],
        "workspace_path": None,
    },
    "reviewer": {
        "review_summary": None,
        "review_findings": [],
        "quality_status": None,
        "reviewer_status": None,
        "reviewer_status": None,
    },
    "documentation": {
        "documentation_summary": None,
        "documentation_files": [],
        "documentation_status": None,
    },
    "deployment": {
        "deployment_summary": None,
        "deployment_files": [],
        "deployment_env_vars": [],
        "deployment_missing_configuration": [],
        "deployment_instructions": [],
        "deployment_status": None,
        "deployment_errors": [],
    },
    "testing": {
        "test_plan": None,
        "test_files": [],
        "testing_status": None,
        "testing_errors": [],
    },
    "test_runner": {
        "test_results": None,
        "failed_tests": [],
        "pre_execution": None,
        "debuggable": None,
        "stdout": None,
        "stderr": None,
        "status": None,
        "exit_code": None,
        "duration_seconds": None,
        "error": None,
        "debugger_result": None,
        "debug_history": [],
        "applied_patches": [],
        "debugging_status": None,
        "last_error": None,
    },
}


def _latest_graph_run(
    db: Session,
    project_id: str,
    workflow_execution_id: Optional[str] = None,
) -> Optional[AgentRun]:
    runs = (
        db.query(AgentRun)
        .filter(AgentRun.project_id == project_id, AgentRun.agent_name == "phase2_graph")
        .order_by(AgentRun.started_at.desc())
        .all()
    )
    if workflow_execution_id is None:
        return runs[0] if runs else None

    for run in runs:
        output = run.output if isinstance(run.output, dict) else {}
        if output.get("workflow_execution_id") == workflow_execution_id:
            return run

    # Older checkpoints predate execution correlation; retain their existing resume path.
    if any(
        isinstance(run.output, dict) and run.output.get("workflow_execution_id")
        for run in runs
    ):
        return None
    for run in runs:
        output = run.output if isinstance(run.output, dict) else {}
        if not output.get("workflow_execution_id"):
            return run
    return None


def _previous_execution_id(
    db: Session,
    project_id: str,
    current_execution_id: Optional[str],
) -> Optional[str]:
    if not current_execution_id:
        return None
    current = (
        db.query(WorkflowExecution)
        .filter(
            WorkflowExecution.id == current_execution_id,
            WorkflowExecution.project_id == project_id,
        )
        .first()
    )
    if not current:
        return None
    previous = (
        db.query(WorkflowExecution)
        .filter(
            WorkflowExecution.project_id == project_id,
            WorkflowExecution.id != current_execution_id,
            WorkflowExecution.status.in_(["failed", "interrupted"]),
            WorkflowExecution.created_at < current.created_at,
        )
        .order_by(WorkflowExecution.created_at.desc())
        .first()
    )
    return previous.id if previous else None


def _reset_state_for_resume(state: Dict[str, Any], resume_from: str) -> None:
    resume_from = _normalize_workflow_resume_node(resume_from)
    if resume_from not in _WORKFLOW_SEQUENCE:
        raise ValueError(f"Invalid workflow resume node: {resume_from}")
    start_index = _WORKFLOW_SEQUENCE.index(resume_from)
    for stage in _WORKFLOW_SEQUENCE[start_index:]:
        for field, empty_value in _RESUME_RESET_FIELDS[stage].items():
            state[field] = empty_value.copy() if isinstance(empty_value, list) else empty_value
    state["current_agent"] = resume_from
    state["persisted_stage"] = None
    state["agent_status"] = "running"
    state["errors"] = []


def _normalize_workflow_resume_node(resume_from: Optional[str]) -> Optional[str]:
    if resume_from in {"debugger", "patch"}:
        return "test_runner"
    return resume_from


def _workflow_checkpoint(run: Optional[AgentRun]) -> Optional[dict]:
    output = run.output if run and isinstance(run.output, dict) else {}
    checkpoint = output.get("workflow_checkpoint")
    return checkpoint if isinstance(checkpoint, dict) else None


def _developer_file_snapshot(state: Dict[str, Any]) -> Dict[str, str]:
    snapshots = {}
    developer_result = state.get("developer_result")
    developer_files = developer_result.get("files", []) if isinstance(developer_result, dict) else []
    for file_data in developer_files:
        if isinstance(file_data, dict):
            path = file_data.get("path")
            content = file_data.get("content")
            if isinstance(path, str) and isinstance(content, str):
                snapshots[path] = content

    for file_data in state.get("generated_files", []):
        if isinstance(file_data, dict):
            path = file_data.get("path")
            content = file_data.get("content")
            if isinstance(path, str) and isinstance(content, str):
                snapshots[path] = content
    return snapshots


def _next_workflow_node(state: Dict[str, Any]) -> Optional[str]:
    current = state.get("current_agent")
    if state.get("agent_status") == "failed" or state.get("errors"):
        return None

    next_nodes = {
        "planner": "architect",
        "architect": "developer",
        "developer": "reviewer",
        "reviewer": "documentation",
        "documentation": "deployment",
        "deployment": "testing",
        "testing": "test_runner",
    }
    if current in next_nodes:
        if current == "developer" and not has_valid_developer_output_state(state):
            return None
        return next_nodes[current]
    return None


def _test_results_are_successful(summary: Dict[str, Any]) -> bool:
    try:
        total = int(summary.get("total", 0))
        passed = int(summary.get("passed", 0))
        failed = int(summary.get("failed", 0))
        errors = int(summary.get("errors", 0))
        skipped = int(summary.get("skipped", 0))
    except (TypeError, ValueError):
        return False
    return (
        total > 0
        and passed > 0
        and failed == 0
        and errors == 0
        and skipped >= 0
        and passed + skipped == total
    )


def _is_successful_workflow_state(state: Dict[str, Any]) -> bool:
    summary = state.get("test_results") or {}
    return (
        state.get("current_agent") == "test_runner"
        and state.get("agent_status") == "completed"
        and not state.get("errors")
        and bool(state.get("planning_result"))
        and bool(state.get("architecture_result"))
        and has_valid_developer_output_state(state)
        and str(state.get("quality_status") or "").strip().lower() in {"passed", "monitor_only"}
        and state.get("documentation_status") == "completed"
        and state.get("deployment_status") == "completed"
        and state.get("testing_status") == "completed"
        and bool(state.get("test_files"))
        and not state.get("failed_tests")
        and _test_results_are_successful(summary)
    )


def _has_persisted_successful_workflow(
    db: Session,
    project_id: str,
    execution_id: str,
) -> bool:
    run = _latest_graph_run(db, project_id, execution_id)
    if not run or run.status != "completed" or not isinstance(run.output, dict):
        return False
    if run.output.get("workflow_execution_id") != execution_id:
        return False
    checkpoint = run.output.get("workflow_checkpoint")
    if not isinstance(checkpoint, dict) or not _is_successful_workflow_state(checkpoint):
        return False
    test_run_id = checkpoint.get("test_run_id")
    if not isinstance(test_run_id, str) or not test_run_id:
        return False
    test_run = (
        db.query(TestRun)
        .filter(TestRun.id == test_run_id, TestRun.project_id == project_id)
        .first()
    )
    summary = checkpoint.get("test_results") or {}
    if not test_run:
        logger.error(
            "Workflow completion has no persisted TestRun for project_id=%s execution_id=%s",
            project_id,
            execution_id,
        )
        return False
    valid_test_run = bool(
        test_run
        and test_run.status in {"completed", "passed"}
        and test_run.completed_at
        and test_run.exit_code == 0
        and test_run.total_tests == summary.get("total")
        and test_run.passed_tests == summary.get("passed")
        and test_run.failed_tests == summary.get("failed")
        and test_run.error_tests == summary.get("errors")
        and test_run.skipped_tests == summary.get("skipped", 0)
    )
    if not valid_test_run:
        logger.error(
            "Workflow completion has an unsuccessful persisted TestRun for project_id=%s "
            "execution_id=%s (status=%s, exit_code=%s, persisted_counts=%s, checkpoint_counts=%s)",
            project_id,
            execution_id,
            test_run.status,
            test_run.exit_code,
            (
                test_run.total_tests,
                test_run.passed_tests,
                test_run.failed_tests,
                test_run.error_tests,
                test_run.skipped_tests,
            ),
            (
                summary.get("total"),
                summary.get("passed"),
                summary.get("failed"),
                summary.get("errors"),
                summary.get("skipped", 0),
            ),
        )
    return valid_test_run


def _persist_agent_stage_run(
    db: Session,
    project_id: str,
    stage: str,
    state: Dict[str, Any],
    workflow_execution_id: Optional[str] = None,
    workflow_step: Optional[int] = None,
) -> None:
    if stage not in _WORKFLOW_NODES:
        return
    if stage == "reviewer":
        return
    if state.get("current_agent") != stage and state.get("persisted_stage") != stage:
        return

    agent_name = f"phase_{stage}"
    stage_runs = (
        db.query(AgentRun)
        .filter(AgentRun.project_id == project_id, AgentRun.agent_name == agent_name)
        .order_by(AgentRun.started_at.desc())
        .all()
    )
    run = None
    if workflow_execution_id:
        run = next(
            (
                candidate
                for candidate in stage_runs
                if isinstance(candidate.output, dict)
                and candidate.output.get("workflow_execution_id") == workflow_execution_id
            ),
            None,
        )
    elif stage_runs:
        run = stage_runs[0]
    if run is None or run.status != "running":
        run = AgentRun(
            project_id=project_id,
            agent_name=agent_name,
            status="running",
            started_at=datetime.now(timezone.utc),
        )
        db.add(run)
        db.flush()

    invalid_developer_output = (
        stage == "developer"
        and state.get("agent_status") == "completed"
        and not has_valid_developer_output_state(state)
    )
    stage_failed = (
        state.get("agent_status") == "failed"
        or bool(state.get("errors"))
        or invalid_developer_output
        or (stage == "testing" and state.get("testing_status") == "failed")
        or (stage == "debugger" and state.get("debugging_status") in {"failed", "no_fix"})
        or (stage == "patch" and state.get("debugging_status") == "failed")
    )
    if stage_failed:
        run.status = "failed"
        run.completed_at = datetime.now(timezone.utc)
        run.error = (
            "; ".join(state.get("errors", []))
            or (
                "Developer Agent Error: Valid DeveloperOutput and generated code are required."
                if invalid_developer_output
                else state.get("last_error")
            )
        )
    elif state.get("agent_status") == "completed" or stage in {"test_runner", "patch"}:
        run.status = "completed"
        run.completed_at = datetime.now(timezone.utc)
        run.error = None

    stage_output = {
        "project_id": project_id,
        "stage": stage,
        "current_agent": state.get("current_agent"),
        "agent_status": state.get("agent_status"),
        "workflow_execution_id": workflow_execution_id,
        "planner": state.get("planning_result"),
        "architect": state.get("architecture_result"),
        "errors": state.get("errors", []),
        "agent_messages": state.get("agent_messages", []),
    }
    stage_output.update({
        field: state.get(field)
        for field in _STAGE_OUTPUT_FIELDS[stage]
    })
    if workflow_step is not None:
        stage_output["workflow_step"] = workflow_step
    run.output = stage_output


def submit_project_analysis(db: Session, project_id: str, owner_id: Optional[str] = None, retry: bool = False) -> WorkflowExecution:
    project = db.query(Project).filter(Project.id == project_id)
    if owner_id is not None:
        project = project.filter(Project.owner_id == owner_id)
    project = project.first()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Project with ID '{project_id}' not found.")
    if not project.requirement or not project.requirement.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Project requirement cannot be empty for AI analysis.")

    active = (
        db.query(WorkflowExecution)
        .filter(
            WorkflowExecution.project_id == project_id,
            WorkflowExecution.status.in_(["queued", "running"]),
        )
        .order_by(WorkflowExecution.created_at.desc())
        .first()
    )
    if active:
        return active

    latest = get_latest_project_execution(db, project_id, owner_id)
    if latest and latest.status == "completed":
        return latest
    if project.status == "completed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This project is already completed and cannot be started again.",
        )

    resume_from = None
    if retry:
        if latest and latest.status in {"failed", "interrupted"}:
            latest_text = latest.error or ""
            latest_result = latest.result if isinstance(latest.result, dict) else {}
            latest_text = f"{latest_text} {latest_result.get('error') or ''}"
            checkpoint = _workflow_checkpoint(
                _latest_graph_run(db, project_id, latest.id)
            )
            if latest.current_agent in _WORKFLOW_NODES and checkpoint is not None:
                resume_from = latest.current_agent
                if latest.current_agent == "developer":
                    if has_valid_developer_output_state(checkpoint):
                        resume_from = "reviewer"
                elif latest.current_agent not in {"planner", "architect"}:
                    if not has_valid_developer_output_state(checkpoint):
                        resume_from = "developer"
            elif "Architect Agent" in latest_text:
                resume_from = "architect"
            elif "Developer Agent" in latest_text:
                resume_from = "developer"
            resume_from = _normalize_workflow_resume_node(resume_from)

    execution = WorkflowExecution(
        project_id=project_id,
        owner_id=owner_id,
        status="queued",
        current_agent=resume_from or "planner",
        resume_from=resume_from,
        progress=_WORKFLOW_PROGRESS.get(resume_from or "", 0),
        messages=(
            [f"[System]: Workflow retry queued. Resuming at the {resume_from} checkpoint."]
            if resume_from
            else ["[System]: Workflow queued. Waiting for backend worker..."]
        ),
    )
    db.add(execution)
    project.status = "queued"
    db.commit()
    db.refresh(execution)
    _workflow_executor.submit(_execute_project_analysis, execution.id)
    return execution


def get_project_execution(db: Session, project_id: str, execution_id: str, owner_id: Optional[str] = None) -> WorkflowExecution:
    query = db.query(WorkflowExecution).filter(
        WorkflowExecution.id == execution_id,
        WorkflowExecution.project_id == project_id,
    )
    if owner_id is not None:
        query = query.filter(WorkflowExecution.owner_id == owner_id)
    execution = query.first()
    if not execution:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow execution not found.")
    return execution


def _resumed_execution_agent_updates(
    db: Session,
    project_id: str,
    workflow_execution_id: str,
    owner_id: Optional[str],
) -> List[dict]:
    execution_query = db.query(WorkflowExecution).filter(
        WorkflowExecution.id == workflow_execution_id,
        WorkflowExecution.project_id == project_id,
    )
    if owner_id is not None:
        execution_query = execution_query.filter(WorkflowExecution.owner_id == owner_id)
    execution = execution_query.first()
    if not execution or execution.resume_from not in _WORKFLOW_SEQUENCE:
        return []

    previous_execution_id = _previous_execution_id(
        db,
        project_id,
        workflow_execution_id,
    )
    if not previous_execution_id:
        return []
    previous_run = _latest_graph_run(db, project_id, previous_execution_id)
    checkpoint = _workflow_checkpoint(previous_run)
    if not checkpoint or checkpoint.get("project_id") != project_id:
        return []

    inherited_updates = []
    resume_index = _WORKFLOW_SEQUENCE.index(execution.resume_from)
    for stage in _WORKFLOW_SEQUENCE[:resume_index]:
        if stage == "reviewer":
            continue
        if stage == "developer" and not has_valid_developer_output_state(checkpoint):
            continue
        output = {
            field: checkpoint[field]
            for field in _STAGE_OUTPUT_FIELDS[stage]
            if field in checkpoint
            and checkpoint[field] is not None
            and checkpoint[field] != ""
            and checkpoint[field] != []
            and checkpoint[field] != {}
        }
        if not output:
            continue

        stage_status = "completed"
        if stage == "test_runner" and checkpoint.get("status") in {"failed", "completed"}:
            stage_status = checkpoint["status"]
        elif stage == "debugger" and checkpoint.get("debugging_status") in {"failed", "no_fix"}:
            stage_status = "failed"
        elif stage == "patch" and checkpoint.get("debugging_status") == "failed":
            stage_status = "failed"
        inherited_updates.append({
            "project_id": project_id,
            "execution_id": workflow_execution_id,
            "source_execution_id": previous_execution_id,
            "inherited": True,
            "agent_name": f"phase_{stage}",
            "status": stage_status,
            "error": checkpoint.get("last_error") if stage_status == "failed" else None,
            "output": output,
        })
    return inherited_updates


def get_execution_agent_updates(
    db: Session,
    project_id: str,
    workflow_execution_id: str,
    after_revision: int = 0,
    owner_id: Optional[str] = None,
) -> tuple[int, List[dict]]:
    """Return persisted graph-step outputs for one execution after a client revision."""
    updates = _resumed_execution_agent_updates(
        db,
        project_id,
        workflow_execution_id,
        owner_id,
    )
    query = db.query(AgentRun).filter(
        AgentRun.project_id == project_id,
        AgentRun.agent_name.in_([f"phase_{stage}" for stage in _WORKFLOW_NODES]),
    )
    if owner_id is not None:
        query = query.join(Project, Project.id == AgentRun.project_id).filter(
            Project.owner_id == owner_id
        )

    runs = []
    for run in query.all():
        output = run.output if isinstance(run.output, dict) else {}
        if output.get("workflow_execution_id") == workflow_execution_id:
            runs.append(run)

    if all(
        isinstance(run.output, dict)
        and isinstance(run.output.get("workflow_step"), int)
        for run in runs
    ):
        runs.sort(key=lambda run: (run.output["workflow_step"], run.id))
    else:
        runs.sort(key=lambda run: (run.started_at, run.id))

    for run in runs:
        output = run.output if isinstance(run.output, dict) else {}
        updates.append({
            "project_id": project_id,
            "execution_id": workflow_execution_id,
            "agent_name": run.agent_name,
            "status": run.status,
            "error": run.error,
            "output": output,
        })

    output_revision = len(updates)
    for revision, update in enumerate(updates, start=1):
        update["revision"] = revision
    return output_revision, updates[after_revision:]


def get_latest_project_execution(db: Session, project_id: str, owner_id: Optional[str] = None) -> Optional[WorkflowExecution]:
    query = db.query(WorkflowExecution).filter(WorkflowExecution.project_id == project_id)
    if owner_id is not None:
        query = query.filter(WorkflowExecution.owner_id == owner_id)
    return query.order_by(WorkflowExecution.created_at.desc()).first()


def _execute_project_analysis(execution_id: str) -> None:
    from app.database.session import SessionLocal

    db = SessionLocal()
    execution = db.query(WorkflowExecution).filter(WorkflowExecution.id == execution_id).first()
    if not execution:
        db.close()
        return
    try:
        execution.status = "running"
        execution.started_at = datetime.now(timezone.utc)
        starting_agent = _normalize_workflow_resume_node(execution.resume_from)
        if starting_agent not in _WORKFLOW_NODES:
            starting_agent = "planner"
        execution.resume_from = starting_agent if execution.resume_from else None
        execution.progress = _WORKFLOW_PROGRESS.get(starting_agent, 10)
        execution.current_agent = starting_agent
        execution.messages = (
            [f"[System]: Resuming workflow from the persisted {starting_agent} checkpoint."]
            if execution.resume_from
            else ["[System]: Planning agent is analyzing the requirement."]
        )
        project = db.query(Project).filter(Project.id == execution.project_id).first()
        if project:
            project.status = "developing" if starting_agent not in {"planner", "architect"} else "planning"
        db.commit()

        response = run_project_analysis(
            db,
            execution.project_id,
            execution.owner_id,
            resume_from=starting_agent if starting_agent != "planner" else None,
            workflow_execution_id=execution.id,
        )
        persisted_success = (
            response.status == "completed"
            and _has_persisted_successful_workflow(db, execution.project_id, execution.id)
        )
        terminal_status = "completed" if persisted_success else "failed"
        terminal_error = response.error
        result = response.model_dump()
        messages = list(response.agent_messages or [])
        if response.status == "completed" and not persisted_success:
            terminal_error = (
                "Workflow did not persist a successful terminal test-run checkpoint."
            )
            result["status"] = "failed"
            result["error"] = terminal_error
            messages.append(f"[System]: {terminal_error}")
            logger.error(
                "Workflow response claimed success without a persisted final test-run checkpoint "
                "for project_id=%s execution_id=%s",
                execution.project_id,
                execution.id,
            )
        if project:
            project.status = terminal_status
        execution.result = result
        execution.status = terminal_status
        execution.progress = 100
        failed_run = _latest_graph_run(db, execution.project_id, execution.id)
        failed_output = failed_run.output if failed_run and isinstance(failed_run.output, dict) else {}
        execution.current_agent = (
            "completed"
            if terminal_status == "completed"
            else failed_output.get("failed_agent") or execution.current_agent or "planner"
        )
        execution.error = terminal_error
        execution.messages = messages or (
            ["[System]: Workflow completed successfully."]
            if terminal_status == "completed"
            else ["[System]: Workflow failed."]
        )
        execution.completed_at = datetime.now(timezone.utc)
        db.commit()
    except Exception as exc:
        logger.exception("Persistent workflow execution failed for %s", execution_id)
        db.rollback()
        execution = (
            db.query(WorkflowExecution)
            .filter(WorkflowExecution.id == execution_id)
            .first()
        )
        if not execution:
            return
        execution.status = "failed"
        execution.progress = 100
        execution.error = f"Workflow exception: {exc}"
        execution.messages = ["[System]: Workflow execution failed.", f"[Error]: {exc}"]
        execution.completed_at = datetime.now(timezone.utc)
        project = db.query(Project).filter(Project.id == execution.project_id).first()
        if project:
            project.status = "failed"
        db.commit()
    finally:
        db.close()


def mark_stale_workflow_executions(db: Session) -> int:
    """Mark executions interrupted by a backend restart; completed work is never changed."""
    executions = db.query(WorkflowExecution).filter(WorkflowExecution.status.in_(["queued", "running"])).all()
    count = 0
    now = datetime.now(timezone.utc)
    for execution in executions:
        execution.status = "interrupted"
        execution.error = "Backend restarted before this workflow completed."
        execution.messages = ["[System]: Execution interrupted by a backend restart.", "[System]: Retry this workflow safely."]
        execution.completed_at = now
        count += 1
        project = db.query(Project).filter(Project.id == execution.project_id).first()
        if project and project.status in {"queued", "planning", "developing", "running"}:
            project.status = "failed"
        stale_runs = db.query(AgentRun).filter(
            AgentRun.project_id == execution.project_id,
            AgentRun.status == "running",
        ).all()
        for run in stale_runs:
            run.status = "failed"
            run.completed_at = now
            run.error = "Backend restarted before workflow completion."
        stale_test_runs = db.query(TestRun).filter(
            TestRun.project_id == execution.project_id,
            TestRun.status == "running",
        ).all()
        for test_run in stale_test_runs:
            test_run.status = "failed"
            test_run.completed_at = now
            test_run.error = "Backend restarted before workflow completion."
    if count:
        db.commit()
    return count


def run_project_analysis(db, project_id, owner_id=None, resume_from=None, workflow_execution_id=None):
    """
    Service function executing the Phase 2 multi-agent analysis workflow.
    Loads project specs, runs LangGraph (Planner Agent -> Architect Agent),
    persists run results to database, and handles exceptions cleanly.
    """
    resume_from = _normalize_workflow_resume_node(resume_from)
    # 1. Fetch Project
    query = db.query(Project).filter(Project.id == project_id)
    if owner_id is not None:
        query = query.filter(Project.owner_id == owner_id)
    project = query.first()
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project with ID '{project_id}' not found."
        )

    if not project.requirement or not project.requirement.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Project requirement cannot be empty for AI analysis."
        )
    checkpoint_state = None
    planner_checkpoint = None
    architecture_checkpoint = None
    previous_output = {}
    if resume_from and resume_from != "planner":
        source_execution_id = _previous_execution_id(
            db,
            project_id,
            workflow_execution_id,
        )
        previous_run = _latest_graph_run(
            db,
            project_id,
            source_execution_id,
        ) if source_execution_id else _latest_graph_run(db, project_id)
        previous_output = (
            previous_run.output
            if previous_run and isinstance(previous_run.output, dict)
            else {}
        )
        saved_checkpoint = _workflow_checkpoint(previous_run)
        if saved_checkpoint and saved_checkpoint.get("project_id") == project_id:
            checkpoint_state = saved_checkpoint
        elif resume_from in {"architect", "developer"}:
            planner_checkpoint = previous_output.get("planner")
            architecture_checkpoint = previous_output.get("architect")
            if not planner_checkpoint:
                raise ValueError(f"Cannot resume {resume_from.title()}: saved Planner result is missing.")
            if resume_from == "developer" and not architecture_checkpoint:
                raise ValueError("Cannot resume Developer: saved Architect result is missing.")
        else:
            raise ValueError(
                f"Cannot resume {resume_from}: a persisted workflow checkpoint was not found."
            )
    if resume_from == "developer":
        stale_state = checkpoint_state or {
            "developer_result": previous_output.get("developer"),
            "generated_files": previous_output.get("generated_files", []),
        }
        if not has_valid_developer_output_state(stale_state):
            remove_stale_generated_files(
                db,
                project.id,
                _developer_file_snapshot(stale_state),
            )
    # 2. Create AgentRun entry
    agent_run = AgentRun(
        project_id=project.id,
        agent_name="phase2_graph",
        status="running",
        started_at=datetime.now(timezone.utc)
    )
    db.add(agent_run)
    project.status = "developing" if resume_from not in {None, "planner", "architect"} else "planning"
    test_run = TestRun(
        project_id=project.id,
        status="running",
        started_at=datetime.now(timezone.utc),
    )
    db.add(test_run)
    db.commit()
    db.refresh(agent_run)
    db.refresh(test_run)


    # 3. Construct Initial LangGraph State
    initial_state: AgentState = {
        "project_id": project.id,
        "project_name": project.name,
        "requirement": project.requirement,
        "technology_stack": project.technology_stack or "React, FastAPI, PostgreSQL",
        "rag_context": retrieve_project_context(db, project.id, project.requirement or project.name),
        "planning_result": planner_checkpoint,
        "architecture_result": architecture_checkpoint,
        "developer_result": None,
        "generated_files": [],
        "generation_status": None,
        "generation_errors": [],
        "workspace_path": None,
        "review_summary": None,
        "review_findings": [],
        "quality_status": None,
        "documentation_summary": None,
        "documentation_files": [],
        "documentation_status": None,
        "deployment_summary": None,
        "deployment_files": [],
        "deployment_env_vars": [],
        "deployment_missing_configuration": [],
        "deployment_instructions": [],
        "deployment_status": None,
        "deployment_errors": [],
        "test_plan": None,
        "test_files": [],
        "test_results": None,
        "test_run_id": test_run.id,
        "exit_code": None,
        "duration_seconds": None,
        "stdout": None,
        "stderr": None,
        "error": None,
        "timed_out": False,
        "pre_execution": None,
        "debuggable": None,
        "testing_status": None,
        "testing_errors": [],
        "failed_tests": [],
        "debugger_result": None,
        "debug_iteration": 0,
        "debug_history": [],
        "applied_patches": [],
        "debugging_status": None,
        "last_error": None,
        "persisted_stage": None,
        "current_agent": "start",
        "agent_status": "running",
        "agent_messages": [f"Initiated Phase 3 analysis workflow for project '{project.name}'."],
        "errors": []
    }
    if checkpoint_state:
        initial_state.update(checkpoint_state)
        initial_state.update({
            "project_id": project.id,
            "project_name": project.name,
            "requirement": project.requirement,
            "technology_stack": project.technology_stack or "React, FastAPI, PostgreSQL",
            "rag_context": retrieve_project_context(db, project.id, project.requirement or project.name),
            "test_run_id": test_run.id,
            "current_agent": resume_from,
            "agent_status": "running",
            "agent_messages": [
                *checkpoint_state.get("agent_messages", []),
                f"[System]: Resuming at the persisted {resume_from} checkpoint.",
            ],
            "errors": [],
            "generation_errors": [],
            "testing_errors": [],
            "deployment_errors": [],
        })
    if resume_from:
        _reset_state_for_resume(initial_state, resume_from)
        if not checkpoint_state:
            initial_state["agent_messages"] = [
                *initial_state.get("agent_messages", []),
                f"[System]: Resuming at the {resume_from} checkpoint.",
            ]

    # 4. Invoke LangGraph Execution Graph
    final_state: AgentState = initial_state
    current_graph_node = resume_from or "planner"
    try:
        def graph_test_runner(state: AgentState) -> Dict[str, Any]:
            runner_output = TestRunner.run_tests(project.id, test_plan=state.get("test_plan"))
            run_id = state.get("test_run_id")
            actual_run = db.query(TestRun).filter(TestRun.id == run_id, TestRun.project_id == project.id).first()
            if actual_run:
                summary = runner_output.get("summary", {})
                actual_run.status = runner_output.get("status", "failed")
                actual_run.completed_at = datetime.now(timezone.utc)
                actual_run.total_tests = summary.get("total", 0)
                actual_run.passed_tests = summary.get("passed", 0)
                actual_run.failed_tests = summary.get("failed", 0)
                actual_run.error_tests = summary.get("errors", 0)
                actual_run.skipped_tests = summary.get("skipped", 0)
                actual_run.timed_out = runner_output.get("timed_out", False)
                actual_run.exit_code = runner_output.get("exit_code")
                actual_run.duration_seconds = runner_output.get("duration_seconds")
                actual_run.stdout = runner_output.get("stdout")
                actual_run.stderr = runner_output.get("stderr")
                actual_run.error = runner_output.get("error")
                actual_run.test_plan = json.dumps(state.get("test_plan")) if state.get("test_plan") else None
                actual_run.test_files = json.dumps([file.get("path") for file in state.get("test_files", [])])
                db.query(TestResult).filter(TestResult.test_run_id == actual_run.id).delete()
                for item in runner_output.get("results", []):
                    db.add(TestResult(
                        test_run_id=actual_run.id,
                        test_id=item.get("test_id"),
                        test_name=item.get("test_name", "unknown"),
                        suite_name=item.get("suite_name"),
                        node_id=item.get("node_id"),
                        status=item.get("status", "error"),
                        duration_ms=item.get("duration_ms", 0),
                        error_message=item.get("error_message"),
                        expected_result=item.get("expected_result"),
                        output=item.get("output"),
                    ))
                for session in db.query(DebugSession).filter(DebugSession.test_run_id == actual_run.id).all():
                    session.test_result = json.dumps(summary)
                db.commit()
            return runner_output

        def persist_generated_artifacts(files: list) -> None:
            if not files:
                return
            workspace_files = ProjectGenerator.generate_project_files(project.id, files)
            persist_generated_files(db, project.id, workspace_files)

        graph = build_agent_graph(
            test_runner=graph_test_runner,
            start_at=resume_from or "planner",
        )
        workflow_step = 0
        for state_update in graph.stream(initial_state, stream_mode="values"):
            workflow_step += 1
            final_state = state_update
            current_graph_node = final_state.get("current_agent") or current_graph_node
            persisted_stage = final_state.get("persisted_stage") or current_graph_node
            _persist_agent_stage_run(
                db,
                project.id,
                persisted_stage,
                final_state,
                workflow_execution_id=workflow_execution_id,
                workflow_step=workflow_step,
            )
            if current_graph_node == "developer" and final_state.get("generated_files"):
                persist_generated_files(db, project.id, final_state["generated_files"])
            elif current_graph_node == "documentation":
                persist_generated_artifacts(final_state.get("documentation_files", []))
            elif current_graph_node == "deployment":
                persist_generated_artifacts(final_state.get("deployment_files", []))
            elif current_graph_node == "testing" and final_state.get("test_files"):
                persist_generated_files(db, project.id, final_state["test_files"])

            next_node = _next_workflow_node(final_state)
            checkpoint_output = {
                "workflow_execution_id": workflow_execution_id,
                "workflow_checkpoint": dict(final_state),
                "planner": final_state.get("planning_result"),
                "architect": final_state.get("architecture_result"),
                "developer": final_state.get("developer_result"),
                "generated_files": final_state.get("generated_files", []),
                "failed_agent": (
                    current_graph_node
                    if next_node is None and not _is_successful_workflow_state(final_state)
                    else None
                ),
            }
            agent_run.output = checkpoint_output
            db.commit()

            if workflow_execution_id:
                workflow_execution = (
                    db.query(WorkflowExecution)
                    .filter(WorkflowExecution.id == workflow_execution_id)
                    .first()
                )
                if workflow_execution:
                    workflow_execution.current_agent = (
                        next_node
                        or ("completed" if _is_successful_workflow_state(final_state) else current_graph_node)
                    )
                    workflow_execution.progress = _WORKFLOW_PROGRESS.get(
                        workflow_execution.current_agent,
                        workflow_execution.progress,
                    )
                    workflow_execution.messages = final_state.get("agent_messages", [])
                    db.commit()
            if next_node:
                current_graph_node = next_node

        planning_result = final_state.get("planning_result")
        architecture_result = final_state.get("architecture_result")
        developer_result = final_state.get("developer_result")
        generated_files = final_state.get("generated_files", [])
        review_summary = final_state.get("review_summary")
        review_findings = final_state.get("review_findings", [])
        quality_status = final_state.get("quality_status")
        documentation_summary = final_state.get("documentation_summary")
        documentation_files = final_state.get("documentation_files", [])
        documentation_status = final_state.get("documentation_status")
        deployment_summary = final_state.get("deployment_summary")
        deployment_files = final_state.get("deployment_files", [])
        deployment_env_vars = final_state.get("deployment_env_vars", [])
        deployment_missing_configuration = final_state.get("deployment_missing_configuration", [])
        deployment_instructions = final_state.get("deployment_instructions", [])
        deployment_status = final_state.get("deployment_status")
        errors = final_state.get("errors", [])
        messages = final_state.get("agent_messages", [])

        test_summary = final_state.get("test_results") or {}
        tests_failed = (
            final_state.get("testing_status") != "completed"
            or bool(final_state.get("failed_tests"))
            or test_summary.get("failed", 0) > 0
            or test_summary.get("errors", 0) > 0
            or not _test_results_are_successful(test_summary)
        )
        if not _is_successful_workflow_state(final_state):
            error_msg = "; ".join(errors) if errors else "Agent workflow did not produce complete validated outputs."
            if tests_failed and not errors:
                error_msg = (
                    "Generated project tests did not produce a passing result after "
                    "the bounded self-correction workflow."
                )
            elif quality_status not in {"passed", "monitor_only"} and not errors:
                error_msg = "Reviewer Agent did not approve the generated project."
            elif documentation_status != "completed" and not errors:
                error_msg = "Documentation Agent did not complete successfully."
            elif deployment_status != "completed" and not errors:
                error_msg = "Deployment Agent did not complete successfully."
            logger.error(f"Agent analysis failed for project {project_id}: {error_msg}")
            if generated_files:
                persist_generated_files(db, project.id, generated_files)
            persist_generated_artifacts(documentation_files)
            persist_generated_artifacts(deployment_files)
            if final_state.get("test_files"):
                persist_generated_files(db, project.id, final_state["test_files"])
            test_run.status = "failed"
            test_run.completed_at = datetime.now(timezone.utc)
            test_run.total_tests = test_summary.get("total", 0)
            test_run.passed_tests = test_summary.get("passed", 0)
            test_run.failed_tests = test_summary.get("failed", 0)
            test_run.error_tests = test_summary.get("errors", 0)
            test_run.skipped_tests = test_summary.get("skipped", 0)
            test_run.timed_out = test_summary.get("timed_out", False)
            test_run.exit_code = final_state.get("exit_code")
            test_run.duration_seconds = final_state.get("duration_seconds", test_summary.get("duration_seconds"))
            test_run.stdout = final_state.get("stdout")
            test_run.stderr = final_state.get("stderr")
            test_run.error = final_state.get("error") or error_msg
            test_run.test_plan = json.dumps(final_state.get("test_plan")) if final_state.get("test_plan") else None
            test_run.test_files = json.dumps([file.get("path") for file in final_state.get("test_files", [])])

            agent_run.status = "failed"
            agent_run.completed_at = datetime.now(timezone.utc)
            agent_run.error = error_msg
            agent_run.output = {
                "workflow_execution_id": workflow_execution_id,
                "planner": planning_result,
                "architect": architecture_result,
                "developer": developer_result,
                "workflow_checkpoint": dict(final_state),
                "failed_agent": final_state.get("current_agent"),
                "generated_files": generated_files,
                "review_summary": review_summary,
                "review_findings": review_findings,
                "quality_status": quality_status,
                "documentation_summary": documentation_summary,
                "documentation_files": documentation_files,
                "documentation_status": documentation_status,
                "deployment_summary": deployment_summary,
                "deployment_files": deployment_files,
                "deployment_env_vars": deployment_env_vars,
                "deployment_missing_configuration": deployment_missing_configuration,
                "deployment_instructions": deployment_instructions,
                "deployment_status": deployment_status,
                "messages": messages
            }

            project.status = "failed"
            db.commit()

            return AgentAnalysisResponse(
                project_id=project.id,
                status="failed",
                planner=planning_result,
                architect=architecture_result,
                review_summary=review_summary,
                review_findings=review_findings,
                quality_status=quality_status,
                documentation_summary=documentation_summary,
                documentation_files=documentation_files,
                documentation_status=documentation_status,
                deployment_summary=deployment_summary,
                deployment_files=deployment_files,
                deployment_env_vars=deployment_env_vars,
                deployment_missing_configuration=deployment_missing_configuration,
                deployment_instructions=deployment_instructions,
                deployment_status=deployment_status,
                agent_messages=messages,
                error=error_msg
            )

        # 6. Handle Success State
        stored_files = persist_generated_files(db, project.id, generated_files)
        persist_generated_artifacts(documentation_files)
        persist_generated_artifacts(deployment_files)
        test_files = final_state.get("test_files", [])
        if test_files:
            persist_generated_files(db, project.id, test_files)
        test_summary = final_state.get("test_results") or {}
        test_run.status = "completed" if not final_state.get("failed_tests") and test_summary.get("errors", 0) == 0 else "failed"
        test_run.completed_at = datetime.now(timezone.utc)
        test_run.total_tests = test_summary.get("total", 0)
        test_run.passed_tests = test_summary.get("passed", 0)
        test_run.failed_tests = test_summary.get("failed", 0)
        test_run.error_tests = test_summary.get("errors", 0)
        test_run.skipped_tests = test_summary.get("skipped", 0)
        test_run.timed_out = test_summary.get("timed_out", False)
        test_run.exit_code = final_state.get("exit_code")
        test_run.duration_seconds = final_state.get("duration_seconds", test_summary.get("duration_seconds"))
        test_run.stdout = final_state.get("stdout")
        test_run.stderr = final_state.get("stderr")
        test_run.error = final_state.get("error")
        test_run.test_plan = json.dumps(final_state.get("test_plan")) if final_state.get("test_plan") else None
        test_run.test_files = json.dumps([file.get("path") for file in test_files])
        combined_output = {
            "workflow_execution_id": workflow_execution_id,
            "planner": planning_result,
            "architect": architecture_result,
            "developer": developer_result,
            "generated_files": [
                {
                    "id": file.id,
                    "project_id": file.project_id,
                    "path": file.path,
                    "file_type": file.file_type,
                    "language": file.language,
                    "purpose": file.purpose,
                    "content": file.content,
                }
                for file in stored_files
            ],
            "review_summary": review_summary,
            "review_findings": review_findings,
            "quality_status": quality_status,
            "documentation_summary": documentation_summary,
            "documentation_files": documentation_files,
            "documentation_status": documentation_status,
            "deployment_summary": deployment_summary,
            "deployment_files": deployment_files,
            "deployment_env_vars": deployment_env_vars,
            "deployment_missing_configuration": deployment_missing_configuration,
            "deployment_instructions": deployment_instructions,
            "deployment_status": deployment_status,
            "workflow_checkpoint": dict(final_state),
            "failed_agent": None,
        }

        agent_run.status = "completed"
        agent_run.completed_at = datetime.now(timezone.utc)
        agent_run.output = combined_output
        agent_run.error = None

        project.status = "completed"
        db.commit()

        logger.info(f"Agent analysis completed successfully for project {project_id}")

        return AgentAnalysisResponse(
            project_id=project.id,
            status="completed",
            planner=planning_result,
            architect=architecture_result,
            review_summary=review_summary,
            review_findings=review_findings,
            quality_status=quality_status,
            documentation_summary=documentation_summary,
            documentation_files=documentation_files,
            documentation_status=documentation_status,
            deployment_summary=deployment_summary,
            deployment_files=deployment_files,
            deployment_env_vars=deployment_env_vars,
            deployment_missing_configuration=deployment_missing_configuration,
            deployment_instructions=deployment_instructions,
            deployment_status=deployment_status,
            agent_messages=messages,
            error=None,
            generated_files=combined_output["generated_files"]
        )

    except Exception as e:
        logger.exception(f"Unexpected error executing agent graph for project {project_id}: {str(e)}")

        db.rollback()
        agent_run = db.query(AgentRun).filter(AgentRun.id == agent_run.id).first()
        test_run = db.query(TestRun).filter(TestRun.id == test_run.id).first()
        project = db.query(Project).filter(Project.id == project.id).first()
        if not agent_run or not test_run or not project:
            raise

        agent_run.status = "failed"
        agent_run.completed_at = datetime.now(timezone.utc)
        agent_run.error = f"Workflow exception: {str(e)}"
        agent_run.output = {
            "workflow_execution_id": workflow_execution_id,
            "workflow_checkpoint": dict(final_state),
            "failed_agent": current_graph_node,
        }
        test_run.status = "failed"
        test_run.completed_at = datetime.now(timezone.utc)
        test_run.error = f"Workflow exception: {str(e)}"
        project.status = "failed"
        db.commit()

        return AgentAnalysisResponse(
            project_id=project.id,
            status="failed",
            agent_messages=[
                "[System]: Workflow execution failed.",
            ],
            error="Workflow execution failed. Review the persisted agent run and test-run logs.",
        )


def get_project_agent_runs(db: Session, project_id: str, owner_id: Optional[str] = None) -> List[AgentRun]:
    """Retrieve history of agent execution runs for a project."""
    query = db.query(AgentRun).join(Project, Project.id == AgentRun.project_id).filter(AgentRun.project_id == project_id)
    if owner_id is not None:
        query = query.filter(Project.owner_id == owner_id)
    return query.order_by(AgentRun.started_at.desc()).all()


def _get_existing_planner_architect_output(db: Session, project_id: str) -> tuple[dict, dict]:
    """Fetch the latest completed run output that contains both planner and architect results."""
    runs = (
        db.query(AgentRun)
        .filter(AgentRun.project_id == project_id, AgentRun.status.in_(["completed", "failed"]))
        .order_by(AgentRun.completed_at.desc(), AgentRun.started_at.desc())
        .all()
    )

    for run in runs:
        output = run.output if isinstance(run.output, dict) else {}
        planner = output.get("planner") or output.get("planning_result")
        architect = output.get("architect") or output.get("architecture_result")
        if planner and architect:
            return planner, architect

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Planner and Architect outputs were not found. Run analysis first."
    )


def run_project_development(db: Session, project_id: str, owner_id: Optional[str] = None) -> AgentDevelopResponse:
    """
    Execute Phase 3 Developer Agent using existing Planner and Architect output.
    """
    query = db.query(Project).filter(Project.id == project_id)
    if owner_id is not None:
        query = query.filter(Project.owner_id == owner_id)
    project = query.first()
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project with ID '{project_id}' not found."
        )
    logger.info("[Phase3][Step 2] Project loaded (project_id=%s, project_name=%s)", project.id, project.name)

    if not project.name or project.name.strip().lower() == "string":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Project name is invalid. Update the project with a real name before running Developer Agent."
        )

    planning_result, architecture_result = _get_existing_planner_architect_output(db, project_id)
    logger.info("[Phase3][Step 3] Planner output loaded for project_id=%s", project_id)
    logger.info("[Phase3][Step 4] Architect output loaded for project_id=%s", project_id)

    agent_run = AgentRun(
        project_id=project.id,
        agent_name="phase3_developer",
        status="running",
        started_at=datetime.now(timezone.utc),
    )
    db.add(agent_run)
    project.status = "developing"
    db.commit()
    db.refresh(agent_run)

    initial_state: AgentState = {
        "project_id": project.id,
        "project_name": project.name,
        "requirement": project.requirement or "",
        "technology_stack": project.technology_stack or "React, FastAPI, PostgreSQL",
        "rag_context": retrieve_project_context(db, project.id, project.requirement or project.name),
        "planning_result": planning_result,
        "architecture_result": architecture_result,
        "developer_result": None,
        "generated_files": [],
        "generation_status": None,
        "generation_errors": [],
        "workspace_path": None,
        "review_summary": None,
        "review_findings": [],
        "quality_status": None,
        "documentation_summary": None,
        "documentation_files": [],
        "documentation_status": None,
        "current_agent": "architect",
        "agent_status": "running",
        "agent_messages": [f"Initiated Phase 3 developer workflow for project '{project.name}'."],
        "errors": [],
    }

    try:
        logger.info("[Phase3][Step 5] Developer Agent started for project_id=%s", project_id)
        final_state = developer_node(initial_state)
        developer_result = final_state.get("developer_result")
        generated_files = final_state.get("generated_files", [])
        messages = final_state.get("agent_messages", [])
        errors = final_state.get("errors", [])

        if errors or not developer_result or not generated_files:
            error_msg = "; ".join(errors) if errors else "Developer Agent did not generate files."
            agent_run.status = "failed"
            agent_run.completed_at = datetime.now(timezone.utc)
            agent_run.error = error_msg
            agent_run.output = {
                "planner": planning_result,
                "architect": architecture_result,
                "developer": developer_result,
                "generated_files": generated_files,
                "messages": messages,
            }
            project.status = "failed"
            db.commit()

            return AgentDevelopResponse(
                project_id=project.id,
                project_name=project.name,
                status="failed",
                generated_files=[],
                file_count=0,
                agent_messages=messages,
                error=error_msg,
            )

        for generated_file in generated_files:
            ProjectGenerator.resolve_workspace_path(project_id, generated_file.get("path", ""))

        stored_files = persist_generated_files(db, project.id, generated_files)
        logger.info("[Phase3][Step 11] Database save completed for project_id=%s (records=%s)", project_id, len(stored_files))
        file_metadata = [
            {
                "id": file.id,
                "project_id": file.project_id,
                "path": file.path,
                "file_type": file.file_type,
                "language": file.language,
                "purpose": file.purpose,
            }
            for file in stored_files
        ]

        agent_run.status = "completed"
        agent_run.completed_at = datetime.now(timezone.utc)
        agent_run.error = None
        agent_run.output = {
            "planner": planning_result,
            "architect": architecture_result,
            "developer": developer_result,
            "generated_files": file_metadata,
            "file_count": len(file_metadata),
            "messages": messages,
        }

        project.status = "completed"
        db.commit()

        return AgentDevelopResponse(
            project_id=project.id,
            project_name=project.name,
            status="completed",
            generated_files=file_metadata,
            file_count=len(file_metadata),
            agent_messages=messages,
            error=None,
        )

    except Exception as exc:
        logger.exception(f"Developer workflow failed for project {project_id}: {exc}")
        agent_run.status = "failed"
        agent_run.completed_at = datetime.now(timezone.utc)
        agent_run.error = f"Developer workflow exception: {exc}"
        project.status = "failed"
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Developer workflow execution failed: {exc}"
        )


def run_project_testing(db: Session, project_id: str, owner_id: Optional[str] = None) -> AgentTestingResponse:
    """
    Service executing the Phase 4 Testing Agent workflow.
    Loads project specs, generated files, planner & architect context,
    generates test cases, writes test files, executes tests in a safe test runner,
    persists real results to DB, and returns structured summary.
    """
    logger.info("[Phase4][Step 1] Testing endpoint entered (project_id=%s)", project_id)

    # 1. Verify project exists
    query = db.query(Project).filter(Project.id == project_id)
    if owner_id is not None:
        query = query.filter(Project.owner_id == owner_id)
    project = query.first()
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project with ID '{project_id}' not found."
        )
    logger.info("[Phase4][Step 2] Project loaded (project_id=%s, project_name=%s)", project.id, project.name)

    # 2. Verify generated files exist
    db_files = db.query(ProjectFile).filter(ProjectFile.project_id == project_id).all()
    workspace_root = ProjectGenerator.get_workspace_root(project_id)

    if not db_files and not workspace_root.exists():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Generated project files not found. Run Developer Agent first."
        )

    generated_files_data: List[Dict[str, Any]] = [
        {
            "path": f.path,
            "type": f.file_type,
            "language": f.language,
            "purpose": f.purpose,
            "content": f.content,
        }
        for f in db_files
    ]
    logger.info("[Phase4][Step 3] Generated files loaded for project_id=%s (file_count=%s)", project_id, len(generated_files_data))

    # 3. Load Planner and Architect output
    planning_result, architecture_result = _get_existing_planner_architect_output(db, project_id)
    logger.info("[Phase4][Step 4] Planner output loaded for project_id=%s", project_id)
    logger.info("[Phase4][Step 5] Architect output loaded for project_id=%s", project_id)

    # 4. Create AgentRun and TestRun entries
    agent_run = AgentRun(
        project_id=project.id,
        agent_name="phase4_testing",
        status="running",
        started_at=datetime.now(timezone.utc),
    )
    db.add(agent_run)

    test_run = TestRun(
        project_id=project.id,
        status="running",
        started_at=datetime.now(timezone.utc),
    )
    db.add(test_run)
    db.commit()
    db.refresh(agent_run)
    db.refresh(test_run)

    initial_state: AgentState = {
        "project_id": project.id,
        "project_name": project.name,
        "requirement": project.requirement or "",
        "technology_stack": project.technology_stack or "React, FastAPI, PostgreSQL",
        "rag_context": retrieve_project_context(db, project.id, project.requirement or project.name),
        "planning_result": planning_result,
        "architecture_result": architecture_result,
        "developer_result": None,
        "generated_files": generated_files_data,
        "generation_status": "completed",
        "generation_errors": [],
        "workspace_path": str(workspace_root),
        "review_summary": None,
        "review_findings": [],
        "quality_status": None,
        "documentation_summary": None,
        "documentation_files": [],
        "documentation_status": None,
        "test_plan": None,
        "test_files": [],
        "test_results": None,
        "test_run_id": test_run.id,
        "testing_status": "running",
        "testing_errors": [],
        "current_agent": "testing",
        "agent_status": "running",
        "agent_messages": [f"Initiated Phase 4 testing workflow for project '{project.name}'."],
        "errors": [],
    }

    try:
        # 5. Run Testing Agent
        logger.info("[Phase4][Step 6] Testing Agent started for project_id=%s", project_id)
        testing_state = testing_node(initial_state)

        test_plan = testing_state.get("test_plan")
        test_files = testing_state.get("test_files", [])
        messages = testing_state.get("agent_messages", [])
        testing_errors = testing_state.get("testing_errors", [])

        if testing_errors or not test_plan:
            err_msg = "; ".join(testing_errors) if testing_errors else "Testing Agent failed to generate test plan."
            logger.error("[Phase4] Testing plan generation failed: %s", err_msg)
            agent_run.status = "failed"
            agent_run.completed_at = datetime.now(timezone.utc)
            agent_run.error = err_msg

            test_run.status = "failed"
            test_run.completed_at = datetime.now(timezone.utc)
            test_run.error = err_msg
            db.commit()

            return AgentTestingResponse(
                project_id=project.id,
                project_name=project.name,
                status="failed",
                test_run_id=test_run.id,
                test_summary=TestRunSummary(errors=1),
                test_results=[],
                test_files=[],
                test_plan=test_plan,
                agent_messages=messages,
                error=err_msg,
            )

        logger.info(
            "[Phase4][Step 7] Test plan generated for project_id=%s (suites=%s)",
            project_id,
            len(test_plan.get("test_suites", [])),
        )
        logger.info(
            "[Phase4][Step 8] Test files generated for project_id=%s (files=%s)",
            project_id,
            len(test_files),
        )
        persist_generated_files(db, project.id, test_files)

        # 6. Execute tests using safe controlled test runner
        logger.info("[Phase4][Step 9] Test execution started for project_id=%s", project_id)
        runner_output = TestRunner.run_tests(project_id, test_plan=test_plan)
        logger.info(
            "[Phase4][Step 10] Test execution completed for project_id=%s (status=%s, passed=%s, failed=%s, errors=%s)",
            project_id,
            runner_output.get("status"),
            runner_output.get("summary", {}).get("passed", 0),
            runner_output.get("summary", {}).get("failed", 0),
            runner_output.get("summary", {}).get("errors", 0),
        )

        summary_dict = runner_output.get("summary", {})
        results_list = runner_output.get("results", [])

        # 7. Persist TestRun and TestResults to DB
        test_run.status = runner_output.get("status", "completed")
        test_run.completed_at = datetime.now(timezone.utc)
        test_run.total_tests = summary_dict.get("total", 0)
        test_run.passed_tests = summary_dict.get("passed", 0)
        test_run.failed_tests = summary_dict.get("failed", 0)
        test_run.error_tests = summary_dict.get("errors", 0)
        test_run.skipped_tests = summary_dict.get("skipped", 0)
        test_run.timed_out = runner_output.get("timed_out", False)
        test_run.exit_code = runner_output.get("exit_code")
        test_run.duration_seconds = runner_output.get("duration_seconds")
        test_run.stdout = runner_output.get("stdout")
        test_run.stderr = runner_output.get("stderr")
        test_run.test_plan = json.dumps(test_plan)
        test_run.test_files = json.dumps([f.get("path") for f in test_files])
        test_run.error = runner_output.get("error")

        # Save individual TestResult rows
        for res in results_list:
            tr = TestResult(
                test_run_id=test_run.id,
                test_id=res.get("test_id"),
                test_name=res.get("test_name", "unknown"),
                suite_name=res.get("suite_name"),
                node_id=res.get("node_id"),
                status=res.get("status", "passed"),
                duration_ms=res.get("duration_ms", 0.0),
                error_message=res.get("error_message"),
                expected_result=res.get("expected_result"),
                output=res.get("output"),
            )
            db.add(tr)

        agent_run.status = test_run.status
        agent_run.completed_at = datetime.now(timezone.utc)
        agent_run.output = {
            "test_run_id": test_run.id,
            "test_summary": summary_dict,
            "test_files": [f.get("path") for f in test_files],
            "messages": messages,
        }

        db.commit()
        db.refresh(test_run)
        logger.info("[Phase4][Step 11] Results saved for project_id=%s (run_id=%s)", project_id, test_run.id)

        response = AgentTestingResponse(
            project_id=project.id,
            project_name=project.name,
            status=test_run.status,
            test_run_id=test_run.id,
            test_summary=TestRunSummary(**summary_dict),
            test_results=[TestResultItem(**r) for r in results_list],
            test_files=[f.get("path") for f in test_files],
            test_plan=test_plan,
            agent_messages=messages,
            error=test_run.error,
        )
        logger.info(
            "[Phase4][Step 12] Endpoint response returned for project_id=%s (total=%s, passed=%s, failed=%s)",
            project_id,
            response.test_summary.total,
            response.test_summary.passed,
            response.test_summary.failed,
        )
        return response

    except Exception as exc:
        logger.exception(f"Testing workflow exception for project {project_id}: {exc}")
        agent_run.status = "failed"
        agent_run.completed_at = datetime.now(timezone.utc)
        agent_run.error = f"Testing workflow exception: {exc}"

        test_run.status = "failed"
        test_run.completed_at = datetime.now(timezone.utc)
        test_run.error = str(exc)
        db.commit()

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Testing workflow execution failed: {exc}"
        )


def run_project_debugging(db: Session, project_id: str, test_run_id: str, owner_id: Optional[str] = None) -> DebugResponse:
    """Keep the legacy endpoint explicit while disabling debugger execution."""
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="Debugger execution is not available.",
    )


def get_project_test_runs(db: Session, project_id: str) -> List[TestRun]:
    """Retrieve historical test runs for a project."""
    return (
        db.query(TestRun)
        .filter(TestRun.project_id == project_id)
        .order_by(TestRun.started_at.desc())
        .all()
    )


def get_test_run_by_id(db: Session, project_id: str, run_id: str) -> tuple[TestRun, List[TestResult]]:
    """Retrieve a specific test run and its associated test results."""
    test_run = (
        db.query(TestRun)
        .filter(TestRun.id == run_id, TestRun.project_id == project_id)
        .first()
    )
    if not test_run:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Test run '{run_id}' for project '{project_id}' not found."
        )

    results = (
        db.query(TestResult)
        .filter(TestResult.test_run_id == run_id)
        .all()
    )
    return test_run, results


def get_project_test_results(db: Session, project_id: str) -> List[TestResult]:
    """Retrieve test results from the latest test run for a project."""
    latest_run = (
        db.query(TestRun)
        .filter(TestRun.project_id == project_id)
        .order_by(TestRun.started_at.desc())
        .first()
    )
    if not latest_run:
        return []

    return (
        db.query(TestResult)
        .filter(TestResult.test_run_id == latest_run.id)
        .all()
    )
