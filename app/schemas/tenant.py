from datetime import datetime
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field, ConfigDict


class TenantResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    slug: str
    tier: str
    credit_balance: int
    is_active: bool
    created_at: datetime
    tier_specs: Dict[str, Any]


class TierUpgradeRequest(BaseModel):
    tier: str = Field(..., json_schema_extra={"example": "PRO"}, description="Target tier: FREE, PRO, or ENTERPRISE")


class CreditTopupRequest(BaseModel):
    credits: int = Field(..., gt=0, le=500000, json_schema_extra={"example": 500}, description="Number of compute credits to purchase")
    payment_method_id: Optional[str] = Field(default="pm_mock_card_visa", json_schema_extra={"example": "pm_mock_card_visa"})


class UsageRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    job_id: Optional[str]
    credits_change: int
    balance_after: int
    reason: str
    created_at: datetime
