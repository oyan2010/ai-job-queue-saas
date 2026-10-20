import json
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, desc

from app.core.database import get_db
from app.api.deps import get_current_tenant, check_tenant_rate_limit
from app.models.tenant import Tenant
from app.models.job import Job
from app.schemas.job import (
    JobCreateRequest,
    JobResponse,
    JobListResponse
)
from app.queue.dispatcher import JobDispatcher
from app.queue.broker import QueueBroker

router = APIRouter()


def format_job_response(job: Job, request: Request) -> JobResponse:
    """Helper to convert Job ORM entity into JobResponse with streaming URLs."""
    host = request.headers.get("host", "localhost:8000")
    proto = "ws" if "localhost" in host or "127.0.0.1" in host else "wss"
    http_proto = "http" if "localhost" in host or "127.0.0.1" in host else "https"

    payload_dict = json.loads(job.payload) if isinstance(job.payload, str) else job.payload
    result_dict = json.loads(job.result) if job.result and isinstance(job.result, str) else None

    return JobResponse(
        id=job.id,
        tenant_id=job.tenant_id,
        job_type=job.job_type,
        status=job.status,
        priority=job.priority,
        progress=job.progress,
        payload=payload_dict,
        result=result_dict,
        error_message=job.error_message,
        retry_count=job.retry_count,
        max_retries=job.max_retries,
        execution_time_seconds=job.execution_time_seconds,
        webhook_url=job.webhook_url,
        created_at=job.created_at,
        started_at=job.started_at,
        completed_at=job.completed_at,
        websocket_url=f"{proto}://{host}/api/v1/ws/jobs/{job.id}",
        sse_url=f"{http_proto}://{host}/api/v1/sse/jobs/{job.id}"
    )


@router.post("", response_model=JobResponse, status_code=status.HTTP_202_ACCEPTED)
async def submit_generation_job(
    job_in: JobCreateRequest,
    request: Request,
    tenant: Tenant = Depends(get_current_tenant),
    _rate_limit: None = Depends(check_tenant_rate_limit),
    db: AsyncSession = Depends(get_db)
):
    """
    Submit an asynchronous AI generation job (Audio, Video, Image, or LLM).
    
    Architecture Guarantees:
    - Protected by Redis sliding-window rate limit per tenant tier.
    - Compute quota / credits checked and deducted atomically.
    - Dispatched to tier-based priority queues (PRO/ENTERPRISE jump ahead of FREE).
    - Returns HTTP 202 Accepted with WebSocket and SSE live-streaming URLs.
    """
    job = await JobDispatcher.submit_job(
        session=db,
        tenant_id=tenant.id,
        job_type=job_in.job_type,
        payload=job_in.payload,
        webhook_url=job_in.webhook_url
    )

    return format_job_response(job, request)


@router.get("/{job_id}", response_model=JobResponse)
async def get_job_status(
    job_id: str,
    request: Request,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db)
):
    """Query state, progress percentage, execution time, and outputs of a specific job."""
    stmt = select(Job).where(Job.id == job_id, Job.tenant_id == tenant.id)
    res = await db.execute(stmt)
    job = res.scalar_one_or_none()

    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")

    return format_job_response(job, request)


@router.post("/{job_id}/cancel", status_code=status.HTTP_200_OK)
async def cancel_job(
    job_id: str,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db)
):
    """
    Abort a job in progress or remove it from the pending queue.
    Sets a cancellation signal in Redis; workers halt the task immediately.
    """
    stmt = select(Job).where(Job.id == job_id, Job.tenant_id == tenant.id)
    res = await db.execute(stmt)
    job = res.scalar_one_or_none()

    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")

    if job.status in ["COMPLETED", "FAILED", "CANCELLED"]:
        return {"message": f"Job is already finalized with status: {job.status}"}

    # Signal Redis
    await QueueBroker.mark_cancelled(job_id)
    job.status = "CANCELLED"
    job.error_message = "Cancelled by client."
    await db.commit()

    return {
        "job_id": job_id,
        "status": "CANCELLED",
        "message": "Cancellation signal dispatched to worker pool."
    }


@router.get("", response_model=JobListResponse)
async def list_jobs(
    request: Request,
    status_filter: Optional[str] = Query(None, alias="status"),
    job_type_filter: Optional[str] = Query(None, alias="job_type"),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db)
):
    """List jobs for current tenant with filtering and pagination."""
    query = select(Job).where(Job.tenant_id == tenant.id)
    if status_filter:
        query = query.where(Job.status == status_filter.upper())
    if job_type_filter:
        query = query.where(Job.job_type == job_type_filter)

    # Count total
    count_stmt = select(func.count()).select_from(query.subquery())
    total = (await db.execute(count_stmt)).scalar() or 0

    # Paginate
    query = query.order_by(desc(Job.created_at)).offset((page - 1) * limit).limit(limit)
    res = await db.execute(query)
    jobs = res.scalars().all()

    return JobListResponse(
        total=total,
        page=page,
        limit=limit,
        jobs=[format_job_response(j, request) for j in jobs]
    )
