import uuid
from datetime import datetime, timezone
from sqlalchemy import Column, String, Text, DateTime, Boolean, Integer, Float, ForeignKey
from app.database.base import Base


class TestRun(Base):
    """
    Represents a single test execution run for a project.
    Stores aggregate results from the controlled test runner.
    """
    __tablename__ = "test_runs"
    __test__ = False

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(
        String(36),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    status = Column(
        String(50),
        nullable=False,
        default="pending",
        index=True
    )  # pending, running, completed, failed, timeout

    started_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )
    completed_at = Column(DateTime(timezone=True), nullable=True)

    # Aggregate test counts — always from real execution, never fabricated
    total_tests = Column(Integer, nullable=False, default=0)
    passed_tests = Column(Integer, nullable=False, default=0)
    failed_tests = Column(Integer, nullable=False, default=0)
    error_tests = Column(Integer, nullable=False, default=0)
    skipped_tests = Column(Integer, nullable=False, default=0)

    # Execution metadata
    timed_out = Column(Boolean, nullable=False, default=False)
    exit_code = Column(Integer, nullable=True)
    duration_seconds = Column(Float, nullable=True)

    # Raw runner output (truncated for storage safety)
    stdout = Column(Text, nullable=True)
    stderr = Column(Text, nullable=True)

    # Test plan metadata
    test_plan = Column(Text, nullable=True)   # JSON string of TestingOutput
    test_files = Column(Text, nullable=True)  # JSON list of generated test file paths

    error = Column(Text, nullable=True)
