import re
import uuid
from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.database import get_db
from app.core.security import (
    hash_password,
    verify_password,
    create_access_token,
    generate_api_key
)
from app.models.tenant import Tenant
from app.models.user import User
from app.models.api_key import ApiKey
from app.models.usage_ledger import UsageLedger
from app.schemas.auth import (
    TenantSignup,
    UserLogin,
    TokenResponse,
    ApiKeyCreate,
    ApiKeyResponse,
    UserProfile
)
from app.api.deps import get_current_user, get_current_tenant
from app.config import settings

router = APIRouter()


def slugify(text: str) -> str:
    """Generate URL-friendly slug from text."""
    text = text.lower().strip()
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"[\s_-]+", "-", text)
    return text or str(uuid.uuid4())[:8]


@router.post("/signup", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def signup_tenant(
    data: TenantSignup,
    db: AsyncSession = Depends(get_db)
):
    """
    Register a new tenant organization and default administrator.
    Allocates tier-specific starter compute credits and issues an access token.
    """
    # 1. Check if user already exists
    stmt = select(User).where(User.email == data.email)
    existing_user = (await db.execute(stmt)).scalar_one_or_none()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A user with this email address already exists."
        )

    # 2. Determine initial tier & credits
    tier = data.tier.upper() if data.tier.upper() in settings.TIER_SPECS else "FREE"
    initial_credits = settings.TIER_SPECS[tier]["initial_credits"]

    # 3. Create Tenant
    slug_base = slugify(data.organization_name)
    slug = f"{slug_base}-{uuid.uuid4().hex[:4]}"
    
    tenant = Tenant(
        name=data.organization_name,
        slug=slug,
        tier=tier,
        credit_balance=initial_credits,
        is_active=True
    )
    db.add(tenant)
    await db.flush()

    # 4. Create Admin User
    hashed_pwd = hash_password(data.password)
    user = User(
        tenant_id=tenant.id,
        email=data.email,
        hashed_password=hashed_pwd,
        full_name=data.organization_name + " Admin",
        role="ADMIN",
        is_active=True
    )
    db.add(user)

    # 5. Record initial credits ledger
    ledger = UsageLedger(
        tenant_id=tenant.id,
        credits_change=initial_credits,
        balance_after=initial_credits,
        reason=f"Welcome bonus for {tier} tier registration"
    )
    db.add(ledger)
    await db.commit()

    # 6. Issue JWT
    token_payload = {
        "sub": user.id,
        "email": user.email,
        "tenant_id": tenant.id,
        "tier": tenant.tier,
        "role": user.role
    }
    access_token = create_access_token(token_payload)

    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
        tenant_id=tenant.id,
        tenant_name=tenant.name,
        tier=tenant.tier,
        role=user.role,
        credit_balance=tenant.credit_balance
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    data: UserLogin,
    db: AsyncSession = Depends(get_db)
):
    """Authenticate email & password, returning JWT access token with tenant context."""
    stmt = select(User).where(User.email == data.email)
    res = await db.execute(stmt)
    user = res.scalar_one_or_none()

    if not user or not verify_password(data.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password."
        )

    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User account is deactivated.")

    # Load Tenant
    t_stmt = select(Tenant).where(Tenant.id == user.tenant_id)
    tenant = (await db.execute(t_stmt)).scalar_one_or_none()
    if not tenant or not tenant.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant organization is suspended.")

    token_payload = {
        "sub": user.id,
        "email": user.email,
        "tenant_id": tenant.id,
        "tier": tenant.tier,
        "role": user.role
    }
    access_token = create_access_token(token_payload)

    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
        tenant_id=tenant.id,
        tenant_name=tenant.name,
        tier=tenant.tier,
        role=user.role,
        credit_balance=tenant.credit_balance
    )


@router.get("/me", response_model=UserProfile)
async def get_my_profile(
    user: User = Depends(get_current_user)
):
    """Retrieve profile of the currently logged-in user."""
    return UserProfile(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        tenant_id=user.tenant_id
    )


@router.post("/api-keys", response_model=ApiKeyResponse, status_code=status.HTTP_201_CREATED)
async def create_api_key_endpoint(
    data: ApiKeyCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Generate a new programmatic API Key.
    Security Note: The full raw API key is returned ONLY once in this response.
    Only the SHA-256 cryptographic hash is retained in persistent storage.
    """
    full_key, prefix, hashed = generate_api_key(prefix="omni_live")

    api_key_entity = ApiKey(
        tenant_id=user.tenant_id,
        user_id=user.id,
        name=data.name,
        key_prefix=prefix,
        hashed_key=hashed,
        is_active=True
    )
    db.add(api_key_entity)
    await db.commit()
    await db.refresh(api_key_entity)

    return ApiKeyResponse(
        id=api_key_entity.id,
        name=api_key_entity.name,
        key_prefix=api_key_entity.key_prefix,
        created_at=api_key_entity.created_at,
        api_key=full_key  # Returned strictly once
    )


@router.get("/api-keys", response_model=List[ApiKeyResponse])
async def list_api_keys(
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db)
):
    """List all active API keys for the current tenant organization."""
    stmt = select(ApiKey).where(ApiKey.tenant_id == tenant.id, ApiKey.is_active == True)
    res = await db.execute(stmt)
    keys = res.scalars().all()
    return [
        ApiKeyResponse(
            id=k.id,
            name=k.name,
            key_prefix=k.key_prefix,
            created_at=k.created_at,
            api_key=None
        )
        for k in keys
    ]


@router.delete("/api-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_api_key(
    key_id: str,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db)
):
    """Revoke an API key immediately."""
    stmt = select(ApiKey).where(ApiKey.id == key_id, ApiKey.tenant_id == tenant.id)
    res = await db.execute(stmt)
    key_obj = res.scalar_one_or_none()
    if not key_obj:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="API key not found.")
    
    key_obj.is_active = False
    await db.commit()
