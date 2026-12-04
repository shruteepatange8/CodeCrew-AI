from sqlalchemy import Column, ForeignKey, String

from app.database.base import Base


class ProjectCreationRequest(Base):
    __tablename__ = "project_creation_requests"

    idempotency_key = Column(String(128), primary_key=True)
    owner_id = Column(String(128), nullable=False, index=True)
    project_id = Column(
        String(36),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    payload_fingerprint = Column(String(64), nullable=False)
