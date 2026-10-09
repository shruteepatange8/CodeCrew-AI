import uuid
from sqlalchemy import Column, String, Text, Integer, Float, ForeignKey
from app.database.base import Base


class TestResult(Base):
    """
    Represents the result of a single test case within a test run.
    Each row corresponds to one pytest test function execution.
    """
    __tablename__ = "test_results"
    __test__ = False

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    test_run_id = Column(
        String(36),
        ForeignKey("test_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    # Test identification
    test_id = Column(String(100), nullable=True)         # e.g., AUTH-001
    test_name = Column(String(255), nullable=False)       # e.g., test_valid_login
    suite_name = Column(String(100), nullable=True)       # e.g., Authentication Tests
    node_id = Column(String(500), nullable=True)          # pytest node id, e.g., tests/test_auth.py::test_valid_login

    # Execution result
    status = Column(String(50), nullable=False, index=True)  # passed, failed, error, skipped
    duration_ms = Column(Float, nullable=True)                # milliseconds

    # Failure detail
    error_message = Column(Text, nullable=True)
    expected_result = Column(Text, nullable=True)
    output = Column(Text, nullable=True)
