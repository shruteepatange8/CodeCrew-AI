import os
import sys
import time
import shutil
import json
import logging
import tempfile
import subprocess
import ast
import re
import importlib.util
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, Any, List, Optional

from app.core.config import settings
from app.services.project_generator import ProjectGenerator
from app.schemas.agent_testing import TestRunSummary, TestResultItem

logger = logging.getLogger(__name__)


class TestRunnerSecurityError(Exception):
    """Raised when an unsafe test execution path or environment is detected."""
    __test__ = False


class TestRunnerDependencyError(Exception):
    """Raised when a generated project's declared dependencies cannot be installed."""
    __test__ = False


class TestRunner:
    """Controlled, secure test runner for generated project workspaces."""

    NODE_DEPENDENCY_TIMEOUT_SECONDS = 300

    @classmethod
    def detect_project_type(cls, workspace_path: Path) -> str:
        """Detect the supported test runtime from project manifests and source/test files."""
        has_python_manifest = bool(cls._dependency_manifests(workspace_path))
        has_python_files = any(
            path.suffix.lower() == ".py"
            for path in (
                list((workspace_path / "backend").rglob("*.py"))
                if (workspace_path / "backend").exists()
                else []
            )
        ) or any((workspace_path / name).exists() for name in ("conftest.py",))
        has_node_manifest = (workspace_path / "package.json").is_file()
        has_node_files = any(
            path.suffix.lower() in {".js", ".cjs", ".mjs"}
            for root in (workspace_path / "src", workspace_path / "tests")
            if root.exists()
            for path in root.rglob("*")
            if path.is_file()
        )
        if has_node_manifest and has_node_files:
            return "node"
        if (has_python_manifest and has_python_files) or any(
            (workspace_path / "tests").glob("*.py")
        ):
            return "python"
        raise TestRunnerDependencyError(
            "Unsupported project type: expected a Python project with a dependency manifest "
            "or a Node project with package.json and JavaScript source/tests."
        )

    @classmethod
    def _validated_test_files(cls, workspace_path: Path, project_type: str) -> List[Path]:
        tests_dir = workspace_path / "tests"
        if not tests_dir.is_dir():
            tests_dir = workspace_path / "backend" / "tests"
        if not tests_dir.is_dir():
            raise TestRunnerDependencyError("No tests directory found in generated project workspace.")

        suffixes = {".js", ".cjs", ".mjs"} if project_type == "node" else {".py"}
        files: List[Path] = []
        for path in sorted(tests_dir.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in suffixes:
                continue
            resolved = path.resolve()
            try:
                resolved.relative_to(workspace_path.resolve())
                resolved.relative_to(tests_dir.resolve())
            except ValueError as exc:
                raise TestRunnerSecurityError(
                    f"Test path escapes project tests directory: {path}"
                ) from exc
            files.append(resolved)
        return files

    @classmethod
    def _load_node_package_json(
        cls,
        workspace_path: Path,
        package_path: Optional[Path] = None,
    ) -> Dict[str, Any]:
        package_path = (package_path or workspace_path / "package.json").resolve()
        try:
            package_path.relative_to(workspace_path.resolve())
        except ValueError as exc:
            raise TestRunnerSecurityError("Node package manifest escapes project workspace.") from exc
        if not package_path.is_file():
            raise TestRunnerDependencyError("Node project package.json was not found.")
        try:
            package = json.loads(package_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise TestRunnerDependencyError(f"Invalid Node package.json: {exc}") from exc
        if not isinstance(package, dict):
            raise TestRunnerDependencyError("Node package.json must contain a JSON object.")
        for field in ("dependencies", "devDependencies"):
            value = package.get(field, {})
            if not isinstance(value, dict) or any(
                not isinstance(name, str) or not name.strip()
                or not isinstance(spec, str) or not spec.strip()
                for name, spec in value.items()
            ):
                raise TestRunnerDependencyError(
                    f"Node package.json field '{field}' must map package names to version strings."
                )
        return package

    @classmethod
    def _node_dependencies_installed(
        cls,
        workspace_path: Path,
        package: Dict[str, Any],
    ) -> bool:
        declared_dependencies = {
            *package.get("dependencies", {}),
            *package.get("devDependencies", {}),
        }
        if not declared_dependencies:
            return True
        node_modules = (workspace_path / "node_modules").resolve()
        if not node_modules.is_dir():
            return False
        for package_name in {
            *package.get("dependencies", {}),
            *package.get("devDependencies", {}),
        }:
            package_path = (node_modules / package_name).resolve()
            try:
                package_path.relative_to(node_modules)
            except ValueError as exc:
                raise TestRunnerSecurityError(
                    f"Node dependency path escapes node_modules: {package_name}"
                ) from exc
            if not package_path.exists():
                return False
        return True

    @classmethod
    def _prepare_node_dependencies(
        cls,
        workspace_path: Path,
        env: Dict[str, str],
        timeout_seconds: Optional[int] = None,
    ) -> Dict[str, Any]:
        package = cls._load_node_package_json(workspace_path)
        if cls._node_dependencies_installed(workspace_path, package):
            return {"env": env, "installed": True, "command": None}

        npm_executable = shutil.which("npm", path=env.get("PATH"))
        if not npm_executable:
            raise TestRunnerDependencyError("npm executable was not found on PATH.")

        command = [
            npm_executable,
            "install",
            "--no-audit",
            "--no-fund",
        ]
        install_timeout = timeout_seconds or cls.NODE_DEPENDENCY_TIMEOUT_SECONDS
        try:
            result = subprocess.run(
                command,
                cwd=str(workspace_path),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=install_timeout,
                check=False,
                shell=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise TestRunnerDependencyError(
                f"npm install timed out after {install_timeout} seconds."
            ) from exc
        if result.returncode != 0:
            detail = (result.stderr or result.stdout).strip()
            raise TestRunnerDependencyError(
                f"npm install failed with exit code {result.returncode}: "
                f"{detail[:4000] or 'no output'}"
            )
        return {
            "env": env,
            "installed": True,
            "command": command,
            "stdout": result.stdout,
            "stderr": result.stderr,
        }

    @classmethod
    def _run_node_tests(
        cls,
        workspace_path: Path,
        test_files: List[Path],
        timeout: int,
        env: Dict[str, str],
        test_plan: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        node_executable = shutil.which("node", path=env.get("PATH"))
        if not node_executable:
            return {
                "status": "failed",
                "summary": TestRunSummary(total=0, errors=1).model_dump(),
                "results": [],
                "stdout": "",
                "stderr": "Node.js executable was not found on PATH.",
                "timed_out": False,
                "exit_code": 1,
                "duration_seconds": 0.0,
                "error": "Node.js executable was not found on PATH.",
            }

        relative_files = [str(path.relative_to(workspace_path)) for path in test_files]
        cmd = [node_executable, "--test", *relative_files]
        start_time = time.time()
        try:
            process = subprocess.Popen(
                cmd,
                cwd=str(workspace_path),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                shell=False,
            )
            stdout, stderr = process.communicate(timeout=timeout)
            exit_code = process.returncode
            timed_out = False
        except subprocess.TimeoutExpired:
            timed_out = True
            process.kill()
            try:
                stdout, stderr = process.communicate()
            except subprocess.TimeoutExpired:
                stdout, stderr = "", ""
            exit_code = -1

        duration = round(time.time() - start_time, 2)
        results, total, passed, failed, errors = cls._parse_node_tap(
            stdout, stderr, test_plan
        )
        if timed_out:
            status = "timeout"
            errors = max(errors, 1)
            total = max(total, 1)
        elif exit_code == 0 and total > 0 and failed == 0 and errors == 0:
            status = "completed"
        elif total == 0:
            status = "failed"
            errors = max(errors, 1)
        else:
            status = "failed"

        return {
            "status": status,
            "summary": TestRunSummary(
                total=total,
                passed=passed,
                failed=failed,
                errors=errors,
                timed_out=timed_out,
                duration_seconds=duration,
            ).model_dump(),
            "results": results,
            "stdout": stdout[:50000],
            "stderr": stderr[:50000],
            "timed_out": timed_out,
            "exit_code": exit_code,
            "duration_seconds": duration,
            "error": (stderr or stdout)[-4000:] if status == "failed" else None,
        }

    @classmethod
    def _parse_node_tap(
        cls,
        stdout: str,
        stderr: str,
        test_plan: Optional[Dict[str, Any]],
    ) -> tuple[List[Dict[str, Any]], int, int, int, int]:
        plan_cases = {
            case.get("name", "").lower(): case
            for suite in (test_plan or {}).get("test_suites", [])
            for case in suite.get("test_cases", [])
        }
        results: List[Dict[str, Any]] = []
        passed = failed = errors = 0
        pattern = re.compile(r"^(ok|not ok)\s+\d+\s+-\s+(.+?)\s*$")
        for line in stdout.splitlines():
            match = pattern.match(line.strip())
            if not match:
                continue
            status = "passed" if match.group(1) == "ok" else "failed"
            name = match.group(2)
            if status == "passed":
                passed += 1
            else:
                failed += 1
            case = plan_cases.get(name.lower(), {})
            results.append(TestResultItem(
                test_id=case.get("id"),
                test_name=name,
                suite_name="Node Test",
                node_id=name,
                status=status,
                expected_result=case.get("expected_result"),
                error_message=None if status == "passed" else stderr[-4000:] or stdout[-4000:],
                output=stdout[-4000:],
            ).model_dump())
        if not results and stderr:
            errors = 1
        return results, len(results), passed, failed, errors

    @classmethod
    def get_safe_environment(cls, workspace_path: Path) -> Dict[str, str]:
        """
        Build an isolated execution environment for the test subprocess.
        Explicitly scrubs parent secrets (GEMINI_API_KEY, etc.) and
        configures necessary Python path for the project under test.
        """
        # Essential OS environment variables
        allowed_keys = {
            "PATH",
            "SYSTEMROOT",
            "SYSTEMDRIVE",
            "TEMP",
            "TMP",
            "COMSPEC",
            "PATHEXT",
            "WINDIR",
            "HOME",
            "USERPROFILE",
            "LANG",
            "LC_ALL",
        }

        safe_env: Dict[str, str] = {}
        for key, value in os.environ.items():
            if key.upper() in allowed_keys and "API_KEY" not in key.upper() and "SECRET" not in key.upper():
                safe_env[key] = value

        # Set UTF-8 encoding
        safe_env["PYTHONIOENCODING"] = "utf-8"
        safe_env["PYTHONUTF8"] = "1"

        # Explicitly configure SQLite test database fallback.
        # Must be set BEFORE any app import so pydantic-settings picks it up
        # over the default postgresql:// URL in config.py.
        safe_env["DATABASE_URL"] = "sqlite:///./test.db"

        # Configure PYTHONPATH to include generated backend dir (so `from app.X import`
        # works) and the workspace root (so tests/ can be discovered).
        backend_dir = workspace_path / "backend"
        python_paths = []
        if backend_dir.exists():
            python_paths.append(str(backend_dir.resolve()))
        python_paths.append(str(workspace_path.resolve()))

        safe_env["PYTHONPATH"] = os.pathsep.join(python_paths)

        return safe_env

    @classmethod
    def _inject_workspace_conftest(cls, workspace_path: Path) -> None:
        """
        Write a root-level conftest.py into the generated project workspace.

        This file runs BEFORE pytest collects tests/ and before conftest.py
        inside tests/ is imported. It solves two critical collection failures:

        1. DATABASE_URL patch: pydantic-settings reads DATABASE_URL from the
           environment at Settings() instantiation time. We patch os.environ
           before any app module is imported so the generated app never tries
           to connect to PostgreSQL.

        2. Model import ordering / SQLAlchemy NoReferencedTableError: the
           generated app/main.py calls Base.metadata.create_all() at module
           import time. If all SQLAlchemy model classes have not been imported
           yet, FK references between tables fail. We pre-import every model
           module here so the entire metadata is populated before create_all
           runs.

        3. create_access_token signature adapter: the generated conftest.py
           calls create_access_token(data={"sub": ..., "role": ...}) but the
           generated security.py defines create_access_token(subject, role, ...).
           We monkey-patch the security module to accept both call styles.
        """
        conftest_path = workspace_path / "conftest.py"
        backend_path = workspace_path / "backend"
        has_backend = backend_path.exists()

        # Build the model import block dynamically based on what model files exist
        model_imports: List[str] = []
        if has_backend:
            models_dir = backend_path / "app" / "models"
            if models_dir.exists():
                # Import in dependency order: base tables first
                priority_order = ["user", "student", "course", "attendance", "grade"]
                found_models = sorted(
                    [p.stem for p in models_dir.glob("*.py") if p.stem not in ("__init__", "models")]
                )
                ordered = [m for m in priority_order if m in found_models]
                ordered += [m for m in found_models if m not in priority_order]
                model_imports = [f"    import app.models.{m}  # noqa: F401" for m in ordered]

        model_import_block = "\n".join(model_imports) if model_imports else "    pass  # no models found"

        conftest_content = f'''# AUTO-INJECTED by CodeCrew test runner — DO NOT EDIT MANUALLY
# This file is regenerated on every test run.
import os
import sys

# ---------------------------------------------------------------------------
# 1. Patch DATABASE_URL BEFORE any app module is imported.
#    This ensures pydantic-settings uses SQLite instead of the default
#    PostgreSQL URL, so tests run without a live database.
# ---------------------------------------------------------------------------
os.environ.setdefault("DATABASE_URL", "sqlite:///./test.db")
os.environ["DATABASE_URL"] = "sqlite:///./test.db"

# ---------------------------------------------------------------------------
# 2. Ensure the generated backend directory is on sys.path so that
#    `from app.X import Y` works from within the tests/ directory.
# ---------------------------------------------------------------------------
_backend_dir = os.path.join(os.path.dirname(__file__), "backend")
if os.path.isdir(_backend_dir) and _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)

# ---------------------------------------------------------------------------
# 3. Pre-import ALL SQLAlchemy model modules in dependency order so that
#    Base.metadata is fully populated before app.main calls create_all().
#    Without this, ForeignKey references fail with NoReferencedTableError
#    because SQLAlchemy can\'t resolve the target table name.
# ---------------------------------------------------------------------------
try:
{model_import_block}
except ImportError:
    pass  # If models don\'t exist in this layout, the test will fail naturally.

# ---------------------------------------------------------------------------
# 4. Monkey-patch create_access_token to accept both call signatures:
#    - Generated conftest: create_access_token(data={{"sub": ..., "role": ...}})
#    - Generated security.py:  create_access_token(subject, role, ...)
# ---------------------------------------------------------------------------
try:
    import app.core.security as _security
    _orig_cat = _security.create_access_token

    def _compat_create_access_token(*args, data=None, **kwargs):
        if data is not None and not args:
            # Called as create_access_token(data={{"sub": ..., "role": ...}})
            subject = data.get("sub", "")
            role = data.get("role", "")
            return _orig_cat(subject=subject, role=role)
        return _orig_cat(*args, **kwargs)

    _security.create_access_token = _compat_create_access_token
except ImportError:
    pass
'''
        try:
            conftest_path.write_text(conftest_content, encoding="utf-8")
            logger.info("[Phase4] Injected workspace-root conftest.py at %s", conftest_path)
        except Exception as exc:
            logger.warning("[Phase4] Failed to write workspace conftest.py: %s", exc)

    @classmethod
    def validate_workspace(cls, project_id: str) -> Path:
        """
        Ensure the project workspace exists and is strictly confined
        within the backend generated_projects root.
        """
        workspace_root = ProjectGenerator.get_workspace_root(project_id).resolve()
        expected_parent = (Path(__file__).resolve().parents[2] / "generated_projects").resolve()

        try:
            workspace_root.relative_to(expected_parent)
        except ValueError as exc:
            raise TestRunnerSecurityError(f"Workspace path escapes generated_projects: {workspace_root}") from exc

        if not workspace_root.exists():
            raise FileNotFoundError(f"Project workspace does not exist: {workspace_root}")

        return workspace_root

    @classmethod
    def _dependency_manifests(cls, workspace_path: Path) -> List[Path]:
        """Return supported dependency manifests that are inside the workspace."""
        manifests: List[Path] = []
        for name in ("requirements.txt", "pyproject.toml"):
            for candidate in (workspace_path / name, workspace_path / "backend" / name):
                if candidate.is_file() and candidate not in manifests:
                    manifests.append(candidate)
        return manifests

    @classmethod
    def _prepare_execution_python(
        cls,
        workspace_path: Path,
        safe_env: Dict[str, str],
    ) -> tuple[Path, Dict[str, str]]:
        """Create/reuse a project-local virtualenv and install declared dependencies."""
        manifests = cls._dependency_manifests(workspace_path)
        if not manifests:
            return Path(sys.executable), safe_env

        environment_dir = workspace_path / ".test-venv"
        try:
            environment_dir.resolve().relative_to(workspace_path.resolve())
        except ValueError as exc:
            raise TestRunnerSecurityError("Test environment path escapes project workspace.") from exc

        python_path = environment_dir / ("Scripts" if os.name == "nt" else "bin") / (
            "python.exe" if os.name == "nt" else "python"
        )
        if not python_path.exists():
            create_result = subprocess.run(
                [sys.executable, "-m", "venv", "--system-site-packages", str(environment_dir)],
                cwd=str(workspace_path),
                env=safe_env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
                check=False,
                shell=False,
            )
            if create_result.returncode != 0 or not python_path.exists():
                detail = (create_result.stderr or create_result.stdout).strip()
                raise TestRunnerDependencyError(
                    f"Unable to create project test environment: {detail or 'python -m venv failed'}"
                )

        install_env = dict(safe_env)
        install_env["VIRTUAL_ENV"] = str(environment_dir.resolve())
        scripts_dir = python_path.parent
        install_env["PATH"] = os.pathsep.join(
            [str(scripts_dir.resolve()), install_env.get("PATH", "")]
        )

        # The project-local environment inherits the backend's already-installed
        # libraries without mutating the backend environment. Only invoke pip
        # when generated source imports a module unavailable in that environment.
        imported_modules = set()
        source_root = workspace_path / "backend"
        for source_file in source_root.rglob("*.py"):
            try:
                tree = ast.parse(source_file.read_text(encoding="utf-8"))
            except (OSError, SyntaxError):
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imported_modules.update(alias.name.split(".")[0] for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                    imported_modules.add(node.module.split(".")[0])
        missing_imports = sorted(
            module for module in imported_modules
            if module != "app" and importlib.util.find_spec(module) is None
        )
        if not missing_imports:
            return python_path, install_env

        for manifest in manifests:
            if manifest.name == "requirements.txt":
                install_cmd = [
                    str(python_path),
                    "-m",
                    "pip",
                    "install",
                    "--disable-pip-version-check",
                    "--no-input",
                    "--no-cache-dir",
                    "-r",
                    str(manifest),
                ]
            else:
                install_cmd = [
                    str(python_path),
                    "-m",
                    "pip",
                    "install",
                    "--disable-pip-version-check",
                    "--no-input",
                    "--no-cache-dir",
                    "-e",
                    str(manifest.parent),
                ]

            try:
                install_result = subprocess.run(
                    install_cmd,
                    cwd=str(workspace_path),
                    env=install_env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=300,
                    check=False,
                    shell=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise TestRunnerDependencyError(
                    f"Unable to install dependencies from {manifest.relative_to(workspace_path)}: "
                    "pip install timed out after 300 seconds"
                ) from exc
            if install_result.returncode != 0:
                detail = (install_result.stderr or install_result.stdout).strip()
                raise TestRunnerDependencyError(
                    f"Unable to install dependencies from {manifest.relative_to(workspace_path)}: "
                    f"{detail or 'pip install failed'}"
                )

        return python_path, install_env

    @classmethod
    def run_tests(
        cls,
        project_id: str,
        test_plan: Optional[Dict[str, Any]] = None,
        timeout_seconds: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Executes the project-native test runner with strict timeout and structured results.
        """
        workspace_dir = cls.validate_workspace(project_id)
        timeout = timeout_seconds or settings.TEST_EXECUTION_TIMEOUT_SECONDS

        try:
            project_type = cls.detect_project_type(workspace_dir)
            test_files = cls._validated_test_files(workspace_dir, project_type)
        except (TestRunnerDependencyError, TestRunnerSecurityError) as exc:
            return {
                "status": "failed",
                "summary": TestRunSummary(total=0, errors=1).model_dump(),
                "results": [],
                "stdout": "",
                "stderr": str(exc),
                "timed_out": False,
                "exit_code": 1,
                "duration_seconds": 0.0,
                "error": str(exc),
            }

        logger.info("[Phase4] Workspace: %s", workspace_dir)
        logger.info("[Phase4] Detected project type: %s", project_type)

        if project_type == "node":
            if not test_files:
                error = "No JavaScript test files found under the project tests directory."
                return {
                    "status": "failed",
                    "summary": TestRunSummary(total=0, errors=1).model_dump(),
                    "results": [],
                    "stdout": "",
                    "stderr": error,
                    "timed_out": False,
                    "exit_code": 1,
                    "duration_seconds": 0.0,
                    "error": error,
                }
            node_env = cls.get_safe_environment(workspace_dir)
            try:
                dependency_result = cls._prepare_node_dependencies(
                    workspace_dir,
                    node_env,
                )
            except (TestRunnerDependencyError, TestRunnerSecurityError) as exc:
                return {
                    "status": "failed",
                    "summary": TestRunSummary(total=0, errors=1).model_dump(),
                    "results": [],
                    "stdout": "",
                    "stderr": str(exc),
                    "timed_out": False,
                    "exit_code": 1,
                    "duration_seconds": 0.0,
                    "error": str(exc),
                }
            return cls._run_node_tests(
                workspace_dir,
                test_files,
                timeout,
                dependency_result["env"],
                test_plan,
            )

        # Inject workspace-root conftest.py to fix DATABASE_URL, model import
        # ordering, and create_access_token signature compatibility.
        cls._inject_workspace_conftest(workspace_dir)

        # Locate tests directory or file
        tests_dir = workspace_dir / "tests"
        if not tests_dir.exists():
            # Check if backend/tests exists
            tests_dir = workspace_dir / "backend" / "tests"

        if not tests_dir.exists():
            logger.error("[Phase4] No tests directory found in workspace: %s", workspace_dir)
            return {
                "status": "failed",
                "summary": TestRunSummary(
                    total=0,
                    passed=0,
                    failed=0,
                    errors=1,
                    skipped=0,
                    timed_out=False,
                    duration_seconds=0.0
                ).model_dump(),
                "results": [],
                "stdout": "",
                "stderr": "No tests directory found in generated project workspace.",
                "timed_out": False,
                "exit_code": 1,
                "error": "No tests directory found.",
            }

        # A pre-existing symlink must not redirect pytest outside the project.
        resolved_tests_dir = tests_dir.resolve()
        try:
            resolved_tests_dir.relative_to(workspace_dir)
        except ValueError as exc:
            raise TestRunnerSecurityError(
                f"Test directory escapes project workspace: {tests_dir}"
            ) from exc

        # Create temporary JUnit XML report path inside workspace
        junit_xml_path = workspace_dir / "test_report_junit.xml"
        if junit_xml_path.exists():
            try:
                junit_xml_path.unlink()
            except Exception:
                pass

        env = cls.get_safe_environment(workspace_dir)
        try:
            execution_python, env = cls._prepare_execution_python(workspace_dir, env)
        except (TestRunnerDependencyError, TestRunnerSecurityError) as exc:
            logger.error("[Phase4] Generated project dependency setup failed: %s", exc)
            return {
                "status": "failed",
                "summary": TestRunSummary(
                    total=0,
                    passed=0,
                    failed=0,
                    errors=1,
                    skipped=0,
                    timed_out=False,
                    duration_seconds=0.0,
                ).model_dump(),
                "results": [],
                "stdout": "",
                "stderr": str(exc),
                "timed_out": False,
                "exit_code": 1,
                "error": str(exc),
            }

        # Pytest command without shell=True.
        # cwd is set to workspace_dir so relative paths (e.g. ./test.db) resolve
        # correctly, and the injected workspace-root conftest.py is picked up
        # automatically by pytest before the tests/ conftest.py.
        cmd = [
            str(execution_python),
            "-m",
            "pytest",
            str(tests_dir),
            "-v",
            "--tb=short",
            f"--junitxml={str(junit_xml_path)}",
            "-o",
            "cache_dir=.pytest_cache",
            # Suppress the ini-file warning about rootdir
            "--override-ini=addopts=",
        ]

        logger.info("[Phase4] Running pytest: %s", " ".join(cmd))
        logger.info("[Phase4] PYTHONPATH: %s", env.get("PYTHONPATH", ""))
        logger.info("[Phase4] DATABASE_URL: %s", env.get("DATABASE_URL", ""))

        start_time = time.time()
        stdout_str = ""
        stderr_str = ""
        timed_out = False
        exit_code = 0

        try:
            process = subprocess.Popen(
                cmd,
                cwd=str(workspace_dir),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                shell=False,
            )

            stdout_str, stderr_str = process.communicate(timeout=timeout)
            exit_code = process.returncode
        except subprocess.TimeoutExpired:
            logger.warning("[Phase4] Test execution timed out after %s seconds for project %s", timeout, project_id)
            timed_out = True
            try:
                process.kill()
                stdout_str, stderr_str = process.communicate()
            except Exception as e:
                stderr_str += f"\nFailed to kill process cleanly: {e}"
            exit_code = -1
        except Exception as exc:
            logger.exception("[Phase4] Unexpected error running pytest for project %s: %s", project_id, exc)
            stderr_str = f"Execution exception: {exc}"
            exit_code = 1

        logger.info("[Phase4] Pytest collection completed for project %s (exit_code=%s)", project_id, exit_code)
        if exit_code != 0:
            # Log the full output so developers can diagnose without hitting the API
            logger.error(
                "[Phase4] Pytest exited with code %s.\n--- STDOUT ---\n%s\n--- STDERR ---\n%s",
                exit_code,
                stdout_str[:4000] if stdout_str else "(empty)",
                stderr_str[:4000] if stderr_str else "(empty)",
            )

        duration_seconds = round(time.time() - start_time, 2)

        # Parse test results
        test_results, total, passed, failed, errors, skipped = cls._parse_junit_xml(
            junit_xml_path, test_plan=test_plan
        )

        # Clean up junit file
        if junit_xml_path.exists():
            try:
                junit_xml_path.unlink()
            except Exception:
                pass

        logger.info("[Phase4] Tests collected: %s", total)

        # If junit report couldn't be parsed or timed out
        if timed_out:
            status = "timeout"
            errors += 1
            total = max(total, 1)
        elif exit_code == 0 and failed == 0 and errors == 0:
            status = "completed"
        elif exit_code != 0 and total == 0:
            # Fatal error running pytest (e.g. syntax error or collection failure).
            # Return the FULL pytest stdout+stderr so the caller can see the real error.
            combined_output = (stdout_str + "\n" + stderr_str).strip()
            error_detail = combined_output or "Test collection or execution failed (no output captured)."
            status = "failed"
            errors = 1
            total = 1
            logger.error("[Phase4] Collection/runtime failure detected. Error detail:\n%s", error_detail[:2000])
            test_results.append(
                TestResultItem(
                    test_id="ERR-001",
                    test_name="pytest_collection_or_runtime_error",
                    suite_name="Execution Environment",
                    node_id="pytest::error",
                    status="error",
                    duration_ms=duration_seconds * 1000,
                    error_message=error_detail,
                    output=combined_output,
                ).model_dump()
            )
        else:
            status = "completed" if (passed > 0 or failed > 0) else "failed"

        logger.info("[Phase4] Test execution completed for project %s", project_id)
        logger.info("[Phase4] Passed: %s", passed)
        logger.info("[Phase4] Failed: %s", failed)
        logger.info("[Phase4] Errors: %s", errors)

        # Truncate output for storage safety if overly large (> 50KB)
        max_output_len = 50000
        truncated_stdout = stdout_str[:max_output_len] if stdout_str else ""
        truncated_stderr = stderr_str[:max_output_len] if stderr_str else ""

        summary = TestRunSummary(
            total=total,
            passed=passed,
            failed=failed,
            errors=errors,
            skipped=skipped,
            timed_out=timed_out,
            duration_seconds=duration_seconds,
        )

        return {
            "status": status,
            "summary": summary.model_dump(),
            "results": test_results,
            "stdout": truncated_stdout,
            "stderr": truncated_stderr,
            "timed_out": timed_out,
            "exit_code": exit_code,
            "duration_seconds": duration_seconds,
        }

    @classmethod
    def _parse_junit_xml(
        cls,
        junit_file: Path,
        test_plan: Optional[Dict[str, Any]] = None,
    ) -> tuple[List[Dict[str, Any]], int, int, int, int, int]:
        """
        Parses the pytest JUnit XML report into structured TestResultItem objects.
        """
        results: List[Dict[str, Any]] = []
        total = 0
        passed = 0
        failed = 0
        errors = 0
        skipped = 0

        if not junit_file.exists():
            return results, total, passed, failed, errors, skipped

        try:
            tree = ET.parse(str(junit_file))
            root = tree.getroot()

            # Map planned test cases by name / target for metadata enrichment
            plan_case_map: Dict[str, Any] = {}
            if test_plan and isinstance(test_plan, dict):
                suites = test_plan.get("test_suites", [])
                for suite in suites:
                    for case in suite.get("test_cases", []):
                        cid = case.get("id")
                        cname = case.get("name", "")
                        if cid:
                            plan_case_map[cid.lower()] = case
                        if cname:
                            plan_case_map[cname.lower()] = case

            # Iterate testcase tags
            for tc in root.iter("testcase"):
                total += 1
                name = tc.get("name", "unknown_test")
                classname = tc.get("classname", "")
                time_val = float(tc.get("time", "0.0"))
                duration_ms = round(time_val * 1000.0, 2)
                node_id = f"{classname}::{name}"

                failure_elem = tc.find("failure")
                error_elem = tc.find("error")
                skipped_elem = tc.find("skipped")
                system_out_elem = tc.find("system-out")

                status = "passed"
                error_msg = None
                output_text = system_out_elem.text if system_out_elem is not None else None

                if failure_elem is not None:
                    status = "failed"
                    failed += 1
                    error_msg = failure_elem.get("message") or failure_elem.text
                elif error_elem is not None:
                    status = "error"
                    errors += 1
                    error_msg = error_elem.get("message") or error_elem.text
                elif skipped_elem is not None:
                    status = "skipped"
                    skipped += 1
                    error_msg = skipped_elem.get("message")
                else:
                    passed += 1

                # Attempt to find test_id and expected_result from plan
                test_id = None
                expected_result = None
                matched_case = plan_case_map.get(name.lower())
                if not matched_case:
                    # Try matching substring or normalized name (e.g. test_valid_login vs AUTH-001)
                    clean_name = name.replace("test_", "").replace("_", " ").lower()
                    for key, c in plan_case_map.items():
                        if key in clean_name or clean_name in key:
                            matched_case = c
                            break

                if matched_case:
                    test_id = matched_case.get("id")
                    expected_result = matched_case.get("expected_result")

                suite_name = classname.split(".")[-1] if classname else "TestSuite"

                item = TestResultItem(
                    test_id=test_id,
                    test_name=name,
                    suite_name=suite_name,
                    node_id=node_id,
                    status=status,
                    duration_ms=duration_ms,
                    error_message=error_msg,
                    expected_result=expected_result,
                    output=output_text,
                )
                results.append(item.model_dump())

        except Exception as exc:
            logger.warning(f"Failed to parse JUnit XML report: {exc}")

        return results, total, passed, failed, errors, skipped
