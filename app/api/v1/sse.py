import asyncio
import json
import logging
from typing import AsyncGenerator
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.core.redis import get_redis_client
from app.core.database import AsyncSessionLocal
from app.models.job import Job

logger = logging.getLogger("omniqueue.sse")
router = APIRouter()


async def event_generator(job_id: str) -> AsyncGenerator[str, None]:
    """
    Asynchronous SSE Generator.
    Yields events formatted per W3C SSE standard: `data: <json>\n\n`.
    """
    # 1. Fetch current snapshot
    async with AsyncSessionLocal() as session:
        stmt = select(Job).where(Job.id == job_id)
        res = await session.execute(stmt)
        job = res.scalar_one_or_none()

    if not job:
        yield f"event: error\ndata: {json.dumps({'error': 'Job not found', 'job_id': job_id})}\n\n"
        return

    # Yield initial snapshot
    init_data = json.dumps({
        "job_id": job.id,
        "status": job.status,
        "progress": job.progress,
        "message": f"Connected to SSE stream for job {job.id}"
    })
    yield f"data: {init_data}\n\n"

    if job.status in ["COMPLETED", "FAILED", "CANCELLED"]:
        yield f"event: close\ndata: {json.dumps({'message': 'Job already completed'})}\n\n"
        return

    # 2. Redis PubSub listener
    redis = await get_redis_client()
    pubsub = redis.pubsub()
    channel_name = f"channel:job:{job_id}"
    await pubsub.subscribe(channel_name)

    try:
        while True:
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            if message and message.get("type") == "message":
                data_str = message.get("data")
                if data_str:
                    yield f"data: {data_str}\n\n"
                    try:
                        data = json.loads(data_str) if isinstance(data_str, str) else data_str
                        if data.get("status") in ["COMPLETED", "FAILED", "CANCELLED"]:
                            yield f"event: close\ndata: {json.dumps({'message': 'Job ended'})}\n\n"
                            break
                    except Exception:
                        pass
            
            # Send keep-alive comment every 15s to prevent proxy timeouts
            await asyncio.sleep(0.1)

    except asyncio.CancelledError:
        logger.info(f"SSE client closed connection for job {job_id}")
    finally:
        try:
            await pubsub.unsubscribe(channel_name)
            await pubsub.close()
        except Exception:
            pass


@router.get("/jobs/{job_id}")
async def sse_job_progress(job_id: str):
    """
    Server-Sent Events (SSE) endpoint for streaming AI job progress.
    Consumable via native browser `new EventSource('/api/v1/sse/jobs/{job_id}')`.
    """
    return StreamingResponse(
        event_generator(job_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"  # Prevents Nginx/proxy response buffering
        }
    )
