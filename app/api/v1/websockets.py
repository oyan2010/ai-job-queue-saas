import asyncio
import json
import logging
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import select

from app.core.redis import get_redis_client
from app.core.database import AsyncSessionLocal
from app.models.job import Job

logger = logging.getLogger("omniqueue.websocket")
router = APIRouter()


@router.websocket("/jobs/{job_id}")
async def websocket_job_progress(websocket: WebSocket, job_id: str):
    """
    Real-Time WebSocket Progress Stream for an AI Job.
    Subscribes to Redis Pub/Sub channel for instantaneous low-latency telemetry.
    """
    await websocket.accept()
    logger.info(f"WebSocket client connected to stream job: {job_id}")

    # 1. Fetch current job state from database to provide instant snapshot
    async with AsyncSessionLocal() as session:
        stmt = select(Job).where(Job.id == job_id)
        res = await session.execute(stmt)
        job = res.scalar_one_or_none()

    if not job:
        await websocket.send_json({
            "error": "Job not found",
            "job_id": job_id
        })
        await websocket.close(code=1008)
        return

    # Send initial state
    await websocket.send_json({
        "job_id": job.id,
        "status": job.status,
        "progress": job.progress,
        "message": f"Connected to live stream for job {job.id} (Status: {job.status})"
    })

    # If job is already in a terminal state, close cleanly
    if job.status in ["COMPLETED", "FAILED", "CANCELLED"]:
        await websocket.send_json({
            "job_id": job.id,
            "status": job.status,
            "progress": job.progress,
            "message": "Job is already completed."
        })
        await websocket.close()
        return

    # 2. Subscribe to Redis Pub/Sub
    redis = await get_redis_client()
    pubsub = redis.pubsub()
    channel_name = f"channel:job:{job_id}"
    await pubsub.subscribe(channel_name)

    try:
        while True:
            # Poll for messages with timeout so we can yield control
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            if message and message.get("type") == "message":
                data_str = message.get("data")
                if data_str:
                    try:
                        data = json.loads(data_str) if isinstance(data_str, str) else data_str
                        await websocket.send_json(data)
                        
                        # If final terminal state, break loop
                        if data.get("status") in ["COMPLETED", "FAILED", "CANCELLED"]:
                            logger.info(f"Job {job_id} reached terminal state {data.get('status')}. Closing WebSocket.")
                            break
                    except Exception as parse_err:
                        logger.error(f"Error parsing PubSub message: {parse_err}")

            await asyncio.sleep(0.05)

    except WebSocketDisconnect:
        logger.info(f"Client disconnected from WebSocket stream for job: {job_id}")
    except Exception as exc:
        logger.warning(f"WebSocket exception for job {job_id}: {exc}")
    finally:
        try:
            await pubsub.unsubscribe(channel_name)
            await pubsub.close()
        except Exception:
            pass
        try:
            await websocket.close()
        except Exception:
            pass
