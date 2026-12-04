from typing import List, Optional

from pydantic import BaseModel, Field


class RAGSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    top_k: Optional[int] = Field(default=None, ge=1, le=50)
    relevance_threshold: Optional[float] = Field(default=None, ge=0, le=1)


class RAGSearchResult(BaseModel):
    content: str
    relevance: float
    source: str
    source_kind: str
    path: str
    chunk_index: int


class RAGSearchResponse(BaseModel):
    project_id: str
    query: str
    results: List[RAGSearchResult]


class RAGIndexResponse(BaseModel):
    project_id: str
    indexed_chunks: int = 0
    skipped_chunks: int = 0
    total_chunks: int = 0


class RAGStatusResponse(BaseModel):
    project_id: str
    indexed: bool
    chunk_count: int
    source_count: int


class RAGDeleteResponse(BaseModel):
    project_id: str
    deleted_chunks: int
