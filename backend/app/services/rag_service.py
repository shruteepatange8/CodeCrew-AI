from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Protocol

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.debug_session import DebugSession
from app.models.project import Project
from app.models.project_file import ProjectFile
from app.models.test_run import TestRun
from app.services.project_generator import ProjectGenerator

logger = logging.getLogger(__name__)

SUPPORTED_DOCUMENTS = {".pdf", ".txt", ".md", ".markdown"}
SUPPORTED_SOURCE = {
    ".py", ".java", ".js", ".jsx", ".ts", ".tsx", ".html", ".htm",
    ".css", ".json", ".yaml", ".yml", ".sql",
}
EXCLUDED_DIRS = {
    ".git", ".venv", "venv", "env", "node_modules", "dist", "build",
    "__pycache__",     ".pytest_cache", ".mypy_cache",
}
EXCLUDED_NAMES = {".env", ".env.local", ".env.production", "credentials.json"}
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_UPLOAD_BYTES = 10 * 1024 * 1024


class RAGError(RuntimeError):
    """Base error for retrieval and indexing failures."""


class RAGUnavailableError(RAGError):
    """Raised when the local vector store or embedding provider is unavailable."""


class EmbeddingProvider(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]:
        ...


class SentenceTransformerEmbeddings:
    def __init__(self, model_name: str):
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise RAGUnavailableError(
                "sentence-transformers is required for project knowledge indexing."
            ) from exc
        try:
            self._model = SentenceTransformer(model_name)
        except Exception as exc:
            raise RAGUnavailableError(
                f"Unable to load embedding model '{model_name}'."
            ) from exc

    def embed(self, texts: list[str]) -> list[list[float]]:
        try:
            return self._model.encode(texts, normalize_embeddings=True).tolist()
        except Exception as exc:
            raise RAGUnavailableError("Unable to generate project embedding vectors.") from exc


class DeterministicEmbeddings:
    """Small deterministic provider used by isolated tests."""

    def __init__(self, dimensions: int = 32):
        self.dimensions = dimensions

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            vector = [0.0] * self.dimensions
            for token in re.findall(r"\w+", text.lower()):
                digest = hashlib.sha256(token.encode("utf-8")).digest()
                index = int.from_bytes(digest[:4], "big") % self.dimensions
                vector[index] += 1.0
            magnitude = sum(value * value for value in vector) ** 0.5 or 1.0
            vectors.append([value / magnitude for value in vector])
        return vectors


@dataclass(frozen=True)
class KnowledgeDocument:
    source: str
    source_kind: str
    path: str
    content: str


def recursive_chunks(text: str, chunk_size: int, overlap: int) -> list[str]:
    if chunk_size <= 0 or overlap < 0 or overlap >= chunk_size:
        raise ValueError("RAG chunk size must be positive and overlap must be smaller than chunk size.")
    normalized = text.replace("\r\n", "\n").strip()
    if not normalized:
        return []
    chunks = []
    start = 0
    while start < len(normalized):
        end = min(start + chunk_size, len(normalized))
        if end < len(normalized):
            boundary = max(normalized.rfind("\n\n", start, end), normalized.rfind("\n", start, end))
            if boundary > start + chunk_size // 2:
                end = boundary
        chunk = normalized[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(normalized):
            break
        start = max(end - overlap, start + 1)
    return chunks


class RAGService:
    collection_name = "codecrew_project_knowledge"

    def __init__(
        self,
        chroma_path: str | None = None,
        embedding_provider: EmbeddingProvider | None = None,
    ):
        self.chroma_path = Path(chroma_path or settings.RAG_CHROMA_PATH).expanduser()
        self._embedding_provider = embedding_provider
        self._collection = None

    @property
    def embedding_provider(self) -> EmbeddingProvider:
        if self._embedding_provider is None:
            self._embedding_provider = SentenceTransformerEmbeddings(settings.RAG_EMBEDDING_MODEL)
        return self._embedding_provider

    def _get_collection(self):
        if self._collection is not None:
            return self._collection
        try:
            import chromadb
        except ImportError as exc:
            raise RAGUnavailableError("chromadb is required for project knowledge indexing.") from exc
        try:
            self.chroma_path.mkdir(parents=True, exist_ok=True)
            client = chromadb.PersistentClient(path=str(self.chroma_path))
            self._collection = client.get_or_create_collection(
                name=self.collection_name,
                metadata={"hnsw:space": "cosine"},
            )
            return self._collection
        except Exception as exc:
            raise RAGUnavailableError("Unable to open the persistent ChromaDB store.") from exc

    @staticmethod
    def _project_source_filter(project_id: str, source: str) -> dict[str, Any]:
        return {"$and": [{"project_id": project_id}, {"source": source}]}

    @staticmethod
    def _safe_project_root(project_id: str) -> Path:
        return ProjectGenerator.get_workspace_root(project_id)

    @staticmethod
    def _is_allowed_path(path: Path) -> bool:
        lowered_name = path.name.lower()
        if (
            lowered_name in EXCLUDED_NAMES
            or lowered_name.startswith(".env")
            or "credential" in lowered_name
            or "secret" in lowered_name
            or path.is_symlink()
        ):
            return False
        if any(part in EXCLUDED_DIRS for part in path.parts):
            return False
        return path.suffix.lower() in SUPPORTED_DOCUMENTS | SUPPORTED_SOURCE

    @staticmethod
    def _read_text(path: Path) -> str:
        if path.stat().st_size > MAX_FILE_BYTES:
            return ""
        try:
            return path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            return ""

    @staticmethod
    def _read_document(path: Path) -> str:
        if path.suffix.lower() != ".pdf":
            return RAGService._read_text(path)
        try:
            from pypdf import PdfReader
            reader = PdfReader(str(path))
            return "\n\n".join(page.extract_text() or "" for page in reader.pages)
        except (ImportError, OSError, ValueError):
            return ""

    @staticmethod
    def _document_key(source: str) -> str:
        return hashlib.sha256(source.encode("utf-8")).hexdigest()

    def _project_documents(self, db: Session, project_id: str) -> list[KnowledgeDocument]:
        project = db.query(Project).filter(Project.id == project_id).first()
        if not project:
            raise ValueError(f"Project with ID '{project_id}' not found.")
        documents = [
            KnowledgeDocument(
                source="project:requirements",
                source_kind="requirements",
                path="requirements",
                content=(
                    f"Project: {project.name}\n"
                    f"Technology stack: {project.technology_stack}\n"
                    f"Requirement:\n{project.requirement or ''}"
                ),
            )
        ]
        seen_sources = {"project:requirements"}
        for row in db.query(ProjectFile).filter(ProjectFile.project_id == project_id).all():
            source = f"file:{row.path}"
            if source not in seen_sources and row.content.strip():
                documents.append(KnowledgeDocument(source, "test" if row.file_type == "test" else "source", row.path, row.content))
                seen_sources.add(source)

        root = self._safe_project_root(project_id)
        if root.exists():
            for path in root.rglob("*"):
                if path.is_file() and self._is_allowed_path(path):
                    relative = path.relative_to(root).as_posix()
                    source = f"file:{relative}"
                    if source not in seen_sources:
                        content = self._read_document(path)
                        if content.strip():
                            documents.append(KnowledgeDocument(source, "document" if path.suffix.lower() in SUPPORTED_DOCUMENTS else "source", relative, content))
                            seen_sources.add(source)

        debug_rows = db.query(DebugSession).filter(DebugSession.project_id == project_id).order_by(DebugSession.created_at.desc()).limit(20).all()
        for row in debug_rows:
            content = "\n".join(
                [f"Failure type: {row.failure_type}", f"Root cause: {row.root_cause}", f"Patches: {row.patch_summary}", f"Test result: {row.test_result}"]
            )
            documents.append(KnowledgeDocument(f"debug:{row.id}", "debugging_history", f"debugging/{row.id}", content))
        test_rows = db.query(TestRun).filter(TestRun.project_id == project_id).order_by(TestRun.started_at.desc()).limit(10).all()
        for row in test_rows:
            content = json.dumps(
                {"status": row.status, "stdout": row.stdout, "stderr": row.stderr, "error": row.error, "exit_code": row.exit_code},
                ensure_ascii=True,
            )
            documents.append(KnowledgeDocument(f"test-run:{row.id}", "test_execution", f"test-runs/{row.id}", content))
        return documents

    def index_project(self, db: Session, project_id: str) -> dict[str, Any]:
        collection = self._get_collection()
        documents = self._project_documents(db, project_id)
        indexed = 0
        skipped = 0
        active_sources = set()
        for document in documents:
            active_sources.add(document.source)
            source_hash = hashlib.sha256(document.content.encode("utf-8")).hexdigest()
            chunks = recursive_chunks(document.content, settings.RAG_CHUNK_SIZE, settings.RAG_CHUNK_OVERLAP)
            try:
                existing = collection.get(
                    where=self._project_source_filter(project_id, document.source),
                    include=["metadatas"],
                )
            except Exception as exc:
                raise RAGUnavailableError("Unable to read the project knowledge index.") from exc
            old_hashes = {item.get("source_hash") for item in (existing.get("metadatas") or []) if item}
            if old_hashes == {source_hash} and len(existing.get("ids") or []) == len(chunks):
                skipped += len(chunks)
                continue
            if existing.get("ids"):
                try:
                    collection.delete(ids=existing["ids"])
                except Exception as exc:
                    raise RAGUnavailableError("Unable to update the project knowledge index.") from exc
            if chunks:
                ids = [hashlib.sha256(f"{project_id}|{document.source}|{source_hash}|{index}".encode("utf-8")).hexdigest() for index in range(len(chunks))]
                metadata = [
                    {
                        "project_id": project_id,
                        "source": document.source,
                        "source_kind": document.source_kind,
                        "path": document.path,
                        "source_hash": source_hash,
                        "chunk_index": index,
                    }
                    for index in range(len(chunks))
                ]
                try:
                    collection.add(
                        ids=ids,
                        documents=chunks,
                        embeddings=self.embedding_provider.embed(chunks),
                        metadatas=metadata,
                    )
                except Exception as exc:
                    raise RAGUnavailableError("Unable to write the project knowledge index.") from exc
                indexed += len(chunks)
        try:
            old = collection.get(where={"project_id": project_id}, include=["metadatas"])
        except Exception as exc:
            raise RAGUnavailableError("Unable to read the project knowledge index.") from exc
        stale_ids = [
            item_id for item_id, metadata in zip(old.get("ids") or [], old.get("metadatas") or [])
            if metadata and metadata.get("source") not in active_sources
        ]
        if stale_ids:
            try:
                collection.delete(ids=stale_ids)
            except Exception as exc:
                raise RAGUnavailableError("Unable to clean the project knowledge index.") from exc
        return {"project_id": project_id, "indexed_chunks": indexed, "skipped_chunks": skipped, "total_chunks": collection.count()}

    def index_uploaded_document(self, db: Session, project_id: str, filename: str, content: bytes) -> dict[str, Any]:
        if len(content) > MAX_UPLOAD_BYTES:
            raise ValueError("Uploaded document exceeds the 10 MB limit.")
        safe_name = Path(filename).name
        suffix = Path(safe_name).suffix.lower()
        if suffix not in SUPPORTED_DOCUMENTS:
            raise ValueError("Only PDF, TXT, and Markdown uploads are supported.")
        root = self._safe_project_root(project_id) / ".rag_documents"
        root.mkdir(parents=True, exist_ok=True)
        target = ProjectGenerator.resolve_workspace_path(project_id, f".rag_documents/{safe_name}")
        target.write_bytes(content)
        return self.index_project(db, project_id)

    def delete_project_index(self, project_id: str) -> dict[str, Any]:
        collection = self._get_collection()
        existing = collection.get(where={"project_id": project_id})
        if existing.get("ids"):
            collection.delete(ids=existing["ids"])
        return {"project_id": project_id, "deleted_chunks": len(existing.get("ids") or [])}

    def status(self, project_id: str) -> dict[str, Any]:
        collection = self._get_collection()
        result = collection.get(where={"project_id": project_id}, include=["metadatas"])
        sources = {metadata.get("source") for metadata in (result.get("metadatas") or []) if metadata}
        return {"project_id": project_id, "indexed": bool(result.get("ids")), "chunk_count": len(result.get("ids") or []), "source_count": len(sources)}

    def search(self, project_id: str, query: str, top_k: int | None = None, relevance_threshold: float | None = None, max_context_chars: int | None = None) -> list[dict[str, Any]]:
        if not query.strip():
            return []
        collection = self._get_collection()
        try:
            result = collection.query(
                query_embeddings=self.embedding_provider.embed([query]),
                n_results=max(1, min(top_k or settings.RAG_TOP_K, 50)),
                where={"project_id": project_id},
                include=["documents", "metadatas", "distances"],
            )
        except Exception as exc:
            raise RAGUnavailableError("Unable to query the project knowledge index.") from exc
        results = []
        used_chars = 0
        threshold = settings.RAG_RELEVANCE_THRESHOLD if relevance_threshold is None else relevance_threshold
        limit = settings.RAG_MAX_CONTEXT_CHARS if max_context_chars is None else max_context_chars
        for content, metadata, distance in zip(
            (result.get("documents") or [[]])[0],
            (result.get("metadatas") or [[]])[0],
            (result.get("distances") or [[]])[0],
        ):
            relevance = max(0.0, 1.0 - float(distance))
            if relevance < threshold:
                continue
            if used_chars + len(content) > limit:
                break
            results.append({"content": content, "relevance": relevance, "source": metadata.get("source"), "source_kind": metadata.get("source_kind"), "path": metadata.get("path"), "chunk_index": metadata.get("chunk_index")})
            used_chars += len(content)
        return results

    def context(self, project_id: str, query: str, **kwargs: Any) -> str:
        return "\n\n".join(
            f"SOURCE: {item['path']} ({item['source_kind']})\n{item['content']}"
            for item in self.search(project_id, query, **kwargs)
        )


def safe_index_project(db: Session, project_id: str) -> None:
    try:
        RAGService().index_project(db, project_id)
    except (RAGUnavailableError, ValueError) as exc:
        logger.warning("Project RAG indexing unavailable for %s: %s", project_id, exc)


def retrieve_project_context(db: Session, project_id: str, query: str) -> str:
    try:
        return RAGService().context(project_id, query)
    except (RAGUnavailableError, ValueError) as exc:
        logger.warning("Project RAG retrieval unavailable for %s: %s", project_id, exc)
        return ""
