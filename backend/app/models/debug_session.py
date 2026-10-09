import uuid
from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text
from app.database.base import Base


class DebugSession(Base):
    __tablename__ = "debug_sessions"
    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    test_run_id = Column(String(36), ForeignKey("test_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    iteration = Column(Integer, nullable=False)
    failure_type = Column(String(50), nullable=False, default="unknown")
    root_cause = Column(Text, nullable=False, default="")
    affected_files = Column(Text, nullable=False, default="[]")
    patch_summary = Column(Text, nullable=False, default="[]")
    patch_status = Column(String(50), nullable=False, default="rejected")
    test_result = Column(Text, nullable=False, default="{}")
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
