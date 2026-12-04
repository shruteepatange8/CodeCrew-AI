from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.base import Base
from app.models.project import Project
from app.models.project_file import ProjectFile
from app.services.project_generator import ProjectGenerator
from app.services.rag_service import (
    DeterministicEmbeddings,
    RAGService,
    RAGUnavailableError,
    recursive_chunks,
    retrieve_project_context,
)


def _session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_recursive_chunks_preserves_overlap_and_rejects_invalid_settings():
    chunks = recursive_chunks("one two three four five six", chunk_size=14, overlap=4)
    assert len(chunks) > 1
    assert any(left[-3:] in right for left, right in zip(chunks, chunks[1:]))

    try:
        recursive_chunks("content", chunk_size=10, overlap=10)
    except ValueError:
        pass
    else:
        raise AssertionError("invalid chunk settings must be rejected")


def test_index_search_incremental_update_and_project_delete(tmp_path, monkeypatch):
    db = _session()
    project = Project(
        id="project-a",
        name="Private project",
        requirement="Build a billing API with invoices.",
        technology_stack="Python FastAPI",
        owner_id="owner-a",
    )
    db.add(project)
    db.add(ProjectFile(project_id="project-a", path="app/billing.py", file_type="source", language="python", content="def create_invoice():\n    return True"))
    db.commit()

    workspace = tmp_path / "project-a"
    workspace.mkdir()
    (workspace / "README.md").write_text("Billing API architecture and invoice flow.", encoding="utf-8")
    (workspace / ".env").write_text("SECRET=do-not-index", encoding="utf-8")
    (workspace / "credentials.json").write_text("private", encoding="utf-8")
    (workspace / "node_modules").mkdir()
    (workspace / "node_modules" / "ignored.js").write_text("ignored", encoding="utf-8")
    monkeypatch.setattr(ProjectGenerator, "get_workspace_root", staticmethod(lambda project_id: workspace))

    service = RAGService(str(tmp_path / "chroma"), DeterministicEmbeddings())
    first = service.index_project(db, "project-a")
    second = service.index_project(db, "project-a")

    assert first["indexed_chunks"] > 0
    assert second["indexed_chunks"] == 0
    assert second["skipped_chunks"] == first["total_chunks"]
    results = service.search("project-a", "invoice architecture", relevance_threshold=0)
    assert results
    assert all(result["source"] != "file:.env" for result in results)
    assert all("credentials" not in result["path"] for result in results)

    (workspace / "README.md").write_text("Updated payment reconciliation design.", encoding="utf-8")
    updated = service.index_project(db, "project-a")
    assert updated["indexed_chunks"] > 0
    deleted = service.delete_project_index("project-a")
    assert deleted["deleted_chunks"] > 0
    assert service.status("project-a")["chunk_count"] == 0


def test_uploaded_markdown_is_indexed(tmp_path, monkeypatch):
    db = _session()
    db.add(Project(id="project-b", name="Docs", requirement="Document search", technology_stack="Python"))
    db.commit()
    workspace = tmp_path / "project-b"
    workspace.mkdir()
    monkeypatch.setattr(ProjectGenerator, "get_workspace_root", staticmethod(lambda project_id: workspace))

    service = RAGService(str(tmp_path / "chroma"), DeterministicEmbeddings())
    result = service.index_uploaded_document(db, "project-b", "guide.md", b"# Deployment\nUse the staging database.")
    assert result["total_chunks"] > 0
    assert (workspace / ".rag_documents" / "guide.md").exists()
    assert service.search("project-b", "staging database", relevance_threshold=0)


def test_optional_rag_query_failure_is_reported_as_unavailable(monkeypatch):
    class BrokenCollection:
        def query(self, **_kwargs):
            raise RuntimeError("local vector store unavailable")

    service = RAGService(embedding_provider=DeterministicEmbeddings())
    monkeypatch.setattr(service, "_get_collection", lambda: BrokenCollection())

    with pytest.raises(RAGUnavailableError, match="Unable to query"):
        service.search("project-a", "requirements")


def test_rag_retrieval_failure_falls_back_to_empty_context_with_warning(monkeypatch, caplog):
    def unavailable(self, project_id, query, **kwargs):
        raise RAGUnavailableError("index unavailable")

    monkeypatch.setattr(RAGService, "context", unavailable)
    db = _session()

    assert retrieve_project_context(db, "project-a", "requirements") == ""
    assert "RAG retrieval unavailable" in caplog.text
    db.close()
