import os
import tempfile
from pathlib import Path

import pytest

_TEST_DATABASE_DIRECTORY = tempfile.TemporaryDirectory(prefix="codecrew-pytest-")
_TEST_DATABASE_PATH = Path(_TEST_DATABASE_DIRECTORY.name) / "backend-tests.sqlite3"
os.environ["DATABASE_URL"] = f"sqlite:///{_TEST_DATABASE_PATH.as_posix()}"

from app.dependencies.auth import get_current_user
from app.main import app
from app.services.llm_service import llm_service


def _block_unmocked_llm_calls(*_args, **_kwargs):
    raise AssertionError("Unexpected unmocked LLM call during backend tests.")


llm_service.generate_structured = _block_unmocked_llm_calls


@pytest.fixture(autouse=True)
def authenticated_test_user():
    app.dependency_overrides[get_current_user] = lambda: "test-user"
    yield
    app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture(autouse=True)
def isolate_project_rag_lifecycle(monkeypatch):
    """Keep legacy API tests offline; RAG behavior is covered with deterministic embeddings."""
    monkeypatch.setattr("app.services.agent_service.retrieve_project_context", lambda *args, **kwargs: "")
    monkeypatch.setattr("app.services.agent_service.safe_index_project", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.services.project_file_service.safe_index_project", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.services.project_service.safe_index_project", lambda *args, **kwargs: None)


def pytest_sessionfinish(session, exitstatus):
    from app.database.session import engine

    engine.dispose()
    _TEST_DATABASE_DIRECTORY.cleanup()
