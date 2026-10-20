import uuid
from sqlalchemy import Column, String, Integer, DateTime, ForeignKey
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship

from app.core.database import Base


class UsageLedger(Base):
    """
    Immutable ledger of credit transactions and compute billing.
    Provides complete audit trail for financial disputes and invoice generation.
    """
    __tablename__ = "usage_ledger"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    tenant_id = Column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    job_id = Column(String(36), nullable=True, index=True)
    
    credits_change = Column(Integer, nullable=False)  # e.g., -5, -25, +500
    balance_after = Column(Integer, nullable=False)
    reason = Column(String(255), nullable=False)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    tenant = relationship("Tenant", back_populates="ledger_entries")
