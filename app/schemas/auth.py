from typing import Optional
from datetime import datetime
from pydantic import BaseModel, EmailStr, Field


class TenantSignup(BaseModel):
    organization_name: str = Field(..., min_length=2, max_length=100, json_schema_extra={"example": "Acme AI Studio"})
    email: EmailStr = Field(..., json_schema_extra={"example": "founder@acmestudio.ai"})
    password: str = Field(..., min_length=8, json_schema_extra={"example": "SuperSecret123!"})
    tier: str = Field(default="FREE", json_schema_extra={"example": "FREE"})


class UserLogin(BaseModel):
    email: EmailStr = Field(..., json_schema_extra={"example": "founder@acmestudio.ai"})
    password: str = Field(..., json_schema_extra={"example": "SuperSecret123!"})


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    tenant_id: str
    tenant_name: str
    tier: str
    role: str
    credit_balance: int


class ApiKeyCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=50, json_schema_extra={"example": "Production Inference Worker"})


class ApiKeyResponse(BaseModel):
    id: str
    name: str
    key_prefix: str
    created_at: datetime
    api_key: Optional[str] = None


class UserProfile(BaseModel):
    id: str
    email: str
    full_name: Optional[str]
    role: str
    tenant_id: str
