import uuid
from sqlalchemy import Column, String, Integer, Float, Boolean, DateTime, Text, ForeignKey
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship

from app.core.database import Base


class Job(Base):
    """
    Asynchronous AI Generation Task Model.
    Tracks status, tier priority, progress updates, retry counts, and payloads.
    """
    __tablename__ = "jobs"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    tenant_id = Column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    
    job_type = Column(String(50), nullable=False, index=True)
    status = Column(String(20), default="QUEUED", nullable=False, index=True)  # QUEUED, PROCESSING, COMPLETED, FAILED, CANCELLED
    priority = Column(String(20), default="NORMAL", nullable=False, index=True)  # CRITICAL, HIGH, NORMAL, LOW
    progress = Column(Integer, default=0, nullable=False)  # 0 to 100%
    
    payload = Column(Text, nullable=False)  # JSON-serialized input parameters
    result = Column(Text, nullable=True)    # JSON-serialized output artifacts/URLs
    error_message = Column(Text, nullable=True)
    
    retry_count = Column(Integer, default=0, nullable=False)
    max_retries = Column(Integer, default=3, nullable=False)
    execution_time_seconds = Column(Float, default=0.0, nullable=False)
    
    webhook_url = Column(String(500), nullable=True)
    webhook_delivered = Column(Boolean, default=False, nullable=False)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)

    # Relationships
    tenant = relationship("Tenant", back_populates="jobs")
