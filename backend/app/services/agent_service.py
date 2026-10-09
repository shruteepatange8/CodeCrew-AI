import json
from datetime import datetime, timezone
import logging
from pathlib import Path
from typing import List, Optional, Dict, Any
from sqlalchemy.orm import Session
from fastapi import HTTPException, status
from app.models.project import Project
from app.models.agent_run import AgentRun
from app.models.project_file import ProjectFile
from app.models.test_run import TestRun
from app.models.test_result import TestResult
from app.models.debug_session import DebugSession
from app.schemas.agent_run import AgentAnalysisResponse, AgentDevelopResponse
from app.schemas.agent_testing import AgentTestingResponse, TestRunSummary, TestResultItem
from app.agents.graph import agent_graph
from app.agents.state import AgentState
from app.agents.developer_agent import developer_node
from app.agents.testing_agent import testing_node
from app.services.test_runner import TestRunner
from app.services.project_file_service import persist_generated_files
from app.services.project_generator import ProjectGenerator
from app.agents.debugger_agent import debugger_node, MAX_DEBUG_ITERATIONS
from app.services.debug_patch_service import DebugPatchError, DebugPatchService
from app.schemas.debugger import DebugResponse, DebuggerResult

logger = logging.getLogger(__name__)


def run_project_analysis(db: Session, project_id: str) -> AgentAnalysisResponse:
    """
    Service function executing the Phase 2 multi-agent analysis workflow.
    Loads project specs, runs LangGraph (Planner Agent -> Architect Agent),
    persists run results to database, and handles exceptions cleanly.
    """
    # 1. Fetch Project
    project = db.query(Project).filter(Project.id == project_id).first()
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

    # 2. Create AgentRun entry
    agent_run = AgentRun(
        project_id=project.id,
        agent_name="phase2_graph",
        status="running",
        started_at=datetime.now(timezone.utc)
    )
    db.add(agent_run)
    project.status = "planning"
    db.commit()
    db.refresh(agent_run)

    # 3. Construct Initial LangGraph State
    initial_state: AgentState = {
        "project_id": project.id,
        "project_name": project.name,
        "requirement": project.requirement,
        "technology_stack": project.technology_stack or "React, FastAPI, PostgreSQL",
        "planning_result": None,
        "architecture_result": None,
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
        "current_agent": "start",
        "agent_status": "running",
        "agent_messages": [f"Initiated Phase 3 analysis workflow for project '{project.name}'."],
        "errors": []
    }

    # 4. Invoke LangGraph Execution Graph
    try:
        final_state: AgentState = agent_graph.invoke(initial_state)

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
        errors = final_state.get("errors", [])
        messages = final_state.get("agent_messages", [])

        if errors or not planning_result or not architecture_result or not developer_result:
            error_msg = "; ".join(errors) if errors else "Agent workflow did not produce complete outputs."
            logger.error(f"Agent analysis failed for project {project_id}: {error_msg}")

            agent_run.status = "failed"
            agent_run.completed_at = datetime.now(timezone.utc)
            agent_run.error = error_msg
            agent_run.output = {
                "planner": planning_result,
                "architect": architecture_result,
                "developer": developer_result,
                "generated_files": generated_files,
                "review_summary": review_summary,
                "review_findings": review_findings,
                "quality_status": quality_status,
                "documentation_summary": documentation_summary,
                "documentation_files": documentation_files,
                "messages": messages
            }

            project.status = "failed"
            db.commit()

            return AgentAnalysisResponse(
                project_id=project.id,
                status="failed",
                planner=planning_result,
                architect=architecture_result,
                agent_messages=messages,
                error=error_msg
            )

        # 6. Handle Success State
        stored_files = persist_generated_files(db, project.id, generated_files)
        combined_output = {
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
            agent_messages=messages,
            error=None,
            generated_files=combined_output["generated_files"]
        )

    except Exception as e:
        logger.exception(f"Unexpected error executing agent graph for project {project_id}: {str(e)}")

        agent_run.status = "failed"
        agent_run.completed_at = datetime.now(timezone.utc)
        agent_run.error = f"Workflow exception: {str(e)}"
        project.status = "failed"
        db.commit()

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Agent workflow execution failed: {str(e)}"
        )


def get_project_agent_runs(db: Session, project_id: str) -> List[AgentRun]:
    """Retrieve history of agent execution runs for a project."""
    return db.query(AgentRun).filter(AgentRun.project_id == project_id).order_by(AgentRun.started_at.desc()).all()


def _get_existing_planner_architect_output(db: Session, project_id: str) -> tuple[dict, dict]:
    """Fetch the latest completed run output that contains both planner and architect results."""
    runs = (
        db.query(AgentRun)
        .filter(AgentRun.project_id == project_id, AgentRun.status == "completed")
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


def run_project_development(db: Session, project_id: str) -> AgentDevelopResponse:
    """
    Execute Phase 3 Developer Agent using existing Planner and Architect output.
    """
    project = db.query(Project).filter(Project.id == project_id).first()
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


def run_project_testing(db: Session, project_id: str) -> AgentTestingResponse:
    """
    Service executing the Phase 4 Testing Agent workflow.
    Loads project specs, generated files, planner & architect context,
    generates test cases, writes test files, executes tests in a safe test runner,
    persists real results to DB, and returns structured summary.
    """
    logger.info("[Phase4][Step 1] Testing endpoint entered (project_id=%s)", project_id)

    # 1. Verify project exists
    project = db.query(Project).filter(Project.id == project_id).first()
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

        agent_run.status = "completed"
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


def run_project_debugging(db: Session, project_id: str, test_run_id: str) -> DebugResponse:
    """Analyze failed tests, safely patch generated source, and retest at most three times."""
    logger.info("[Phase5][Step 1] Debugger started (project_id=%s, test_run_id=%s)", project_id, test_run_id)
    project = db.query(Project).filter(Project.id == project_id).first()
    test_run = (
        db.query(TestRun)
        .filter(TestRun.id == test_run_id, TestRun.project_id == project_id)
        .first()
    )
    if not project or not test_run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project or test run not found.")

    history: List[dict] = []
    roots: List[str] = []
    affected: List[str] = []
    applied: List[str] = []
    current_run_id = test_run.id
    source_rows = db.query(ProjectFile).filter(ProjectFile.project_id == project_id).all()
    def is_test_path(path: str) -> bool:
        normalized = path.replace("\\", "/").strip("/")
        return normalized == "tests" or normalized.startswith("tests/") or "/tests/" in f"/{normalized}/"

    source_files = [
        {"path": row.path, "content": row.content, "language": row.language}
        for row in source_rows
        if not is_test_path(row.path)
    ]
    test_files = [
        {"path": row.path, "content": row.content, "language": row.language}
        for row in source_rows
        if is_test_path(row.path)
    ]
    test_plan = json.loads(test_run.test_plan) if test_run.test_plan else None

    for iteration in range(1, MAX_DEBUG_ITERATIONS + 1):
        failures = (
            db.query(TestResult)
            .filter(TestResult.test_run_id == current_run_id, TestResult.status.in_(["failed", "error"]))
            .all()
        )
        if not failures:
            return DebugResponse(
                project_id=project_id, test_run_id=current_run_id, status="debugging_completed",
                debug_iterations=iteration - 1, root_causes=roots, affected_files=affected,
                patches_applied=applied, final_test_status=test_run.status,
                remaining_failures=[], debug_history=history,
            )

        logger.info("[Phase5][Step 2] Failure classified (iteration=%s)", iteration)
        failed = [
            {
                "test_name": row.test_name,
                "node_id": row.node_id,
                "error_message": row.error_message,
                "output": row.output,
            }
            for row in failures
        ]
        state = {
            "failed_tests": failed,
            "generated_files": source_files,
            "test_files": test_files,
            "debug_iteration": iteration - 1,
            "agent_messages": [],
        }
        result_state = debugger_node(state)
        try:
            result = DebuggerResult.model_validate(result_state["debugger_result"]).model_dump()
        except ValueError as exc:
            history.append({"iteration": iteration, "failure_type": "unknown", "root_cause": "", "patch_status": "rejected", "retest_result": "not_run", "error": str(exc)})
            return DebugResponse(
                project_id=project_id, test_run_id=current_run_id,                 status="SELF_CORRECTION_EXHAUSTED",
                debug_iterations=iteration, root_causes=roots, affected_files=affected,
                patches_applied=applied, final_test_status=test_run.status,
                remaining_failures=[row.test_name for row in failures], debug_history=history, error="Invalid debugger response.",
            )
        roots.append(result.get("root_cause") or result.get("diagnosis", ""))
        affected.extend(result.get("affected_files", []))
        patches = DebuggerResult.model_validate(result).effective_patches()
        if not patches:
            db.add(DebugSession(
                project_id=project_id, test_run_id=current_run_id, iteration=iteration,
                failure_type=result.get("failure_type", "unknown"),
                root_cause=result.get("root_cause", ""),
                affected_files=json.dumps(result.get("affected_files", [])),
                patch_summary=json.dumps({
                    "diagnosis": result.get("diagnosis", ""),
                    "explanation": result.get("explanation", ""),
                    "proposed_changes": result.get("proposed_changes", []),
                    "patches": [],
                }), patch_status="rejected",
                test_result=json.dumps({"status": "not_run"}),
            ))
            db.commit()
            history.append({"iteration": iteration, "failure_type": result.get("failure_type"), "root_cause": result.get("root_cause"), "patch_status": "rejected", "retest_result": "not_run"})
            return DebugResponse(
                project_id=project_id, test_run_id=current_run_id, status="SELF_CORRECTION_EXHAUSTED",
                debug_iterations=iteration, root_causes=roots, affected_files=affected,
                patches_applied=applied, final_test_status=test_run.status,
                remaining_failures=[row.test_name for row in failures], debug_history=history,
                error=result.get("explanation") or "Debugger did not produce a safe patch.",
            )

        try:
            patch_names = DebugPatchService.apply_all(project_id, patches)
        except (DebugPatchError, ValueError) as exc:
            db.add(DebugSession(
                project_id=project_id, test_run_id=current_run_id, iteration=iteration,
                failure_type=result.get("failure_type", "unknown"),
                root_cause=result.get("root_cause", ""),
                affected_files=json.dumps(result.get("affected_files", [])),
                patch_summary=json.dumps({
                    "diagnosis": result.get("diagnosis", ""),
                    "explanation": result.get("explanation", ""),
                    "proposed_changes": result.get("proposed_changes", []),
                    "patches": [patch.model_dump() for patch in patches],
                }),
                patch_status="rejected", test_result=json.dumps({"status": "not_run", "error": str(exc)}),
            ))
            db.commit()
            history.append({"iteration": iteration, "failure_type": result.get("failure_type"), "root_cause": result.get("root_cause"), "patch_status": "rejected", "retest_result": "not_run", "error": str(exc)})
            return DebugResponse(
                project_id=project_id, test_run_id=current_run_id, status="SELF_CORRECTION_EXHAUSTED",
                debug_iterations=iteration, root_causes=roots, affected_files=affected,
                patches_applied=applied, final_test_status=test_run.status,
                remaining_failures=[row.test_name for row in failures], debug_history=history, error=str(exc),
            )

        logger.info("[Phase5][Step 8] Patch applied (iteration=%s, files=%s)", iteration, len(patch_names))
        applied.extend(patch_names)
        runner = TestRunner.run_tests(project_id, test_plan=test_plan)
        summary = runner.get("summary", {})
        test_run.status = runner.get("status", "failed")
        test_run.total_tests = summary.get("total", 0)
        test_run.passed_tests = summary.get("passed", 0)
        test_run.failed_tests = summary.get("failed", 0)
        test_run.error_tests = summary.get("errors", 0)
        test_run.skipped_tests = summary.get("skipped", 0)
        test_run.timed_out = runner.get("timed_out", False)
        test_run.error = runner.get("error")
        test_run.completed_at = datetime.now(timezone.utc)
        test_run.exit_code = runner.get("exit_code")
        test_run.duration_seconds = runner.get("duration_seconds")
        test_run.stdout = runner.get("stdout")
        test_run.stderr = runner.get("stderr")
        db.query(TestResult).filter(TestResult.test_run_id == current_run_id).delete()
        for item in runner.get("results", []):
            db.add(TestResult(test_run_id=current_run_id, **{
                "test_id": item.get("test_id"), "test_name": item.get("test_name", "unknown"),
                "suite_name": item.get("suite_name"), "node_id": item.get("node_id"),
                "status": item.get("status", "error"), "duration_ms": item.get("duration_ms", 0),
                "error_message": item.get("error_message"), "expected_result": item.get("expected_result"),
                "output": item.get("output"),
            }))
        db.add(DebugSession(
            project_id=project_id, test_run_id=current_run_id, iteration=iteration,
            failure_type=result.get("failure_type", "unknown"),
            root_cause=result.get("root_cause", ""),
            affected_files=json.dumps(result.get("affected_files", [])),
            patch_summary=json.dumps({
                "diagnosis": result.get("diagnosis", ""),
                "explanation": result.get("explanation", ""),
                "proposed_changes": result.get("proposed_changes", []),
                "patches": [patch.model_dump() for patch in patches],
            }), patch_status="applied",
            test_result=json.dumps(summary),
        ))
        db.commit()
        history.append({"iteration": iteration, "failure_type": result.get("failure_type"), "root_cause": result.get("root_cause"), "patch_status": "applied", "retest_result": runner.get("status")})
        if summary.get("failed", 0) == 0 and summary.get("errors", 0) == 0:
            return DebugResponse(
                project_id=project_id, test_run_id=current_run_id, status="debugging_completed",
                debug_iterations=iteration, root_causes=roots, affected_files=affected,
                patches_applied=applied, final_test_status=runner.get("status", "completed"),
                remaining_failures=[], debug_history=history,
            )

    return DebugResponse(
        project_id=project_id, test_run_id=current_run_id, status="SELF_CORRECTION_EXHAUSTED",
        debug_iterations=MAX_DEBUG_ITERATIONS, root_causes=roots, affected_files=affected,
        patches_applied=applied, final_test_status=test_run.status,
        remaining_failures=[row.test_name for row in db.query(TestResult).filter(TestResult.test_run_id == current_run_id, TestResult.status.in_(["failed", "error"])).all()],
        debug_history=history, error="Maximum debug iterations reached.",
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
