from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc

from app.core.database import get_db
from app.api.deps import get_current_tenant
from app.models.tenant import Tenant
from app.models.usage_ledger import UsageLedger
from app.schemas.tenant import (
    TenantResponse,
    TierUpgradeRequest,
    CreditTopupRequest,
    UsageRecordResponse
)
from app.config import settings

router = APIRouter()


@router.get("/me", response_model=TenantResponse)
async def get_tenant_details(
    tenant: Tenant = Depends(get_current_tenant)
):
    """Retrieve tenant profile, current subscription tier, and real-time credit balance."""
    return TenantResponse(
        id=tenant.id,
        name=tenant.name,
        slug=tenant.slug,
        tier=tenant.tier,
        credit_balance=tenant.credit_balance,
        is_active=tenant.is_active,
        created_at=tenant.created_at,
        tier_specs=settings.TIER_SPECS.get(tenant.tier, settings.TIER_SPECS["FREE"])
    )


@router.post("/upgrade", response_model=TenantResponse)
async def upgrade_tenant_tier(
    data: TierUpgradeRequest,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db)
):
    """
    Upgrade or downgrade the organization's subscription tier (FREE, PRO, ENTERPRISE).
    Instantly elevates queue priority routing and rate limit thresholds.
    """
    target_tier = data.tier.upper()
    if target_tier not in settings.TIER_SPECS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid tier '{data.tier}'. Supported tiers: {list(settings.TIER_SPECS.keys())}"
        )

    old_tier = tenant.tier
    tenant.tier = target_tier

    # Bonus credits on upgrade
    tier_bonus = settings.TIER_SPECS[target_tier]["initial_credits"]
    tenant.credit_balance += tier_bonus

    ledger = UsageLedger(
        tenant_id=tenant.id,
        credits_change=tier_bonus,
        balance_after=tenant.credit_balance,
        reason=f"Plan upgrade bonus from {old_tier} to {target_tier}"
    )
    db.add(ledger)
    await db.commit()
    await db.refresh(tenant)

    return TenantResponse(
        id=tenant.id,
        name=tenant.name,
        slug=tenant.slug,
        tier=tenant.tier,
        credit_balance=tenant.credit_balance,
        is_active=tenant.is_active,
        created_at=tenant.created_at,
        tier_specs=settings.TIER_SPECS[target_tier]
    )


@router.post("/topup", response_model=TenantResponse)
async def topup_credits(
    data: CreditTopupRequest,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db)
):
    """
    Purchase compute credits for AI generation tasks.
    Credits are added atomically to tenant balance and written to immutable ledger.
    """
    tenant.credit_balance += data.credits
    
    ledger = UsageLedger(
        tenant_id=tenant.id,
        credits_change=data.credits,
        balance_after=tenant.credit_balance,
        reason=f"Top-up credit purchase ({data.payment_method_id})"
    )
    db.add(ledger)
    await db.commit()
    await db.refresh(tenant)

    return TenantResponse(
        id=tenant.id,
        name=tenant.name,
        slug=tenant.slug,
        tier=tenant.tier,
        credit_balance=tenant.credit_balance,
        is_active=tenant.is_active,
        created_at=tenant.created_at,
        tier_specs=settings.TIER_SPECS.get(tenant.tier, settings.TIER_SPECS["FREE"])
    )


@router.get("/ledger", response_model=List[UsageRecordResponse])
async def get_usage_ledger(
    limit: int = 50,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db)
):
    """Fetch immutable credit usage audit history."""
    stmt = (
        select(UsageLedger)
        .where(UsageLedger.tenant_id == tenant.id)
        .order_by(desc(UsageLedger.created_at))
        .limit(limit)
    )
    res = await db.execute(stmt)
    records = res.scalars().all()
    return records
