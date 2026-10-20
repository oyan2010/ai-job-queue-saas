import json
import logging
from typing import Optional, Tuple, Dict, Any, List
from app.core.redis import get_redis_client

logger = logging.getLogger("omniqueue.broker")

# Standard Queue Definitions
QUEUE_CRITICAL = "queue:critical_priority"  # Enterprise tier
QUEUE_HIGH = "queue:high_priority"          # Pro tier
QUEUE_LOW = "queue:low_priority"            # Free tier
QUEUE_DLQ = "queue:dead_letter"             # Dead-letter queue for poison pills

ALL_QUEUES = [QUEUE_CRITICAL, QUEUE_HIGH, QUEUE_LOW]


class QueueBroker:
    """
    Redis Distributed Queue Broker.
    Provides strict & weighted priority polling, task cancellation flags,
    and pub/sub progress streaming.
    """

    @classmethod
    async def enqueue_job(cls, queue_name: str, job_id: str) -> int:
        """Push a job ID into the left of the specified priority queue."""
        redis = await get_redis_client()
        return await redis.lpush(queue_name, job_id)

    @classmethod
    async def pop_next_job(cls, timeout: int = 1) -> Optional[Tuple[str, str]]:
        """
        Poll queues in strict priority order: CRITICAL -> HIGH -> LOW.
        Redis brpop automatically checks keys in the list order and pops
        the first available element in O(1) time.
        Returns:
            (queue_name, job_id) or None if timeout expired
        """
        redis = await get_redis_client()
        try:
            result = await redis.brpop(ALL_QUEUES, timeout=timeout)
            if result:
                # result is tuple: (queue_name, job_id)
                return result[0], result[1]
        except Exception as exc:
            logger.error(f"Error popping from Redis queues: {exc}")
        return None

    @classmethod
    async def push_to_dlq(cls, job_id: str, error_reason: str) -> None:
        """Push a poisoned or failed job into Dead Letter Queue for post-mortem inspection."""
        redis = await get_redis_client()
        record = json.dumps({"job_id": job_id, "error": error_reason})
        await redis.lpush(QUEUE_DLQ, record)
        logger.warning(f"Job {job_id} routed to DLQ ({QUEUE_DLQ}): {error_reason}")

    @classmethod
    async def mark_cancelled(cls, job_id: str) -> None:
        """Mark a job as cancelled so workers stop processing immediately."""
        redis = await get_redis_client()
        await redis.setex(f"job:cancelled:{job_id}", 3600, "1")

    @classmethod
    async def is_cancelled(cls, job_id: str) -> bool:
        """Check if a cancellation flag has been set for this job."""
        redis = await get_redis_client()
        val = await redis.get(f"job:cancelled:{job_id}")
        return val is not None

    @classmethod
    async def broadcast_progress(
        cls,
        job_id: str,
        progress: int,
        status: str,
        message: str,
        extra: Optional[Dict[str, Any]] = None
    ) -> None:
        """Publish real-time progress update to the job's Redis Pub/Sub channel."""
        redis = await get_redis_client()
        event_data = {
            "job_id": job_id,
            "progress": progress,
            "status": status,
            "message": message,
            "extra": extra or {}
        }
        channel = f"channel:job:{job_id}"
        await redis.publish(channel, json.dumps(event_data))

    @classmethod
    async def get_queue_metrics(cls) -> List[Dict[str, Any]]:
        """Return real-time depth of all priority queues."""
        redis = await get_redis_client()
        metrics = []
        for q in ALL_QUEUES + [QUEUE_DLQ]:
            depth = await redis.llen(q)
            priority = (
                "Critical (Enterprise)" if "critical" in q
                else "High (Pro)" if "high" in q
                else "Low (Free)" if "low" in q
                else "Dead Letter"
            )
            metrics.append({
                "queue_name": q,
                "pending_jobs": depth,
                "priority_level": priority
            })
        return metrics
