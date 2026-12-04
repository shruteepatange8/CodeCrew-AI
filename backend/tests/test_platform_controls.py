import io
import os
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from app.agents.graph import debug_decision
from app.agents.developer_agent import developer_node
from app.agents.reviewer_agent import reviewer_node
from app.main import app
from app.services.project_file_service import persist_generated_files
from app.services.project_generator import ProjectGenerator
from app.database.session import SessionLocal


client = TestClient(app)


def test_reviewer_is_monitor_only_and_never_calls_llm(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "REVIEWER_MONITOR_ONLY", False)

    class UnexpectedLLM:
        def generate_structured(self, **_kwargs):
            raise AssertionError("Reviewer AI execution must not run")

    result = reviewer_node(
        {
            "project_id": "test",
            "project_name": "Test",
            "agent_messages": [],
            "errors": [],
        },
        llm_service=UnexpectedLLM(),
    )

    assert result["quality_status"] == "monitor_only"
    assert result["reviewer_status"] == "monitor_only"
    assert result["review_findings"] == []
    assert "review_summary" not in result


def test_self_correction_decision_is_disabled():
    state = {
        "test_run_id": "test-run",
        "failed_tests": [{"test_name": "failure"}],
        "test_results": {"failed": 1, "errors": 0, "total": 1},
        "debug_iteration": 0,
    }
    assert debug_decision(state) == "end"


def test_project_zip_downloads_are_isolated_and_safe():
    create = client.post("/api/projects", json={
        "name": "ZIP Isolation A",
        "description": "isolated",
        "requirement": "Build an isolated sample application.",
        "technology_stack": "Python",
    })
    assert create.status_code == 201
    project_id = create.json()["id"]

    db = SessionLocal()
    try:
        persist_generated_files(db, project_id, [
            {"path": "src/main.py", "content": "print('a')", "file_type": "source"},
            {"path": "README.md", "content": "# A docs", "file_type": "documentation"},
            {"path": ".env", "content": "SECRET=do-not-include", "file_type": "configuration"},
            {"path": "test_report_junit.xml", "content": "<testsuite/>", "file_type": "report"},
        ])
    finally:
        db.close()

    response = client.get(f"/api/projects/{project_id}/download/project")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/zip")
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = set(archive.namelist())
        assert "src/main.py" in names
        assert "README.md" in names
        assert ".env" not in names

    response = client.get(f"/api/projects/{project_id}/download/documentation")
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert "documentation/README.md" in set(archive.namelist())

    response = client.get(f"/api/projects/{project_id}/download/everything")
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = set(archive.namelist())
        assert "project/src/main.py" in names
        assert "documentation/README.md" in names
        assert "project_reports/test_report_junit.xml" in names
        assert not any("../" in name or name.startswith("/") for name in names)


def test_empty_documentation_zip_has_clear_error():
    create = client.post("/api/projects", json={
        "name": "No Docs",
        "description": "isolated",
        "requirement": "Build an application without documentation.",
        "technology_stack": "Python",
    })
    assert create.status_code == 201
    project_id = create.json()["id"]
    response = client.get(f"/api/projects/{project_id}/download/documentation")
    assert response.status_code == 404
    assert "Documentation is not yet available" in response.json()["detail"]


def test_complete_project_zip_extracts_and_builds_generated_react_project():
    create = client.post("/api/projects", json={
        "name": "Generated ZIP Build",
        "description": "ZIP extraction/build regression fixture",
        "requirement": "Build a small full-stack health-check application.",
        "technology_stack": "React, Vite, FastAPI",
    })
    assert create.status_code == 201
    project_id = create.json()["id"]
    generated_files = [
        {
            "path": "frontend/package.json",
            "type": "configuration",
            "language": "json",
            "purpose": "Frontend dependencies and build command",
            "content": (
                '{"name":"generated-health-check","version":"1.0.0","type":"module",'
                '"scripts":{"build":"vite build"},'
                '"dependencies":{"react":"^18.2.0","react-dom":"^18.2.0"},'
                '"devDependencies":{"vite":"^5.1.0"}}'
            ),
        },
        {
            "path": "frontend/index.html",
            "type": "source",
            "language": "html",
            "purpose": "Vite application entry",
            "content": (
                '<!doctype html><html><head><meta charset="UTF-8">'
                '<meta name="viewport" content="width=device-width, initial-scale=1.0">'
                '<title>Generated Health Check</title></head><body><div id="root"></div>'
                '<script type="module" src="/src/main.jsx"></script></body></html>'
            ),
        },
        {
            "path": "frontend/src/main.jsx",
            "type": "source",
            "language": "javascript",
            "purpose": "React entry point",
            "content": (
                'import React from "react";\n'
                'import { createRoot } from "react-dom/client";\n'
                'import App from "./App.jsx";\n'
                'import "./styles.css";\n'
                'createRoot(document.getElementById("root")).render(<App />);\n'
            ),
        },
        {
            "path": "frontend/src/App.jsx",
            "type": "source",
            "language": "javascript",
            "purpose": "Main application component",
            "content": (
                'import React from "react";\n'
                'import StatusCard from "./components/StatusCard.jsx";\n'
                'export default function App() {\n'
                '  return <main><h1>Service health</h1><StatusCard status="Operational" /></main>;\n'
                '}\n'
            ),
        },
        {
            "path": "frontend/src/components/StatusCard.jsx",
            "type": "source",
            "language": "javascript",
            "purpose": "Health status component",
            "content": (
                'import React from "react";\n'
                'export default function StatusCard({ status }) {\n'
                '  return <p className="status">{status}</p>;\n'
                '}\n'
            ),
        },
        {
            "path": "frontend/src/styles.css",
            "type": "source",
            "language": "css",
            "purpose": "Application styles",
            "content": "body { font-family: sans-serif; } .status { color: green; }\n",
        },
        {
            "path": "backend/main.py",
            "type": "source",
            "language": "python",
            "purpose": "FastAPI backend entry point",
            "content": "from fastapi import FastAPI\n\napp = FastAPI()\n",
        },
        {
            "path": "README.md",
            "type": "documentation",
            "language": "markdown",
            "purpose": "Project instructions",
            "content": "# Generated Health Check\n\nBuild the frontend with `npm run build`.\n",
        },
    ]

    workspace = ProjectGenerator.get_workspace_root(project_id)
    try:
        class FixtureLLM:
            def generate_structured(self, **_kwargs):
                return {
                    "project_summary": "A full-stack generated health-check application.",
                    "files": generated_files,
                }

        generated = developer_node(
            {
                "project_id": project_id,
                "project_name": "Generated ZIP Build",
                "requirement": "Build a small full-stack health-check application.",
                "technology_stack": "React, Vite, FastAPI",
                "planning_result": {"tasks": ["Render the health status"]},
                "architecture_result": {"components": ["React UI", "FastAPI backend"]},
                "agent_messages": [],
                "errors": [],
            },
            llm_service=FixtureLLM(),
        )
        assert generated["generation_status"] == "completed", generated["errors"]
        for file in generated_files:
            assert (
                workspace / file["path"]
            ).read_text(encoding="utf-8") == file["content"]
        db = SessionLocal()
        try:
            persist_generated_files(db, project_id, generated["generated_files"])
        finally:
            db.close()

        response = client.get(f"/api/projects/{project_id}/download/project")
        assert response.status_code == 200, response.text

        frontend_root = Path(__file__).resolve().parents[2] / "frontend"
        npm = shutil.which("npm")
        assert npm, "npm is required to build the extracted Vite fixture."
        with tempfile.TemporaryDirectory(
            prefix=".generated-zip-build-",
            dir=str(frontend_root),
        ) as temp_root:
            extracted_root = Path(temp_root) / "extracted"
            with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                archive.extractall(extracted_root)
                archive_names = set(archive.namelist())

            expected_paths = {
                "frontend/index.html",
                "frontend/package.json",
                "frontend/src/main.jsx",
                "frontend/src/App.jsx",
                "frontend/src/components/StatusCard.jsx",
                "frontend/src/styles.css",
                "backend/main.py",
            }
            assert expected_paths <= archive_names
            for path in expected_paths:
                assert (extracted_root / path).read_text(encoding="utf-8").strip()

            html = (extracted_root / "frontend/index.html").read_text(encoding="utf-8")
            assert 'src="/src/main.jsx"' in html
            assert (extracted_root / "frontend/src/main.jsx").is_file()
            app_source = (extracted_root / "frontend/src/App.jsx").read_text(encoding="utf-8")
            assert (extracted_root / "frontend/src/components/StatusCard.jsx").is_file()
            assert (extracted_root / "frontend/src/styles.css").is_file()
            assert 'from "./components/StatusCard.jsx"' in app_source

            environment = os.environ.copy()
            local_bin = frontend_root / "node_modules" / ".bin"
            environment["PATH"] = str(local_bin) + os.pathsep + environment.get("PATH", "")
            extracted_frontend = extracted_root / "frontend"
            build = subprocess.run(
                [npm, "run", "build", "--prefix", str(extracted_frontend)],
                cwd=str(frontend_root),
                env=environment,
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            assert build.returncode == 0, build.stdout + build.stderr
            assert (extracted_frontend / "dist" / "index.html").is_file()
    finally:
        if workspace.exists():
            shutil.rmtree(workspace)
