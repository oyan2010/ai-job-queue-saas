from typing import Optional, Tuple
from fastapi import Depends, HTTPException, Security, status, Header
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.database import get_db
from app.core.security import decode_access_token, hash_api_key
from app.core.rate_limiter import enforce_rate_limit
from app.models.tenant import Tenant
from app.models.user import User
from app.models.api_key import ApiKey

security_scheme = HTTPBearer(auto_error=False)


async def get_current_tenant_and_user(
    auth: Optional[HTTPAuthorizationCredentials] = Security(security_scheme),
    x_api_key: Optional[str] = Header(None, alias="X-API-Key"),
    db: AsyncSession = Depends(get_db)
) -> Tuple[Tenant, Optional[User]]:
    """
    Unified multi-tenant authentication provider.
    Supports:
      1. Programmatic API Key via `X-API-Key` header or `Bearer omni_live_...`
      2. User JWT token via `Bearer eyJ...`
    """
    token_str: Optional[str] = None
    if auth and auth.credentials:
        token_str = auth.credentials

    # Case A: API Key provided (via header or Bearer prefix)
    candidate_key = x_api_key or (token_str if token_str and token_str.startswith("omni_") else None)
    if candidate_key:
        hashed = hash_api_key(candidate_key)
        stmt = select(ApiKey).where(ApiKey.hashed_key == hashed, ApiKey.is_active == True)
        res = await db.execute(stmt)
        api_key_obj = res.scalar_one_or_none()

        if not api_key_obj:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or revoked API Key."
            )

        # Load tenant
        t_stmt = select(Tenant).where(Tenant.id == api_key_obj.tenant_id, Tenant.is_active == True)
        t_res = await db.execute(t_stmt)
        tenant = t_res.scalar_one_or_none()
        if not tenant:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Tenant organization is suspended.")

        return tenant, None

    # Case B: JWT Access Token
    if token_str:
        payload = decode_access_token(token_str)
        if not payload:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired access token."
            )

        user_id = payload.get("sub")
        stmt = select(User).where(User.id == user_id, User.is_active == True)
        res = await db.execute(stmt)
        user = res.scalar_one_or_none()

        if not user:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found.")

        t_stmt = select(Tenant).where(Tenant.id == user.tenant_id, Tenant.is_active == True)
        t_res = await db.execute(t_stmt)
        tenant = t_res.scalar_one_or_none()
        if not tenant:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Tenant organization is suspended.")

        return tenant, user

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required. Provide either 'Authorization: Bearer <token>' or 'X-API-Key: omni_live_...'"
    )


async def get_current_tenant(
    auth_ctx: Tuple[Tenant, Optional[User]] = Depends(get_current_tenant_and_user)
) -> Tenant:
    """Dependency that returns the authenticated Tenant organization."""
    tenant, _ = auth_ctx
    return tenant


async def get_current_user(
    auth_ctx: Tuple[Tenant, Optional[User]] = Depends(get_current_tenant_and_user)
) -> User:
    """Dependency for endpoints that strictly require an interactive User (e.g. settings changes)."""
    _, user = auth_ctx
    if not user:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This operation requires an interactive user login session (API key not permitted)."
        )
    return user


async def require_admin(
    user: User = Depends(get_current_user)
) -> User:
    """RBAC guard requiring ADMIN privileges."""
    if user.role != "ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrative privileges required for this action."
        )
    return user


async def check_tenant_rate_limit(
    tenant: Tenant = Depends(get_current_tenant)
) -> None:
    """Enforces Redis sliding window rate limits based on the tenant's current tier."""
    await enforce_rate_limit(tenant.id, tenant.tier)
