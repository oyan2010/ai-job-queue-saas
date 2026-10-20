import json
import logging
from typing import Dict, Any, Optional
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.models.tenant import Tenant
from app.models.job import Job
from app.models.usage_ledger import UsageLedger
from app.queue.broker import (
    QueueBroker,
    QUEUE_CRITICAL,
    QUEUE_HIGH,
    QUEUE_LOW
)
from app.config import settings

logger = logging.getLogger("omniqueue.dispatcher")


class JobDispatcher:
    """
    Tier-Aware Task Dispatcher.
    Enforces billing quota deduction, selects priority queue based on tenant tier,
    and enqueues work into distributed Redis queues.
    """

    @classmethod
    async def submit_job(
        cls,
        session: AsyncSession,
        tenant_id: str,
        job_type: str,
        payload: Dict[str, Any],
        webhook_url: Optional[str] = None
    ) -> Job:
        # 1. Fetch tenant with row lock or active transaction
        stmt = select(Tenant).where(Tenant.id == tenant_id)
        result = await session.execute(stmt)
        tenant = result.scalar_one_or_none()

        if not tenant or not tenant.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Tenant organization is inactive or not found."
            )

        # 2. Check and deduct credit cost
        cost = settings.JOB_CREDIT_COSTS.get(job_type, 5)
        if tenant.credit_balance < cost:
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail={
                    "error": "Insufficient compute credits",
                    "required_credits": cost,
                    "current_balance": tenant.credit_balance,
                    "job_type": job_type,
                    "topup_url": "/api/v1/tenants/topup"
                }
            )

        # Atomic credit deduction
        tenant.credit_balance -= cost
        ledger_entry = UsageLedger(
            tenant_id=tenant.id,
            credits_change=-cost,
            balance_after=tenant.credit_balance,
            reason=f"Compute cost for {job_type} job"
        )
        session.add(ledger_entry)

        # 3. Determine Tier Queue and Priority Level
        tier = tenant.tier.upper()
        if tier == "ENTERPRISE":
            priority = "CRITICAL"
            queue_name = QUEUE_CRITICAL
        elif tier == "PRO":
            priority = "HIGH"
            queue_name = QUEUE_HIGH
        else:
            priority = "LOW"
            queue_name = QUEUE_LOW

        # 4. Create Job entity
        new_job = Job(
            tenant_id=tenant.id,
            job_type=job_type,
            status="QUEUED",
            priority=priority,
            progress=0,
            payload=json.dumps(payload),
            webhook_url=webhook_url,
            max_retries=settings.MAX_JOB_RETRIES
        )
        session.add(new_job)
        await session.commit()
        await session.refresh(new_job)

        # Link ledger entry to job ID
        ledger_entry.job_id = new_job.id
        await session.commit()

        # 5. Push to Redis Priority Queue
        await QueueBroker.enqueue_job(queue_name, new_job.id)
        logger.info(
            f"Job {new_job.id} ({job_type}) enqueued to [{queue_name}] for tenant {tenant.name} ({tier})"
        )

        # 6. Broadcast QUEUED state via Redis Pub/Sub
        await QueueBroker.broadcast_progress(
            job_id=new_job.id,
            progress=0,
            status="QUEUED",
            message=f"Job queued in {priority} priority worker lane. Waiting for worker assignment..."
        )

        return new_job
